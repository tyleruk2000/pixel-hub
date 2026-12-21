"""The HUB75 display adapter: pushes the newest frame to the panel from one worker thread.

Why a dedicated thread rather than the event loop: ``SwapOnVSync`` blocks
until the driver's refresh thread reaches the next vertical sync, and
``SetImage`` walks every pixel. Neither cost has been measured on a Pi Zero
2 W, so neither may run on the event loop. One long-lived thread (rather than
``asyncio.to_thread`` per frame) keeps the canvas pair owned by a single
thread, keeps frames in order and never competes for the default executor.

The thread sleeps on a condition variable and wakes only for a new frame, a
settings change or shutdown: no polling. ``submit`` replaces any frame not
yet shown (latest wins), so a slow panel drops frames instead of queueing.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from pixelhub.displays.hub75.colour import apply_table, colour_table
from pixelhub.displays.orientation import to_panel

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.displays.hub75.driver import FrameCanvasLike, MatrixLike
    from pixelhub.engine import Frame
    from pixelhub.settings import ColourCorrection

log = logging.getLogger(__name__)

JOIN_TIMEOUT = 2.0


@dataclass(frozen=True, slots=True)
class OutputConfig:
    """What the worker applies to every frame; replaced as a whole on each change."""

    rotation: int
    brightness: int
    table: list[int] | None
    showing: bool
    """False blanks the panel (output switched off) while keeping the driver running."""


class Hub75Display:
    """A ``DisplayAdapter`` for a started ``rgbmatrix.RGBMatrix``.

    ``width``/``height`` are the panel as wired. Frames arrive upright at the
    logical size and are turned with ``to_panel``. All driver calls happen on
    the worker thread; every public method only takes a lock briefly.
    """

    def __init__(
        self,
        matrix: MatrixLike,
        *,
        width: int,
        height: int,
        rotation: int,
        brightness: int,
        colour: ColourCorrection,
        on_error: Callable[[str | None], None] | None = None,
    ) -> None:
        self._matrix = matrix
        self._width = width
        self._height = height
        self._on_error = on_error
        self._config = OutputConfig(rotation, brightness, colour_table(colour), showing=True)
        self._cond = threading.Condition()
        self._pending: Frame | None = None
        self._last: Frame | None = None
        self._redraw = False
        self._stopping = False
        self._error: str | None = None
        self.frames_shown = 0
        self.dropped = 0
        self._canvas: FrameCanvasLike = matrix.CreateFrameCanvas()
        self._thread = threading.Thread(target=self._run, name="pixelhub-hub75", daemon=True)
        self._thread.start()

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def error(self) -> str | None:
        return self._error

    # -- called from the event loop ------------------------------------------------------

    def submit(self, frame: Frame) -> None:
        with self._cond:
            if self._pending is not None:
                self.dropped += 1
            self._pending = frame
            self._cond.notify()

    def configure(
        self,
        *,
        rotation: int | None = None,
        brightness: int | None = None,
        colour: ColourCorrection | None = None,
        showing: bool | None = None,
    ) -> None:
        """Change how frames are shown; the last frame is redrawn with the new values."""
        config = self._config
        new = replace(
            config,
            rotation=config.rotation if rotation is None else rotation,
            brightness=config.brightness if brightness is None else brightness,
            table=config.table if colour is None else colour_table(colour),
            showing=config.showing if showing is None else showing,
        )
        with self._cond:
            if new != self._config:
                self._config = new
                self._redraw = True
                self._cond.notify()

    def close(self) -> None:
        """Ask the worker to blank the panel and stop; ``join`` waits for it."""
        with self._cond:
            self._stopping = True
            self._cond.notify()

    def join(self, timeout: float = JOIN_TIMEOUT) -> bool:
        """Blocking: run it off the event loop. True if the worker finished."""
        self._thread.join(timeout)
        return not self._thread.is_alive()

    # -- worker thread -------------------------------------------------------------------

    def _run(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(self._has_work)
                if self._stopping:
                    break
                if self._pending is not None:
                    self._last, self._pending = self._pending, None
                frame, config, self._redraw = self._last, self._config, False
            if frame is not None:
                self._guarded(self._show, frame, config)
        self._guarded(self._blank)

    def _has_work(self) -> bool:
        return self._stopping or self._redraw or self._pending is not None

    def _guarded(self, action: Callable[..., None], *args: object) -> None:
        try:
            action(*args)
        except Exception as exc:  # noqa: BLE001 - reported in the panel status, thread lives on
            self._report(f"LED panel output failed: {exc}")
        else:
            self._report(None)

    def _report(self, error: str | None) -> None:
        if error == self._error:
            return
        self._error = error
        if error is not None:
            log.error("%s", error)
        if self._on_error is not None:
            self._on_error(error)

    def _show(self, frame: Frame, config: OutputConfig) -> None:
        if not config.showing or config.brightness == 0:
            self._blank()
            return
        image = to_panel(frame, config.rotation).to_image()
        if image.size != (self._width, self._height):
            raise ValueError(
                f"the frame is {image.width}x{image.height} but the panel driver was started "
                f"for {self._width}x{self._height}; restart PixelHub to apply the new layout"
            )
        # The driver applies brightness while pixels are set, so set it before SetImage.
        if self._matrix.brightness != config.brightness:
            self._matrix.brightness = config.brightness
        self._canvas.SetImage(apply_table(image, config.table))
        self._canvas = self._matrix.SwapOnVSync(self._canvas)
        self.frames_shown += 1

    def _blank(self) -> None:
        self._canvas.Clear()
        self._canvas = self._matrix.SwapOnVSync(self._canvas)
