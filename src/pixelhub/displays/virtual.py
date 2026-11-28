"""The browser emulator's display: frames for one WebSocket client."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.engine import Frame, LatestFrameSlot

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


class VirtualDisplay:
    """One subscriber of a render session, delivering only the newest frame.

    The engine's session fans out to any number of these; each holds at most
    one pending frame, so a slow client drops frames instead of growing memory.
    """

    def __init__(self, width: int, height: int) -> None:
        self._width = width
        self._height = height
        self._slot = LatestFrameSlot()

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def dropped(self) -> int:
        """Frames skipped because the client had not taken the previous one yet."""
        return self._slot.dropped

    def submit(self, frame: Frame) -> None:
        self._slot.put(frame)

    def close(self) -> None:
        self._slot.close()

    async def frames(self) -> AsyncIterator[Frame]:
        """Yield frames as they arrive; ends when the display is closed."""
        while (frame := await self._slot.get()) is not None:
            yield frame
