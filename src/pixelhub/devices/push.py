"""The push stream's sending side: credits, latest wins, region updates, pacing (§6.5, §6.6).

Transport-agnostic: the WebSocket handler offers native frames and sends the
messages this produces. Memory per device is constant whatever the device
does: at most the newest unsent frame and the frame the device last received.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.devices.encode import (
    FLAG_FULL_REFRESH,
    align_box,
    changed_box,
    chunk_messages,
    encode_region,
    needs_keyframe,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from PIL import Image

    from pixelhub.devices.capabilities import Compression, PixelFormat

ACK_TIMEOUT_S = 15.0
KEYFRAME_THRESHOLD = 0.5


@dataclass(frozen=True, slots=True)
class StreamSettings:
    format: PixelFormat
    compression: Compression
    window_bits: int
    max_message_bytes: int
    max_frame_rate: float
    """Frames per second (0: no frames at all)."""
    bandwidth_bps: int = 0
    """0: unlimited."""
    eink: bool = False


@dataclass(frozen=True, slots=True)
class Outgoing:
    frame_id: int
    keyframe: bool
    box: tuple[int, int, int, int]
    messages: list[bytes]

    @property
    def size(self) -> int:
        return sum(len(m) for m in self.messages)


class PushStream:
    def __init__(
        self,
        settings: StreamSettings,
        *,
        window: int,
        next_frame_id: Callable[[], int],
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings
        self.window = window
        self.credits = window
        """Frames the device can take now (§6.6); starts at the negotiated window."""
        self._next_frame_id = next_frame_id
        self._monotonic = monotonic
        self._sleep = sleep
        self._pending: Image.Image | None = None
        self._sent: Image.Image | None = None
        self._keyframe_due = True
        self._ready = asyncio.Event()
        self._last_start: float | None = None
        self._unacked: deque[tuple[int, float]] = deque(maxlen=4)
        self._tokens = float(settings.bandwidth_bps)
        self._tokens_at = monotonic()
        self.changed = asyncio.Event()
        """Set whenever a frame goes out or an ack arrives (the ack-timeout watchdog waits)."""
        self.superseded = 0
        """Renders dropped because a newer one arrived before a credit opened."""

    # -- input from the server side ----------------------------------------------------

    def offer(self, image: Image.Image) -> None:
        """The newest native frame; replaces any frame still waiting (latest wins)."""
        if self._pending is not None:
            self.superseded += 1
        self._pending = image
        self._ready.set()

    def reconfigure(self, settings: StreamSettings) -> None:
        """New format, compression or limits: the next frame is a keyframe."""
        self.settings = settings
        self._keyframe_due = True
        if self._pending is None and self._sent is not None:
            self._pending = self._sent
        self._ready.set()

    # -- input from the device ---------------------------------------------------------

    def ack(self, frame_id: int, *, error: bool) -> bool:
        """One credit back per ack of a frame in flight; False for an ack of nothing.

        An error ack means the device's framebuffer is suspect: the newest frame
        follows as a keyframe (§6.5).
        """
        if not self._unacked:
            return False
        ids = [f for f, _ in self._unacked]
        if frame_id in ids:
            self._unacked.remove(self._unacked[ids.index(frame_id)])
        else:
            self._unacked.popleft()
        self.credits = min(self.window, self.credits + 1)
        self.changed.set()
        if error:
            self._keyframe_due = True
            if self._pending is None and self._sent is not None:
                self._pending = self._sent
        self._ready.set()
        return True

    def ack_deadline(self) -> float | None:
        """Monotonic time by which the oldest frame in flight must be acked."""
        return self._unacked[0][1] + ACK_TIMEOUT_S if self._unacked else None

    # -- output ------------------------------------------------------------------------

    async def next_frame(self) -> Outgoing:
        """Wait for a frame to send and a credit, respect the frame-rate cap, encode it."""
        while True:
            while self._pending is None or self.credits < 1:
                self._ready.clear()
                await self._ready.wait()
            await self._pace_frame()
            outgoing = self._build()
            if outgoing is not None:
                return outgoing

    async def _pace_frame(self) -> None:
        rate = self.settings.max_frame_rate
        if rate <= 0:
            await asyncio.Event().wait()  # never: frames are off for this device
        if self._last_start is not None:
            wait = self._last_start + 1 / rate - self._monotonic()
            if wait > 0:
                await self._sleep(wait)

    def _build(self) -> Outgoing | None:
        image, self._pending = self._pending, None
        assert image is not None  # noqa: S101 - next_frame waited for it
        s = self.settings
        full = (0, 0, image.width, image.height)
        keyframe = self._keyframe_due or self._sent is None or self._sent.size != image.size
        box = full
        if not keyframe:
            assert self._sent is not None  # noqa: S101
            changed = changed_box(self._sent, image)
            if changed is None:
                return None  # the device already shows exactly this
            box = align_box(changed, s.format, image.width)
            keyframe = needs_keyframe(box, image.width, image.height, KEYFRAME_THRESHOLD)
            if keyframe:
                box = full
        region = encode_region(image, box, s.format, s.compression, s.window_bits)
        frame_id = self._next_frame_id()
        flags = FLAG_FULL_REFRESH if s.eink and keyframe else 0
        messages = chunk_messages(
            region,
            frame_id=frame_id,
            keyframe=keyframe,
            max_message_bytes=s.max_message_bytes,
            flags=flags,
        )
        now = self._monotonic()
        self._last_start = now
        self.credits -= 1
        self._unacked.append((frame_id, now))
        self._sent = image
        self._keyframe_due = False
        return Outgoing(frame_id, keyframe, box, messages)

    def sent(self) -> None:
        """The last chunk of the frame went out: the ack timer starts now."""
        if self._unacked:
            frame_id, _ = self._unacked.pop()
            self._unacked.append((frame_id, self._monotonic()))
        self.changed.set()

    async def pace(self, size: int) -> None:
        """Bandwidth cap: a token bucket of one second's worth of bits."""
        rate = self.settings.bandwidth_bps
        if rate <= 0:
            return
        now = self._monotonic()
        self._tokens = min(float(rate), self._tokens + (now - self._tokens_at) * rate)
        self._tokens_at = now
        self._tokens -= size * 8
        if self._tokens < 0:
            await self._sleep(-self._tokens / rate)
