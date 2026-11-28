"""Which app the main display shows.

Three sources decide, highest first:

1. a temporary **override** (diagnostics today; event interruptions later), which
   ends at a deadline and hands the display back;
2. timed **rotation** through the playlist, skipping apps that are not available;
3. the **manual** selection, else the first available app, else the idle app.

The scheduler only computes and announces the active app; the hub persists
settings and the engine renders. It sleeps until the next deadline or until it
is poked, so it costs nothing between switches. Time comes from the injected
clock, so tests drive it deterministically.

Extension point: ``override`` takes a ``reason``; priorities and cooldowns for
event interruptions (Phase 5) belong in ``_choose_override`` once there is more
than one source of overrides.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.clock import Clock

log = logging.getLogger(__name__)

Mode = Literal["manual", "rotation", "override", "idle"]


@dataclass(frozen=True, slots=True)
class Step:
    app: str
    seconds: float


@dataclass(frozen=True, slots=True)
class Plan:
    """The scheduler's inputs, rebuilt by the hub whenever a setting they depend on changes."""

    available: tuple[str, ...]
    """Apps that may be shown (enabled and able to render here), in catalogue order."""
    selected: str
    rotation: bool
    playlist: tuple[Step, ...] = ()


@dataclass(frozen=True, slots=True)
class Override:
    app: str
    until: datetime
    reason: str


@dataclass(frozen=True, slots=True)
class Status:
    active: str
    mode: Mode
    since: datetime
    """When ``active`` last changed."""
    next_change_at: datetime | None
    override: Override | None
    playlist_index: int | None
    """Index into ``Plan.playlist`` of the step on screen while rotating."""


class Scheduler:
    def __init__(
        self,
        plan: Plan,
        *,
        clock: Clock,
        idle_app: str,
        on_switch: Callable[[str, str], None] | None = None,
    ) -> None:
        self._plan = plan
        self._clock = clock
        self._idle_app = idle_app
        self._on_switch = on_switch
        self._override: Override | None = None
        self._step: int | None = None
        self._step_app: str | None = None
        self._step_deadline: datetime | None = None
        self._wake = asyncio.Event()
        now = clock.now()
        self._since = now
        self._active = plan.selected
        self._active, self._mode = self._choose(now)

    @property
    def active(self) -> str:
        return self._active

    @property
    def plan(self) -> Plan:
        return self._plan

    def status(self) -> Status:
        if self._override is not None:
            next_change: datetime | None = self._override.until
        else:
            next_change = self._step_deadline if self._mode == "rotation" else None
        return Status(
            active=self._active,
            mode=self._mode,
            since=self._since,
            next_change_at=next_change,
            override=self._override,
            playlist_index=self._step if self._mode == "rotation" else None,
        )

    def set_plan(self, plan: Plan) -> None:
        self._plan = plan
        self._refresh("settings changed")

    def override(self, app: str, seconds: float, reason: str) -> Override:
        """Show ``app`` for ``seconds``, then return to whatever the plan says."""
        if seconds <= 0:
            raise ValueError("override duration must be positive")
        self._override = Override(app, self._clock.now() + timedelta(seconds=seconds), reason)
        self._refresh(reason)
        return self._override

    def clear_override(self) -> bool:
        if self._override is None:
            return False
        self._override = None
        self._resume_rotation(self._clock.now())
        self._refresh("override cancelled")
        return True

    async def run(self) -> None:
        """Apply timed switches until cancelled."""
        while True:
            self._wake.clear()
            await self._sleep(self.status().next_change_at)
            self._refresh("rotation")

    async def _sleep(self, deadline: datetime | None) -> None:
        woken = asyncio.ensure_future(self._wake.wait())
        waiters: set[asyncio.Future[Any]] = {woken}
        if deadline is not None:
            waiters.add(asyncio.ensure_future(self._clock.sleep_until(deadline)))
        try:
            await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in waiters:
                waiter.cancel()

    def _refresh(self, reason: str) -> None:
        now = self._clock.now()
        if self._override is not None and now >= self._override.until:
            self._override = None
            self._resume_rotation(now)
            reason = "override ended"
        app, mode = self._choose(now)
        self._mode = mode
        if app != self._active:
            self._active = app
            self._since = now
            log.info("display switched to %s (%s)", app, reason)
            if self._on_switch is not None:
                self._on_switch(app, reason)
        self._wake.set()

    def _choose(self, now: datetime) -> tuple[str, Mode]:
        plan = self._plan
        if self._override is not None:
            return self._override.app, "override"
        positions = [i for i, step in enumerate(plan.playlist) if step.app in plan.available]
        if plan.rotation and positions:
            return plan.playlist[self._rotate(now, positions)].app, "rotation"
        self._step = self._step_app = self._step_deadline = None
        if plan.selected in plan.available:
            return plan.selected, "manual"
        if plan.available:
            return plan.available[0], "manual"
        return self._idle_app, "idle"

    def _rotate(self, now: datetime, positions: list[int]) -> int:
        """The playlist index on screen now, advancing (or restarting) the rotation."""
        playlist = self._plan.playlist
        step = self._step
        moved = step is not None and step < len(playlist) and playlist[step].app != self._step_app
        if step is None or step not in positions or moved or self._step_deadline is None:
            # (Re)start, preferably on what is already showing so a playlist edit is seamless.
            current = self._step_app or self._active
            showing = [i for i in positions if playlist[i].app == current]
            step = showing[0] if showing else positions[0]
            self._step_deadline = now + timedelta(seconds=playlist[step].seconds)
        elif now >= self._step_deadline:
            later = [i for i in positions if i > step]
            step = later[0] if later else positions[0]
            self._step_deadline = now + timedelta(seconds=playlist[step].seconds)
        self._step, self._step_app = step, playlist[step].app
        return step

    def _resume_rotation(self, now: datetime) -> None:
        """After an override the interrupted step gets its full time again."""
        if self._step is not None and self._step < len(self._plan.playlist):
            self._step_deadline = now + timedelta(seconds=self._plan.playlist[self._step].seconds)
