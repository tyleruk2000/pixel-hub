"""Display targets at run time: what each one shows, its frames, and input from it.

The main display is driven by the scheduler (``Hub``). Every other target has
a ``TargetRuntime`` here that follows its assignment (the main display's app,
one app, or a playlist rotating with the scheduler's rotation code), keeps one
engine attachment for its view (size, profile, tone) and holds the newest
frame for previews, pull requests and push streams.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from pydantic import ValidationError

from pixelhub.core.watch import Watched
from pixelhub.devices.profiles import render_profile_for
from pixelhub.devices.targets import FollowMain, ShowApp, ShowPlaylist, StoredTarget
from pixelhub.displays import to_panel
from pixelhub.engine import DisplayView, EngineClosedError, UnsupportedGeometryError
from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.engine.views import plan_view
from pixelhub.registry import UnknownAppError
from pixelhub.scheduler.rotation import Rotation, Step
from pixelhub.sdk import InputEvent
from pixelhub.settings import IDLE_APP
from pixelhub.store import TargetRecord

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from datetime import datetime

    from PIL import Image

    from pixelhub.clock import Clock
    from pixelhub.core.events import EventLog
    from pixelhub.core.hub import DisplayState
    from pixelhub.devices.capabilities import DisplayCapabilities
    from pixelhub.devices.link import DeviceLink
    from pixelhub.engine import Attachment, Engine, Frame
    from pixelhub.scheduler.model import AutomationSettings
    from pixelhub.sdk import InputAction
    from pixelhub.store import Store

log = logging.getLogger(__name__)


class Host(Protocol):
    """What targets need from the hub."""

    display: Watched[DisplayState]
    engine: Engine
    store: Store
    clock: Clock
    events: EventLog
    automation: AutomationSettings

    def is_enabled(self, app_id: str) -> bool: ...

    def main_next_change(self) -> datetime | None: ...

    def takeover_input(self, action: str) -> str | None:
        """Input while a takeover is announced (tap: stay, swipe: go); None: not used."""
        ...


@dataclass(frozen=True, slots=True)
class Acted:
    text: str
    changes: bool
    """The frame is expected to change (or must be resent) because of the action."""


def new_target_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def view_for(target: StoredTarget) -> DisplayView:
    """How a target wants frames, from its capabilities and settings."""
    caps = target.capabilities
    width, height = caps.logical_size(target.settings.orientation)
    tone = "colour" if caps.colour == "rgb" else caps.colour
    return DisplayView(
        width,
        height,
        render_profile_for(caps),
        tone="mono" if tone == "mono" else "gray" if tone == "gray" else "colour",
        paper=caps.technology == "eink",
        dither=target.settings.dither,
        capabilities=caps,
    )


@dataclass(eq=False)
class TargetRuntime:
    target: StoredTarget
    view: DisplayView
    link: DeviceLink | None = None
    """Paired devices only (None for virtual targets and revoked devices)."""
    app: str | None = None
    attachment: Attachment | None = None
    latest: Frame | None = None
    """The newest frame, upright at the view's size (after profile conversion)."""
    frames: Watched[int] = field(default_factory=lambda: Watched(0))
    rotation: Rotation = field(default_factory=Rotation)
    poke: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None
    next_switch: datetime | None = None
    """When the playlist moves on (playlist assignments)."""
    override: tuple[str, datetime] | None = None
    """A temporary app (the test pattern) and when it ends."""
    removed: bool = False

    @property
    def id(self) -> str:
        return self.target.id

    @property
    def capabilities(self) -> DisplayCapabilities:
        return self.target.capabilities

    def native_image(self) -> Image.Image | None:
        """The newest frame as the panel receives it (turned for its mounting)."""
        if self.latest is None:
            return None
        return to_panel(self.latest, self.target.settings.orientation).to_image()


class _Sink:
    def __init__(self, runtime: TargetRuntime) -> None:
        self._runtime = runtime

    def submit(self, frame: Frame) -> None:
        self._runtime.latest = frame
        self._runtime.frames.set(self._runtime.frames.value + 1)

    def close(self) -> None:
        """The engine shut down; the runtime keeps its last frame."""


