"""The scheduler: which app the main display shows, why, and how bright it is.

Layers, highest first (docs/automation.md):

1. a **critical** event interruption;
2. a diagnostic **override** (the test pattern);
3. an event **interruption** (queued and rate-limited by ``Interruptions``);
4. a manual **pin** ("show now"), until the next schedule boundary;
5. **night** mode's quiet app;
6. the first matching **schedule** rule (an app, or a playlist in rotation);
7. the **default** target;
8. **idle**: the first available app, else the idle clock.

Layers 4-8 are the *base*: when an interruption or override ends, the display
returns to whatever the base says at that moment. The scheduler only computes
and announces; the hub persists settings and the engine renders. It sleeps
until the next deadline (rotation step, rule boundary, interruption end,
brightness step) or until poked, using the injected clock.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Any, Literal

from pixelhub.scheduler.brightness import scheduled_brightness
from pixelhub.scheduler.interruptions import Context, Interruption, Interruptions, Submission
from pixelhub.scheduler.model import AppTarget, AutomationSettings, Playlist, ShowAppAction
from pixelhub.scheduler.rotation import Rotation, Step
from pixelhub.scheduler.timetable import (
    current,
    matching_rule,
    next_boundary,
    next_edge,
    periods,
)
from pixelhub.scheduler.timetable import night_periods as _night_periods

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.clock import Clock
    from pixelhub.scheduler.model import EventTrigger, PlaylistTarget, ScheduleRule
    from pixelhub.sdk import Location
    from pixelhub.sdk.events import AppEvent

log = logging.getLogger(__name__)

ALERT_APP = "alert"
"""The built-in takeover screen shown for alert actions (a system app)."""

Mode = Literal["event", "override", "pin", "night", "schedule", "default", "idle"]


@dataclass(frozen=True, slots=True)
class Pin:
    app: str
    until: datetime | None
    """The next schedule boundary when it was set; None: until resumed."""

    def active(self, now: datetime) -> bool:
        return self.until is None or now < self.until


@dataclass(frozen=True, slots=True)
class Plan:
    """The scheduler's inputs, rebuilt by the hub whenever a setting they depend on changes."""

    available: tuple[str, ...]
    """Apps that may be shown (enabled and able to render here), in catalogue order."""
    automation: AutomationSettings = field(default_factory=AutomationSettings)
    timezone: tzinfo | None = None
    """None: the host's local zone."""
    location: Location | None = None
    pin: Pin | None = None
    brightness: int = 100
    """The display's own brightness, used when no schedule sets one."""


@dataclass(frozen=True, slots=True)
class Override:
    app: str
    until: datetime
    reason: str


@dataclass(frozen=True, slots=True)
class Reason:
    """Why the active app is showing, for people: "Schedule: Morning"."""

    label: str
    until: datetime | None = None
    """When this reason ends by itself, if known."""
    returns_to: str | None = None
    """For interruptions and overrides: the app the display goes back to."""


@dataclass(frozen=True, slots=True)
class Status:
    active: str
    mode: Mode
    reason: Reason
    since: datetime
    """When ``active`` last changed."""
    next_change_at: datetime | None
    """When the shown app may next change by itself."""
    next_app: str | None
    """What is expected then, if known."""
    override: Override | None
    interruption: Interruption | None
    queued: tuple[Interruption, ...]
    pending: Interruption | None
    """A takeover being announced on the current screen (``starts_at`` says when)."""
    playlist: str | None
    """The playlist in rotation (shown or underneath an interruption)."""
    playlist_index: int | None
    rule: str | None
    """The schedule rule in effect."""
    pin: Pin | None
    night: bool
    brightness: int


@dataclass(frozen=True, slots=True)
class _View:
    mode: Mode
    app: str
    reason: Reason
    next_change: datetime | None
    next_app: str | None


@dataclass(frozen=True, slots=True)
class _Base:
    mode: Mode
    label: str
    app: str | None = None
    playlist: Playlist | None = None
    rule: ScheduleRule | None = None
    until: datetime | None = None


def _steps(playlist: Playlist) -> list[Step]:
    return [Step(i.app, i.duration_s or playlist.default_dwell_s) for i in playlist.items]


