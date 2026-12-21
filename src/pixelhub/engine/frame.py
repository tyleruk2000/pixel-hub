"""Frames, the sink protocol sessions publish to, and a latest-only mailbox."""

from __future__ import annotations

import asyncio
import io
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from PIL import Image

if TYPE_CHECKING:
    from datetime import datetime


@dataclass(frozen=True, slots=True)
class Frame:
    """An RGB888 row-major framebuffer of exactly ``width * height * 3`` bytes."""

    app_id: str
    width: int
    height: int
    data: bytes
    rendered_at: datetime
    error: bool = False
    """True when this is an error card rather than the app's own output."""

    def __post_init__(self) -> None:
        if len(self.data) != self.width * self.height * 3:
            raise ValueError(
                f"frame data is {len(self.data)} bytes, expected {self.width * self.height * 3}"
            )

    def to_image(self) -> Image.Image:
        return Image.frombytes("RGB", (self.width, self.height), self.data)

    def to_png(self) -> bytes:
        buffer = io.BytesIO()
        self.to_image().save(buffer, format="PNG")
        return buffer.getvalue()


class FrameSink(Protocol):
    """Receives frames from a render session. ``submit`` must not block."""

    def submit(self, frame: Frame) -> None: ...

    def close(self) -> None:
        """The session ended (engine shutdown); no more frames will arrive."""
        ...


class LatestFrameSlot:
    """A queue of size one that always holds the newest frame.

    A slow consumer skips frames instead of buffering them, so memory per
    consumer is bounded to one frame regardless of how far behind it falls.
    """

    def __init__(self) -> None:
        self._frame: Frame | None = None
        self._ready = asyncio.Event()
        self._closed = False
        self.dropped = 0
        """Frames replaced before the consumer took them."""

    def put(self, frame: Frame) -> None:
        if self._closed:
            return
        if self._frame is not None:
            self.dropped += 1
        self._frame = frame
        self._ready.set()

    def close(self) -> None:
        self._closed = True
        self._ready.set()

    @property
    def closed(self) -> bool:
        return self._closed

    async def get(self) -> Frame | None:
        """The newest frame; waits if there is none. None once closed and drained."""
        await self._ready.wait()
        frame, self._frame = self._frame, None
        if not self._closed:
            self._ready.clear()
        return frame