class TargetService:
    def __init__(self, host: Host) -> None:
        self._host = host
        self._runtimes: dict[str, TargetRuntime] = {}
        self._started = False
        self.problems: list[str] = []
        """Stored targets that failed to load (shown in health)."""

    # -- loading and lifecycle ---------------------------------------------------------

    def load(self) -> list[StoredTarget]:
        """Read stored targets; invalid documents are reported and skipped."""
        loaded = []
        for record in self._host.store.targets():
            try:
                loaded.append(StoredTarget.model_validate(record.document))
            except ValidationError as exc:
                message = (
                    f"stored display target {record.id} is invalid: {exc.error_count()} error(s)"
                )
                log.warning("%s: %s", message, exc)
                self.problems.append(message)
        return loaded

    def add(self, target: StoredTarget, link: DeviceLink | None) -> TargetRuntime:
        runtime = TargetRuntime(target, view_for(target), link)
        self._runtimes[target.id] = runtime
        if self._started:
            runtime.task = spawn(self._follow(runtime), name=f"pixelhub-target-{target.id}")
        return runtime

    def start(self) -> None:
        self._started = True
        for runtime in self._runtimes.values():
            runtime.task = spawn(self._follow(runtime), name=f"pixelhub-target-{runtime.id}")

    async def stop(self) -> None:
        self._started = False
        for runtime in list(self._runtimes.values()):
            await self._stop(runtime)

    async def _stop(self, runtime: TargetRuntime) -> None:
        if runtime.task is not None:
            task, runtime.task = runtime.task, None
            await cancel_and_wait(task)

    async def remove(self, target_id: str) -> TargetRuntime | None:
        runtime = self._runtimes.pop(target_id, None)
        if runtime is not None:
            await self._stop(runtime)
            runtime.removed = True
            runtime.frames.set(runtime.frames.value + 1)  # wakes anyone streaming it
        return runtime

    @asynccontextmanager
    async def transient(self, target: StoredTarget) -> AsyncIterator[TargetRuntime]:
        """A runtime for a display that is not stored (the emulator's profile previews)."""
        runtime = TargetRuntime(target, view_for(target))
        runtime.task = spawn(self._follow(runtime), name="pixelhub-target-preview")
        try:
            yield runtime
        finally:
            await self._stop(runtime)

    # -- reading -----------------------------------------------------------------------

    def get(self, target_id: str) -> TargetRuntime | None:
        return self._runtimes.get(target_id)

    def all(self) -> list[TargetRuntime]:
        return list(self._runtimes.values())

    # -- changing ----------------------------------------------------------------------

    async def save(self, target: StoredTarget) -> None:
        await asyncio.to_thread(
            self._host.store.put_target, TargetRecord(target.id, target.model_dump(mode="json"))
        )

    def replace(self, target: StoredTarget) -> TargetRuntime:
        """Apply new settings to a running target (re-attaching if its view changed)."""
        runtime = self._runtimes[target.id]
        runtime.target = target
        view = view_for(target)
        if view != runtime.view:
            runtime.view = view
            runtime.app = None  # forces a new attachment
        runtime.poke.set()
        return runtime

    def poke_all(self) -> None:
        """Settings the assignments depend on changed (playlists, enabled apps)."""
        for runtime in self._runtimes.values():
            runtime.poke.set()

    # -- following the assignment ------------------------------------------------------

    def _available(self, runtime: TargetRuntime) -> set[str]:
        host = self._host
        return {
            app_id
            for app_id in host.engine.registry.apps
            if host.is_enabled(app_id) and self._fits(app_id, runtime.view)
        }

    def _fits(self, app_id: str, view: DisplayView) -> bool:
        manifest = self._host.engine.registry.resolve(app_id).manifest
        plan = plan_view(view, manifest.profiles, (manifest.min_width, manifest.min_height))
        try:
            self._host.engine.check(app_id, plan.width, plan.height)
        except UnsupportedGeometryError:
            return False
        return True

    def _choose(self, runtime: TargetRuntime, now: datetime) -> str:
        """The app the target should show now (and set ``next_switch`` for playlists)."""
        assignment = runtime.target.assignment
        runtime.next_switch = None
        if runtime.override is not None:
            app, until = runtime.override
            if now < until:
                runtime.next_switch = until
                return app
            runtime.override = None
        if isinstance(assignment, FollowMain):
            return self._host.display.value.app
        available = self._available(runtime)
        if isinstance(assignment, ShowApp):
            return assignment.app if assignment.app in available else IDLE_APP
        steps = self._playlist_steps(assignment)
        index = runtime.rotation.step(assignment.playlist, steps, available, now, runtime.app or "")
        if index is None:
            return IDLE_APP
        runtime.next_switch = runtime.rotation.deadline
        return steps[index].app

    def _playlist_steps(self, assignment: ShowPlaylist) -> list[Step]:
        playlist = next(
            (p for p in self._host.automation.playlists if p.id == assignment.playlist), None
        )
        if playlist is None:
            return []
        return [Step(i.app, i.duration_s or playlist.default_dwell_s) for i in playlist.items]

    async def _follow(self, runtime: TargetRuntime) -> None:
        host = self._host
        try:
            while True:
                runtime.poke.clear()
                state = host.display.value
                app = self._choose(runtime, host.clock.now())
                if app != runtime.app or runtime.attachment is None:
                    await self._attach(runtime, app)
                await self._wait(runtime, state)
        finally:
            if runtime.attachment is not None:
                attachment, runtime.attachment = runtime.attachment, None
                await host.engine.detach(attachment)

    async def _attach(self, runtime: TargetRuntime, app: str) -> None:
        engine = self._host.engine
        old, runtime.attachment = runtime.attachment, None
        runtime.app = app
        for candidate in dict.fromkeys((app, IDLE_APP)):
            try:
                runtime.attachment = engine.attach_view(candidate, runtime.view, _Sink(runtime))
                runtime.app = candidate
                break
            except (UnsupportedGeometryError, UnknownAppError) as exc:
                log.warning("display target %s cannot show %s: %s", runtime.id, candidate, exc)
            except EngineClosedError:
                break
        if old is not None:
            await engine.detach(old)

    async def _wait(self, runtime: TargetRuntime, state: DisplayState) -> None:
        host = self._host
        waits: set[asyncio.Future[object]] = {asyncio.ensure_future(runtime.poke.wait())}
        if isinstance(runtime.target.assignment, FollowMain):
            waits.add(asyncio.ensure_future(host.display.wait_change(state)))
        if runtime.next_switch is not None:
            waits.add(asyncio.ensure_future(host.clock.sleep_until(runtime.next_switch)))
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in waits:
                waiter.cancel()

    def show_temporarily(self, runtime: TargetRuntime, app: str, until: datetime) -> None:
        """Show ``app`` until ``until`` (e.g. the test pattern), then the assignment again."""
        runtime.override = (app, until)
        runtime.poke.set()

    def next_switch(self, runtime: TargetRuntime) -> datetime | None:
        """When the target's app may change by itself (playlist step or main display)."""
        if runtime.override is None and isinstance(runtime.target.assignment, FollowMain):
            return self._host.main_next_change()
        return runtime.next_switch

    # -- input (§9) --------------------------------------------------------------------

    def act(
        self, runtime: TargetRuntime, action: InputAction, x: int | None, y: int | None
    ) -> Acted:
        """Apply one named action: what happened (for logs and the API), and whether the
        display's frame is now expected to change."""
        assignment = runtime.target.assignment
        if isinstance(assignment, FollowMain) and runtime.override is None:
            choice = self._host.takeover_input(action)
            if choice is not None:
                return Acted(f"takeover: {choice}", changes=True)
        if isinstance(assignment, ShowPlaylist) and action in ("next", "previous"):
            steps = self._playlist_steps(assignment)
            now = self._host.clock.now()
            delta = 1 if action == "next" else -1
            if runtime.rotation.skip(steps, self._available(runtime), now, delta) is not None:
                runtime.poke.set()
                return Acted(f"playlist {action}", changes=True)
        if runtime.app is None:
            return Acted("ignored", changes=False)
        if action == "refresh" and runtime.link is not None:
            runtime.link.resend_full = True
            return Acted("full refresh requested", changes=True)
        event = InputEvent(action, x, y, runtime.id)
        handled = self._host.engine.deliver_input(runtime.app, event)
        if handled:
            return Acted(f"{action} → {runtime.app}", changes=True)
        return Acted(f"{action} (not handled)", changes=False)