class Scheduler:
    def __init__(
        self,
        plan: Plan,
        *,
        clock: Clock,
        idle_app: str,
        on_switch: Callable[[str, str], None] | None = None,
        on_brightness: Callable[[int], None] | None = None,
        on_announce: Callable[[], None] | None = None,
    ) -> None:
        self._plan = plan
        self._clock = clock
        self._idle_app = idle_app
        self._on_switch = on_switch
        self._on_brightness = on_brightness
        self._on_announce = on_announce
        self._announcing = False
        self._override: Override | None = None
        self._events = Interruptions()
        self._rotation = Rotation()
        self._covered = False
        self._wake = asyncio.Event()
        self._wake_deadline: datetime | None = None
        now = clock.now()
        self._since = now
        self._active = idle_app
        self._status = self._compute(now)
        self._active = self._status.active
        self._brightness = self._status.brightness

    # -- reading -------------------------------------------------------------------------

    @property
    def active(self) -> str:
        return self._active

    @property
    def plan(self) -> Plan:
        return self._plan

    @property
    def brightness(self) -> int:
        return self._brightness

    def status(self) -> Status:
        return self._status

    def pin_boundary(self) -> datetime | None:
        """When a pin made now would end: the next rule or night-mode boundary."""
        return self._schedule_boundary(self._clock.now())

    def _schedule_boundary(self, now: datetime) -> datetime | None:
        automation, tz = self._plan.automation, self._tz
        edges = [next_boundary(automation.rules, now, tz, self._plan.location)]
        if automation.night.enabled:
            edges.append(next_edge(_night_periods(automation.night, now, tz), now))
        return min((e for e in edges if e is not None), default=None)

    # -- changing ------------------------------------------------------------------------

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
        self._refresh("override cancelled")
        return True

    def submit(self, event: AppEvent) -> Submission:
        """An event arrived: interrupt, queue or drop it per the triggers (see interruptions)."""
        automation = self._plan.automation
        now = self._clock.now()
        ctx = Context(
            now=now,
            night=self._night_now(now),
            held=self._override is not None,
            target=self._target,
            in_window=lambda trigger: self._in_window(trigger, now),
            min_gap_s=automation.takeovers.min_gap_s,
        )
        result = self._events.submit(event, automation.triggers, ctx)
        self._refresh(f"event: {event.title}")
        return result

    def stay(self) -> Interruption | None:
        """Cancel the takeover being announced: the current screen stays."""
        cancelled = self._events.stay()
        if cancelled is not None:
            self._refresh("takeover cancelled (stay)")
        return cancelled

    def go_now(self) -> Interruption | None:
        """Show the takeover being announced at once."""
        started = self._events.go()
        if started is not None:
            self._refresh("takeover started (go now)")
        return started

    def dismiss(self) -> bool:
        """End the current interruption early (the next queued one may follow)."""
        if self._events.dismiss() is None:
            return False
        self._refresh("interruption dismissed")
        return True

    def dismiss_all(self) -> None:
        """Drop non-critical interruptions, shown and queued (a person chose what to show).
        Call ``set_plan`` afterwards."""
        self._events.clear()

    async def run(self) -> None:
        """Apply timed switches until cancelled."""
        while True:
            self._wake.clear()
            await self._sleep(self._wake_deadline)
            self._refresh("schedule")

    # -- internals -----------------------------------------------------------------------

    @property
    def _tz(self) -> tzinfo:
        tz = self._plan.timezone
        return tz if tz is not None else self._clock.now().astimezone().tzinfo or UTC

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

    def _refresh(self, why: str) -> None:
        now = self._clock.now()
        previous = self._active
        status = self._compute(now)
        self._status = status
        if status.active != previous:
            self._active, self._since = status.active, now
            self._status = replace(status, since=now)
            log.info("display switched to %s (%s; %s)", status.active, status.reason.label, why)
            if self._on_switch is not None:
                self._on_switch(status.active, status.reason.label)
        announcing = status.pending is not None
        if (announcing or self._announcing) and self._on_announce is not None:
            self._on_announce()
        self._announcing = announcing
        if status.brightness != self._brightness:
            self._brightness = status.brightness
            if self._on_brightness is not None:
                self._on_brightness(status.brightness)
        self._wake.set()

    def _compute(self, now: datetime) -> Status:
        if self._override is not None and now >= self._override.until:
            self._override = None
        override = self._override
        gap = self._plan.automation.takeovers.min_gap_s
        self._events.advance(now, held=override is not None, min_gap_s=gap)
        interruption = self._events.current
        pending = self._events.pending
        base = self._base(now)
        covered = interruption is not None or override is not None
        if self._covered and not covered and base.playlist is not None:
            self._rotation.resume(base.playlist.id, _steps(base.playlist), now)
        self._covered = covered
        base_app = self._base_app(base, now, visible=not covered)
        rotating = (
            base.playlist is not None
            and self._rotation.playlist == base.playlist.id
            and self._rotation.index is not None
        )
        boundaries = [base.until, self._schedule_boundary(now), self._plan_pin_until(now)]
        if rotating and not covered:
            boundaries.append(self._rotation.deadline)

        if interruption is not None and (override is None or interruption.event.critical):
            queued = self._events.queue
            view = _View(
                "event",
                interruption.app,
                Reason(f"Event: {interruption.event.title}", interruption.until, base_app),
                interruption.until,
                queued[0].app if queued else base_app,
            )
        elif override is not None:
            reason = Reason(f"Diagnostics: {override.reason}", override.until, base_app)
            view = _View("override", override.app, reason, override.until, base_app)
        else:
            next_change = min((b for b in boundaries if b is not None), default=None)
            next_app = None
            if rotating and base.playlist is not None and next_change == self._rotation.deadline:
                next_app = self._rotation.following(_steps(base.playlist), self._plan.available)
            if pending is not None and pending.starts_at is not None:
                next_change, next_app = pending.starts_at, pending.app
            view = _View(base.mode, base_app, Reason(base.label, base.until), next_change, next_app)

        night = self._night_now(now)
        brightness, brightness_at = self._brightness_now(now, night=night)
        tick = None
        if pending is not None:  # the announcement counts down on screen once a second
            tick = now.replace(microsecond=0) + timedelta(seconds=1)
        events_at = self._events.next_deadline(gap)
        deadlines = (view.next_change, brightness_at, tick, events_at, *boundaries)
        self._wake_deadline = min((d for d in deadlines if d is not None and d > now), default=None)
        return Status(
            active=view.app,
            mode=view.mode,
            reason=view.reason,
            since=self._since,
            next_change_at=view.next_change,
            next_app=view.next_app,
            override=override,
            interruption=interruption,
            queued=tuple(self._events.queue),
            pending=pending,
            playlist=base.playlist.id if base.playlist is not None else None,
            playlist_index=self._rotation.index if rotating else None,
            rule=base.rule.id if base.rule is not None else None,
            pin=self._plan.pin if base.mode == "pin" else None,
            night=night,
            brightness=brightness,
        )

    def _plan_pin_until(self, now: datetime) -> datetime | None:
        pin = self._plan.pin
        return pin.until if pin is not None and pin.until is not None and pin.until > now else None

    def _usable(self, target: PlaylistTarget | AppTarget) -> Playlist | str | None:
        """The app or playlist a target shows, or None if nothing in it is available."""
        available = self._plan.available
        if isinstance(target, AppTarget):
            return target.app if target.app in available else None
        playlist = self._plan.automation.playlist(target.playlist)
        if playlist is None or not any(i.app in available for i in playlist.items):
            return None
        return playlist

    def _base(self, now: datetime) -> _Base:
        return self._held(now) or self._scheduled(now)

    def _held(self, now: datetime) -> _Base | None:
        """A pin, else night mode's quiet app."""
        plan, night = self._plan, self._plan.automation.night
        if plan.pin is not None and plan.pin.active(now) and plan.pin.app in plan.available:
            return _Base("pin", "Pinned", app=plan.pin.app, until=plan.pin.until)
        if night.enabled and night.app in plan.available:
            period = current(_night_periods(night, now, self._tz), now)
            if period is not None:
                return _Base("night", "Night mode", app=night.app, until=period.end)
        return None

    def _scheduled(self, now: datetime) -> _Base:
        """The first matching rule, else the default, else idle."""
        automation = self._plan.automation
        found = matching_rule(
            automation.rules,
            now,
            self._tz,
            lambda r: self._usable(r.target) is not None,
            self._plan.location,
        )
        if found is not None:
            rule, period = found
            shown = self._usable(rule.target)
            label = f"Schedule: {rule.name}"
        else:
            rule, period, shown = None, None, self._usable(automation.default)
            label = f"Default: {shown.name}" if isinstance(shown, Playlist) else "Default"
        until = period.end if period is not None else None
        if isinstance(shown, Playlist):
            return _Base("schedule" if rule else "default", label, None, shown, rule, until)
        if shown is not None:
            return _Base("schedule" if rule else "default", label, shown, None, rule, until)
        available = self._plan.available
        return _Base("idle", "Nothing scheduled", app=available[0] if available else None)

    def _base_app(self, base: _Base, now: datetime, *, visible: bool) -> str:
        if base.playlist is None:
            self._rotation.reset()
            return base.app or self._idle_app
        steps = _steps(base.playlist)
        available = self._plan.available
        if visible:
            index = self._rotation.step(base.playlist.id, steps, available, now, self._active)
            return steps[index].app if index is not None else self._idle_app
        return self._rotation.peek(base.playlist.id, steps, available)

    def _night_now(self, now: datetime) -> bool:
        night = self._plan.automation.night
        return night.enabled and current(_night_periods(night, now, self._tz), now) is not None

    def _brightness_now(self, now: datetime, *, night: bool) -> tuple[int, datetime | None]:
        plan = self._plan
        schedule = plan.automation.brightness
        level, at = plan.brightness, None
        if schedule.enabled:
            scheduled, at = scheduled_brightness(schedule.points, now, self._tz, plan.location)
            if scheduled is not None:
                level = scheduled
        if night and plan.automation.night.brightness is not None:
            level = plan.automation.night.brightness
        if plan.automation.night.enabled:
            edge = next_edge(_night_periods(plan.automation.night, now, self._tz), now)
            at = min((d for d in (at, edge) if d is not None), default=None)
        return level, at

    def _in_window(self, trigger: EventTrigger, now: datetime) -> bool:
        """The trigger's days and hours (local time) contain ``now``."""
        if not trigger.windowed and trigger.sun is None:
            return True
        start, end = trigger.active_from or "00:00", trigger.active_until or "00:00"
        return (
            current(
                periods(
                    trigger.days,
                    start,
                    end,
                    now,
                    self._tz,
                    sun=trigger.sun,
                    location=self._plan.location,
                ),
                now,
            )
            is not None
        )

    def _target(self, trigger: EventTrigger, event: AppEvent) -> str:
        if isinstance(trigger.action, ShowAppAction):
            app = trigger.action.app or event.source
            if app in self._plan.available:
                return app
        return ALERT_APP
