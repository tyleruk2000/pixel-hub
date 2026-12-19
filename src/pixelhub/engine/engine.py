"""The engine: reference-counted render sessions keyed by (app, width, height)."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from pixelhub.engine.frame import Frame, FrameSink, LatestFrameSlot
from pixelhub.engine.runtime import (
    ActionUnavailableError,
    AppRuntime,
    AppServices,
    AppStartError,
    ErrorListener,
    Overlay,
    RenderEnvironment,
)
from pixelhub.engine.session import RenderSession, SessionKey
from pixelhub.engine.tasks import spawn
from pixelhub.engine.views import ConvertingSink, DisplayView, plan_view
from pixelhub.render.themes import PanelTheme
from pixelhub.sdk import (
    ActionError,
    AppAction,
    DisplayMode,
    HealthStatus,
    InputEvent,
    Preferences,
    RenderProfile,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Collection
    from datetime import datetime

    from pixelhub.clock import Clock
    from pixelhub.providers import ProviderKey
    from pixelhub.registry import AppRegistry, InstalledApp
    from pixelhub.sdk import AppStorage, DisplayCapabilities

log = logging.getLogger(__name__)

SNAPSHOT_TIMEOUT = 5.0
"""Seconds ``snapshot`` waits for an app to start and render its first frame."""


class EngineClosedError(RuntimeError):
    """The engine has shut down."""


class UnsupportedGeometryError(ValueError):
    """The app cannot render at the requested size."""


class UnknownActionError(LookupError):
    """The app does not declare that action."""


async def _first_frame(sink: _SlotSink) -> Frame:
    async with asyncio.timeout(SNAPSHOT_TIMEOUT):
        frame = await sink.slot.get()
    if frame is None:
        raise EngineClosedError("engine shut down while rendering")
    return frame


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
        self._on_error = on_error
        # A private app shares the provider pool, but only the shared instance feeds automation.
        self._target_services = replace(services, events=lambda _event: None) if services else None
        self._runtimes = {
            app.manifest.id: AppRuntime(app, clock, self._env, on_error, services)
            for app in registry.all()
        }
        self._sessions: dict[SessionKey, RenderSession] = {}
        self._stopping: set[asyncio.Task[None]] = set()
        self._background: set[str] = set()
        self._actions: dict[asyncio.Task[None], str] = {}
        self._closed = False

    @property
    def brightness(self) -> int:
        return self._env.brightness

    @property
    def preferences(self) -> Preferences:
        return self._env.preferences

    def set_theme(self, theme: PanelTheme) -> None:
        if theme != self._env.theme:
            self._env.theme = theme
            self._wake_all()

    def set_brightness(self, brightness: int) -> None:
        self._env.brightness = brightness
        self._wake_all()

    def set_preferences(self, preferences: Preferences) -> None:
        """New system-wide preferences; every session re-renders with them now."""
        self._env.preferences = preferences
        self._wake_all()

    def set_overlay(self, overlay: Overlay | None) -> None:
        """What every session draws over its app's frame (None: nothing)."""
        self._env.overlay = overlay
        self._wake_all()

    def _wake_all(self) -> None:
        for session in self._sessions.values():
            session.wake()

    def request_render_all(self) -> None:
        """Re-render every session now (e.g. after data was switched to simulation)."""
        self._wake_all()

    async def restart_running(self) -> None:
        """Restart every running app so ``start()`` sees new preferences or credentials."""
        instances = {key.instance for key in self._sessions if key.instance is not None}
        for runtime in (*self._runtimes.values(), *instances):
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

    async def hold(self, app_id: str, wake: Callable[[], None]) -> None:
        """Keep the app running for a consumer that reads ``state()`` but draws nothing
        (a browser dashboard). ``wake`` is called whenever the app asks to be redrawn.
        Reference counted with sessions; raises ``AppStartError`` if it cannot start."""
        if self._closed:
            raise EngineClosedError("engine is shut down")
        await self._runtimes[self.registry.resolve(app_id).manifest.id].acquire(wake)

    async def release(self, app_id: str, wake: Callable[[], None]) -> None:
        """Undo ``hold``; the app stops if nothing else uses it."""
        runtime = self._runtimes.get(app_id)
        if runtime is not None:
            await runtime.release(wake)

    def provider_keys(self, app_id: str) -> tuple[ProviderKey, ...]:
        """Provider keys the app subscribed to in its current or last run."""
        self.registry.resolve(app_id)
        return self._runtimes[app_id].provider_keys

    async def reconfigure(self, app: InstalledApp) -> None:
        """Swap in a new instance of an installed app (new config) without dropping clients."""
        self.registry.replace(app)
        await self._runtimes[app.manifest.id].replace(app)

    def target_instance(self, target_id: str, app: InstalledApp) -> AppRuntime:
        """A configured display's private lifecycle, using the common provider pool."""
        return AppRuntime(
            app,
            self.clock,
            self._env,
            self._on_error,
            self._target_services,
            storage_id=f"{target_id}.{app.manifest.id}",
        )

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
        """Attach ``sink`` to the app's matrix layout at ``width x height``."""
        self.check(app_id, width, height)
        return self._attach(SessionKey(app_id, width, height), sink, None)

    def attach_view(
        self,
        app_id: str,
        view: DisplayView,
        sink: FrameSink,
        *,
        instance: AppRuntime | None = None,
        show_announcement: bool = True,
    ) -> Attachment:
        """Attach ``sink`` to frames for ``view``: the app's native layout for the view's
        profile, else its matrix layout scaled and toned to the view (``engine.views``)."""
        manifest = self.registry.resolve(app_id).manifest
        plan = plan_view(view, manifest.profiles, (manifest.min_width, manifest.min_height))
        self.check(app_id, plan.width, plan.height)
        if plan.convert:
            sink = ConvertingSink(sink, view, plan.scale)
        theme = (
            view.theme
            if view.tone == "colour" and not view.paper and view.profile != RenderProfile.EINK
            else "instrument"
        )
        key = SessionKey(
            app_id, plan.width, plan.height, plan.profile, instance, show_announcement, theme
        )
        return self._attach(key, sink, view.capabilities)

    def _attach(
        self, key: SessionKey, sink: FrameSink, capabilities: DisplayCapabilities | None
    ) -> Attachment:
        if self._closed:
            raise EngineClosedError("engine is shut down")
        session = self._sessions.get(key)
        if session is None:
            runtime = key.instance or self._runtimes[key.app_id]
            session = RenderSession(key, runtime, self.clock, self._env, capabilities)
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
            return await _first_frame(sink)

    async def snapshot_view(self, app_id: str, view: DisplayView) -> Frame:
        """The current frame for ``app`` on ``view`` (see ``attach_view``)."""
        sink = _SlotSink()
        attachment = self.attach_view(app_id, view, sink)
        try:
            return await _first_frame(sink)
        finally:
            await self.detach(attachment)

    def next_change(self, attachment: Attachment) -> datetime | None:
        """When the app expects the attachment's frames to change next (``next_change``)."""
        session = self._sessions.get(attachment.key)
        if session is None:
            return None
        runtime = attachment.key.instance or self._runtimes[attachment.key.app_id]
        plugin = runtime.app.plugin
        try:
            return plugin.next_change(session.context(self.clock.now()))
        except Exception:
            log.exception("app %s raised in next_change()", attachment.key.app_id)
            return None

    def deliver_input(
        self, app_id: str, event: InputEvent, *, instance: AppRuntime | None = None
    ) -> bool:
        """Give a named input action to the app; its sessions re-render if it handled it.

        Input the app's ``on_input`` leaves alone runs the first available manifest action
        bound to that input (in the background)."""
        runtime = instance or self._runtimes[self.registry.resolve(app_id).manifest.id]
        if not runtime.running:
            return False
        try:
            handled = runtime.app.plugin.on_input(event)
        except Exception:
            log.exception("app %s raised in on_input()", app_id, extra={"app_id": app_id})
            return False
        if handled:
            runtime.request_render()
            return True
        action = self._input_action(runtime, event)
        if action is None:
            return False
        task = spawn(self._input_run(runtime, action), name=f"pixelhub-action-{app_id}")
        self._actions[task] = event.target
        task.add_done_callback(self._actions.pop)
        return True

    async def finish_target_inputs(self, target_id: str) -> None:
        """Let a removed display's already accepted actions finish before deleting its state."""
        pending = {task for task, target in self._actions.items() if target == target_id}
        if pending:
            await asyncio.wait(pending)

    def _input_action(self, runtime: AppRuntime, event: InputEvent) -> AppAction | None:
        bound = [a for a in runtime.app.manifest.actions if a.input == event.action]
        if not bound:
            return None
        try:
            state = runtime.app.plugin.state()
        except Exception:
            log.exception("app %s raised in state()", runtime.app_id)
            return None
        return next((a for a in bound if a.available(state)), None)

    async def _input_run(self, runtime: AppRuntime, action: AppAction) -> None:
        try:
            await runtime.run_action(action, "input")
        except (ActionError, ActionUnavailableError, AppStartError) as exc:
            log.info("input action %s/%s refused: %s", runtime.app_id, action.id, exc)

    def shared_runtime(self, app_id: str) -> AppRuntime:
        """The default instance, also used by displays without an override."""
        return self._runtimes[self.registry.resolve(app_id).manifest.id]

    async def run_action(
        self,
        app_id: str,
        action_id: str,
        *,
        source: str = "api",
        instance: AppRuntime | None = None,
        target_id: str | None = None,
        revision: str | None = None,
    ) -> AppAction:
        """Run one of the app's declared actions (starting the app meanwhile if nothing
        shows it). Raises ``UnknownActionError``, ``ActionUnavailableError``,
        ``AppStartError`` or the app's ``ActionError``."""
        if self._closed:
            raise EngineClosedError("engine is shut down")
        runtime = instance or self.shared_runtime(app_id)
        app = runtime.app
        action = app.manifest.action(action_id)
        if action is None:
            raise UnknownActionError(f"{app.manifest.name} has no action {action_id!r}")
        run = runtime.run_action(action, source, revision=revision)
        if target_id is None:
            await run
        else:
            # Accept before yielding, so removal drains this action before deleting storage.
            # Never hold the devices' configuration lock over arbitrary plugin/network I/O.
            task = asyncio.create_task(run, name=f"pixelhub-action-{target_id}-{app_id}")
            self._actions[task] = target_id
            task.add_done_callback(self._actions.pop)
            await task
        return action

    def actions(
        self, app_id: str, *, instance: AppRuntime | None = None
    ) -> list[tuple[AppAction, bool]]:
        """The app's actions with whether each is offered now (from its ``state()``)."""
        app = (instance or self.shared_runtime(app_id)).app
        if not app.manifest.actions:
            return []
        try:
            state = app.plugin.state()
        except Exception:
            log.exception("app %s raised in state()", app_id, extra={"app_id": app_id})
            state = {}
        return [(a, a.available(state)) for a in app.manifest.actions]

    def storage(self, app_id: str) -> AppStorage:
        """The app's persistent key/value store (the one ``ctx.storage`` hands out)."""
        return self._runtimes[self.registry.resolve(app_id).manifest.id].storage

    def session(
        self, app_id: str, width: int, height: int, profile: RenderProfile = RenderProfile.MATRIX
    ) -> RenderSession | None:
        return self._sessions.get(SessionKey(app_id, width, height, profile))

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
        if self._actions:
            # The caller handles refusals. Shutdown only waits for the storage flush.
            await asyncio.wait(tuple(self._actions))
        await self.keep_running(())
        log.info("engine stopped (%d sessions)", len(sessions))
