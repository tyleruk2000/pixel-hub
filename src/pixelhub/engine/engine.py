"""The engine: reference-counted render sessions keyed by (app, width, height)."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.engine.frame import Frame, FrameSink, LatestFrameSlot
from pixelhub.engine.runtime import (
    AppRuntime,
    AppServices,
    AppStartError,
    ErrorListener,
    RenderEnvironment,
)
from pixelhub.engine.session import RenderSession, SessionKey
from pixelhub.engine.tasks import spawn
from pixelhub.sdk import DisplayMode, HealthStatus, Preferences

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Collection

    from pixelhub.clock import Clock
    from pixelhub.providers import ProviderKey
    from pixelhub.registry import AppRegistry, InstalledApp

log = logging.getLogger(__name__)

SNAPSHOT_TIMEOUT = 5.0
"""Seconds ``snapshot`` waits for an app to start and render its first frame."""


class EngineClosedError(RuntimeError):
    """The engine has shut down."""


class UnsupportedGeometryError(ValueError):
    """The app cannot render at the requested size."""


@dataclass(frozen=True, slots=True)
class Attachment:
    key: SessionKey
    sink: FrameSink


def _background_wake() -> None:
    """The listener that keeps an app running without a display (nothing to wake)."""


class _SlotSink:
    def __init__(self) -> None:
        self.slot = LatestFrameSlot()

    def submit(self, frame: Frame) -> None:
        self.slot.put(frame)

    def close(self) -> None:
        self.slot.close()


class Engine:
    """Owns app runtimes and render sessions.

    ``attach`` adds a sink to the session for ``(app, width, height)``, creating
    and starting it if needed; ``detach`` removes it, and the session (and the
    app, if it has no other sessions) stops when its last sink leaves.
    """

    def __init__(
        self,
        registry: AppRegistry,
        *,
        clock: Clock,
        brightness: int = 100,
        preferences: Preferences | None = None,
        on_error: ErrorListener | None = None,
        services: AppServices | None = None,
    ) -> None:
        self.registry = registry
        self.clock = clock
        self._env = RenderEnvironment(brightness, preferences or Preferences())
        self._runtimes = {
            app.manifest.id: AppRuntime(app, clock, self._env, on_error, services)
            for app in registry.all()
        }
        self._sessions: dict[SessionKey, RenderSession] = {}
        self._stopping: set[asyncio.Task[None]] = set()
        self._background: set[str] = set()
        self._closed = False

    @property
    def brightness(self) -> int:
        return self._env.brightness

    @property
    def preferences(self) -> Preferences:
        return self._env.preferences

    def set_brightness(self, brightness: int) -> None:
        self._env.brightness = brightness
        self._wake_all()

    def set_preferences(self, preferences: Preferences) -> None:
        """New system-wide preferences; every session re-renders with them now."""
        self._env.preferences = preferences
        self._wake_all()

    def _wake_all(self) -> None:
        for session in self._sessions.values():
            session.wake()

    def request_render_all(self) -> None:
        """Re-render every session now (e.g. after data was switched to simulation)."""
        self._wake_all()

    async def restart_running(self) -> None:
        """Restart every running app so ``start()`` sees new preferences or credentials."""
        for runtime in self._runtimes.values():
            if runtime.running:
                await runtime.restart()

    async def keep_running(self, app_ids: Collection[str]) -> None:
        """Run exactly these apps in the background too (start, update loop, no rendering),
        e.g. so they can watch their data and raise events while another app is shown."""
        wanted = {a for a in app_ids if a in self._runtimes}
        for app_id in sorted(self._background - wanted):
            self._background.discard(app_id)
            await self._runtimes[app_id].release(_background_wake)
        for app_id in sorted(wanted - self._background):
            try:
                await self._runtimes[app_id].acquire(_background_wake)
            except AppStartError:
                continue  # recorded in the app's health; retried when the set changes
            self._background.add(app_id)

    def provider_keys(self, app_id: str) -> tuple[ProviderKey, ...]:
        """Provider keys the app subscribed to in its current or last run."""
        self.registry.resolve(app_id)
        return self._runtimes[app_id].provider_keys

    async def reconfigure(self, app: InstalledApp) -> None:
        """Swap in a new instance of an installed app (new config) without dropping clients."""
        self.registry.replace(app)
        await self._runtimes[app.manifest.id].replace(app)

    def check(self, app_id: str, width: int, height: int) -> InstalledApp:
        """Validate that ``app_id`` exists and can render at this size."""
        app = self.registry.resolve(app_id)
        manifest = app.manifest
        if DisplayMode.MATRIX not in manifest.display_modes:
            raise UnsupportedGeometryError(f"app {app_id!r} does not render to a matrix")
        if width < manifest.min_width or height < manifest.min_height:
            raise UnsupportedGeometryError(
                f"app {app_id!r} needs at least {manifest.min_width}x{manifest.min_height}, "
                f"got {width}x{height}"
            )
        return app

    def attach(self, app_id: str, width: int, height: int, sink: FrameSink) -> Attachment:
        if self._closed:
            raise EngineClosedError("engine is shut down")
        self.check(app_id, width, height)
        key = SessionKey(app_id, width, height)
        session = self._sessions.get(key)
        if session is None:
            session = RenderSession(key, self._runtimes[app_id], self.clock, self._env)
            self._sessions[key] = session
            session.start()
            log.debug("session %s started", key)
        session.add_sink(sink)
        return Attachment(key, sink)

    async def detach(self, attachment: Attachment) -> None:
        session = self._sessions.get(attachment.key)
        if session is None or not session.remove_sink(attachment.sink):
            return  # already detached, or the session was stopped by shutdown()
        if session.sink_count == 0:
            del self._sessions[attachment.key]
            # Finish stopping even if the caller is cancelled (e.g. a client handler torn
            # down mid-cleanup); otherwise the app could be left running with no session.
            task = spawn(session.stop(), name=f"pixelhub-stop-{attachment.key.app_id}")
            self._stopping.add(task)
            task.add_done_callback(self._stopping.discard)
            await asyncio.shield(task)
            log.debug("session %s stopped", attachment.key)

    @asynccontextmanager
    async def attached(
        self, app_id: str, width: int, height: int, sink: FrameSink
    ) -> AsyncIterator[Attachment]:
        attachment = self.attach(app_id, width, height, sink)
        try:
            yield attachment
        finally:
            await self.detach(attachment)

    async def snapshot(self, app_id: str, width: int, height: int) -> Frame:
        """The current frame for ``(app, size)``, rendering one if no session is running."""
        sink = _SlotSink()
        async with self.attached(app_id, width, height, sink):
            async with asyncio.timeout(SNAPSHOT_TIMEOUT):
                frame = await sink.slot.get()
        if frame is None:
            raise EngineClosedError("engine shut down while rendering")
        return frame

    def session(self, app_id: str, width: int, height: int) -> RenderSession | None:
        return self._sessions.get(SessionKey(app_id, width, height))

    def sessions(self) -> list[RenderSession]:
        return list(self._sessions.values())

    def health(self, app_id: str) -> HealthStatus:
        self.registry.resolve(app_id)
        return self._runtimes[app_id].health()

    def is_running(self, app_id: str) -> bool:
        self.registry.resolve(app_id)
        return self._runtimes[app_id].running

    async def shutdown(self) -> None:
        """Stop every session (closing their sinks) and every running app."""
        self._closed = True
        sessions = list(self._sessions.values())
        self._sessions.clear()
        await asyncio.gather(*(session.stop() for session in sessions), *self._stopping)
        await self.keep_running(())
        log.info("engine stopped (%d sessions)", len(sessions))
