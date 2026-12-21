"""The LED panel service: starts the HUB75 driver once, feeds it the main display, reports status.

The driver can only be started while the process is still root (before the
privilege drop in ``pixelhub.cli``), so it is started once, at boot, with the
stored settings. Afterwards brightness, rotation, colour correction and
switching the output off and on are applied live; every other driver option
is recorded as "restart required" (``PANEL_DRIVER_FIELDS``).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from pixelhub.displays.hub75 import (
    DriverError,
    DriverState,
    Hub75Display,
    MatrixLike,
    library_version,
    open_matrix,
)
from pixelhub.engine import EngineClosedError, UnsupportedGeometryError
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.privileges import running_as
from pixelhub.settings import PANEL_DRIVER_FIELDS, DisplaySettings, PanelSettings

if TYPE_CHECKING:
    from pixelhub.core.events import EventLog
    from pixelhub.core.hub import DisplayState
    from pixelhub.core.watch import Watched
    from pixelhub.engine import Attachment, Engine, Frame

log = logging.getLogger(__name__)

MatrixOpener = Callable[[PanelSettings, int], MatrixLike]


class PanelStatus(BaseModel):
    state: Literal["not_installed", "disabled", "running", "error"]
    message: str | None
    library_version: str | None
    running_as: str
    restart_required: bool
    restart_reasons: list[str]
    """Settings that differ from what the driver was started with."""
    active: PanelSettings | None
    """The settings the driver is running with, if it started."""
    frames_shown: int
    frames_dropped: int


class _Sink:
    """One engine attachment's view of the output (the output outlives attachments)."""

    def __init__(self, output: Hub75Display) -> None:
        self._output = output

    def submit(self, frame: Frame) -> None:
        self._output.submit(frame)

    def close(self) -> None:
        """The session ended; the service closes the output itself."""


def _target_of(attachment: Attachment | None) -> tuple[str, int, int] | None:
    if attachment is None:
        return None
    key = attachment.key
    return key.app_id, key.width, key.height


class PanelService:
    def __init__(
        self,
        settings: PanelSettings,
        display_settings: DisplaySettings,
        *,
        engine: Engine,
        display: Watched[DisplayState],
        events: EventLog,
        opener: MatrixOpener = open_matrix,
    ) -> None:
        self._settings = settings
        self._display_settings = display_settings
        self._engine = engine
        self._display = display
        self._events = events
        self._opener = opener
        self._output: Hub75Display | None = None
        self._active: PanelSettings | None = None
        self._state = DriverState.DISABLED
        self._message: str | None = None
        self._changed = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def settings(self) -> PanelSettings:
        return self._settings

    # -- lifecycle -----------------------------------------------------------------------

    def initialise(self) -> None:
        """Start the driver if the output is enabled. Blocking; call before serving."""
        if self._output is not None or not self._settings.enabled:
            return
        settings, display = self._settings, self._display_settings
        width, height = settings.size
        if (display.width, display.height) != (width, height):
            message = (
                f"the display is {display.width}x{display.height} but the panel layout is "
                f"{settings.describe()}; save the LED panel settings again"
            )
            self._not_started(DriverError(DriverState.ERROR, message))
            return
        try:
            matrix = self._opener(settings, display.brightness)
        except DriverError as exc:
            self._not_started(exc)
            return
        self._output = Hub75Display(
            matrix,
            width=width,
            height=height,
            rotation=display.rotation,
            brightness=display.brightness,
            colour=settings.colour,
            on_error=self._output_error,
        )
        self._active = settings
        self._state, self._message = DriverState.RUNNING, None
        log.info("LED panel driver started: %s, %s", settings.describe(), settings.hardware_mapping)
        self._events.emit("display.panel", f"LED panel started: {settings.describe()}")

    def refuse(self, message: str) -> None:
        """Do not start the driver, and say why (only matters if the output is enabled)."""
        if self._settings.enabled:
            self._not_started(DriverError(DriverState.ERROR, message))

    def _not_started(self, exc: DriverError) -> None:
        self._state, self._message = exc.state, exc.message
        log.error("LED panel: %s", exc.message)
        self._events.emit("display.panel", f"LED panel not started: {exc.message}", level="error")

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._task = spawn(self._follow(), name="pixelhub-panel")

    async def stop(self) -> None:
        """Detach, blank the panel and wait (off the event loop) for the worker to finish."""
        if self._task is not None:
            await cancel_and_wait(self._task)
            self._task = None
        if self._output is not None:
            output, self._output = self._output, None
            output.close()
            if not await asyncio.to_thread(output.join):
                log.warning("LED panel worker did not stop in time")

    # -- live changes --------------------------------------------------------------------

    def update(self, settings: PanelSettings, display: DisplaySettings) -> None:
        """New stored settings: apply what can be applied live; the rest waits for a restart."""
        self._settings, self._display_settings = settings, display
        if self._output is not None:
            self._output.configure(
                rotation=display.rotation,
                brightness=display.brightness,
                colour=settings.colour,
                showing=settings.enabled,
            )
        self._changed.set()

    def restart_reasons(self) -> list[str]:
        settings = self._settings
        if self._active is None:
            return ["enabled"] if settings.enabled else []
        if not settings.enabled:
            return []
        return [f for f in PANEL_DRIVER_FIELDS if getattr(settings, f) != getattr(self._active, f)]

    def status(self) -> PanelStatus:
        output = self._output
        state, message = self._state, self._message
        if output is not None:
            if not self._settings.enabled:
                state, message = DriverState.DISABLED, "Output is off; the panel is blank."
            elif output.error is not None:
                state, message = DriverState.ERROR, output.error
        elif state == DriverState.DISABLED and self._settings.enabled:
            message = "Output was off when PixelHub started; restart PixelHub to start the driver."
        reasons = self.restart_reasons()
        return PanelStatus(
            state=state.value,
            message=message,
            library_version=library_version(),
            running_as=running_as(),
            restart_required=bool(reasons),
            restart_reasons=reasons,
            active=self._active,
            frames_shown=output.frames_shown if output else 0,
            frames_dropped=output.dropped if output else 0,
        )

    def _output_error(self, error: str | None) -> None:
        """Called on the worker thread."""
        if error is None or self._loop is None:
            return
        self._loop.call_soon_threadsafe(
            lambda: self._events.emit("display.panel", error, level="error"),
        )

    # -- feeding the main display --------------------------------------------------------

    async def _follow(self) -> None:
        """Keep one attachment to the main display's session while the output is on."""
        attachment: Attachment | None = None
        try:
            while True:
                self._changed.clear()
                state = self._display.value
                target = self._target(state)
                if target != _target_of(attachment):
                    if attachment is not None:
                        await self._engine.detach(attachment)
                        attachment = None
                    if target is not None and self._output is not None:
                        attachment = self._attach(target, self._output)
                await self._wait_change(state)
        finally:
            if attachment is not None:
                await self._engine.detach(attachment)

    def _target(self, state: DisplayState) -> tuple[str, int, int] | None:
        if self._output is None or not self._settings.enabled:
            return None
        return state.app, state.width, state.height

    def _attach(self, target: tuple[str, int, int], output: Hub75Display) -> Attachment | None:
        try:
            return self._engine.attach(*target, _Sink(output))
        except (UnsupportedGeometryError, EngineClosedError) as exc:
            log.warning("LED panel cannot show %s: %s", target[0], exc)
            return None

    async def _wait_change(self, state: DisplayState) -> None:
        changed = asyncio.ensure_future(self._display.wait_change(state))
        poked = asyncio.ensure_future(self._changed.wait())
        try:
            await asyncio.wait({changed, poked}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            changed.cancel()
            poked.cancel()
