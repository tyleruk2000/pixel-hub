"""The timers' state machine: what is running, across settings saves.

There is no app-actions API yet, so a timer is controlled from its settings form:
the ``command`` field says what the owner wants (``stop``, ``start``, ``pause``,
``restart``). Saving settings replaces the app instance, so, as the F1 replay
transport does, the state lives in a small process-wide table keyed by app id and
``reconcile`` turns the previous state and the new settings into the next state.
A command applies once per saved instance (``token``): the engine restarting the same
instance when it rotates back on screen changes nothing.

* ``stop``: back to the start (the first phase, full time), not running;
* ``start``: running; resumes a paused timer, begins a Pomodoro phase that is
  waiting, restarts a finished kitchen timer; a running one carries on;
* ``pause``: frozen where it is;
* ``restart``: from the start, running, every time the settings are saved.

Time is wall-clock: a running timer is an anchor (when its phase started, shifted by
pauses), so it keeps time while it is not on screen. The table is in memory: a
restart of PixelHub forgets it and applies the saved command afresh.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal

Command = Literal["stop", "start", "pause", "restart"]
Mode = Literal["timer", "pomodoro"]
PhaseKind = Literal["timer", "work", "short", "long"]
Status = Literal["stopped", "running", "paused", "waiting", "finished"]
"""``waiting``: a Pomodoro phase ended without auto-advance; ``finished``: the kitchen
timer reached zero."""


@dataclass(frozen=True, slots=True)
class Plan:
    """Phase lengths in seconds. A kitchen timer is a single ``timer`` phase."""

    mode: Mode
    timer: float
    work: float = 25 * 60
    short: float = 5 * 60
    long: float = 15 * 60
    cycles: int = 4
    """Work phases before a long break."""
    auto_advance: bool = True

    def kind(self, index: int) -> PhaseKind:
        if self.mode == "timer":
            return "timer"
        position = index % (2 * self.cycles)
        if position % 2 == 0:
            return "work"
        return "long" if position == 2 * self.cycles - 1 else "short"

    def length(self, index: int) -> float:
        return {"timer": self.timer, "work": self.work, "short": self.short, "long": self.long}[
            self.kind(index)
        ]

    @property
    def advances(self) -> bool:
        return self.mode == "pomodoro" and self.auto_advance

    @property
    def cycle_length(self) -> float:
        return sum(self.length(i) for i in range(2 * self.cycles))


@dataclass(frozen=True, slots=True)
class TimerState:
    token: int
    """The app instance that last applied its command."""
    mode: Mode
    status: Status
    phase: int
    """Index of the current phase (0 = first work phase, or the kitchen timer)."""
    elapsed: float
    """Seconds into the phase, while not running."""
    anchor: datetime | None = None
    """While running: when phase ``phase`` (virtually) started."""


@dataclass(frozen=True, slots=True)
class View:
    """The state as it is at one instant."""

    status: Status
    phase: int
    kind: PhaseKind
    length: float
    elapsed: float
    ends_at: datetime | None
    """While running: when the current phase ends."""
    over: float = 0.0
    """Seconds since a finished timer or waiting phase ended."""

    @property
    def remaining(self) -> float:
        return max(0.0, self.length - self.elapsed)

    @property
    def fraction(self) -> float:
        return min(1.0, self.elapsed / self.length) if self.length > 0 else 1.0


def initial(plan: Plan, token: int) -> TimerState:
    return TimerState(token, plan.mode, "stopped", 0, 0.0)


def view(state: TimerState, plan: Plan, now: datetime) -> View:
    """Where ``state`` is at ``now`` under ``plan``."""
    if state.status != "running" or state.anchor is None:
        length = plan.length(state.phase)
        elapsed = length if state.status in {"waiting", "finished"} else state.elapsed
        return View(state.status, state.phase, plan.kind(state.phase), length, elapsed, None)
    phase, start = state.phase, state.anchor
    if plan.advances:
        phase, start = _advance(plan, phase, start, now)
    length = plan.length(phase)
    elapsed = max(0.0, (now - start).total_seconds())
    ends_at = start + timedelta(seconds=length)
    if elapsed >= length:
        status: Status = "finished" if plan.mode == "timer" else "waiting"
        return View(status, phase, plan.kind(phase), length, length, ends_at, elapsed - length)
    return View("running", phase, plan.kind(phase), length, elapsed, ends_at)


def reconcile(
    previous: TimerState | None, plan: Plan, command: Command, token: int, now: datetime
) -> TimerState:
    """The state after an instance with ``command`` and ``plan`` takes over at ``now``."""
    if previous is not None and previous.token == token:
        return previous
    fresh = initial(plan, token)
    if command == "stop":
        return fresh
    if command == "restart" or previous is None or previous.mode != plan.mode:
        return replace(fresh, status="paused") if command == "pause" else _start(fresh, now)
    here = view(previous, plan, now)
    if command == "pause":
        keep = here.status in {"waiting", "finished"}
        return replace(
            fresh, phase=here.phase, elapsed=here.elapsed, status=here.status if keep else "paused"
        )
    return _resume(previous, here, fresh, now)


def _resume(previous: TimerState, here: View, fresh: TimerState, now: datetime) -> TimerState:
    """``start`` applied to ``previous`` (which is ``here`` now)."""
    if here.status == "running":
        return replace(previous, token=fresh.token)
    if here.status == "finished":
        return _start(fresh, now)
    if here.status == "waiting":
        return _start(replace(fresh, phase=here.phase + 1), now)
    held = replace(fresh, phase=here.phase, elapsed=here.elapsed)
    return replace(held, status="running", anchor=now - timedelta(seconds=here.elapsed))


def _advance(plan: Plan, phase: int, start: datetime, now: datetime) -> tuple[int, datetime]:
    """Auto-advance: the phase running at ``now`` and when it started."""
    period = 2 * plan.cycles

    def walk(phase: int, start: datetime, *, to_boundary: bool) -> tuple[int, datetime]:
        while (not to_boundary or phase % period) and (now - start).total_seconds() >= (
            plan.length(phase)
        ):
            start += timedelta(seconds=plan.length(phase))
            phase += 1
        return phase, start

    phase, start = walk(phase, start, to_boundary=True)
    if phase % period == 0:  # skip whole cycles at once
        whole = int(max(0.0, (now - start).total_seconds()) // plan.cycle_length)
        start += timedelta(seconds=whole * plan.cycle_length)
        phase += whole * period
    return walk(phase, start, to_boundary=False)


def _start(state: TimerState, now: datetime) -> TimerState:
    return replace(state, status="running", elapsed=0.0, anchor=now)


def phase_ends(
    state: TimerState, plan: Plan, after: datetime, until: datetime
) -> Iterator[tuple[int, datetime]]:
    """Phases of a running ``state`` that end in (``after``, ``until``]: (index, end)."""
    if state.status != "running" or state.anchor is None:
        return
    current = view(state, plan, after)
    if current.status != "running" or current.ends_at is None:
        return
    phase, end = current.phase, current.ends_at
    while end <= until:
        yield phase, end
        if not plan.advances:
            return
        phase += 1
        end += timedelta(seconds=plan.length(phase))


_STATES: dict[str, TimerState] = {}
_CHECKED: dict[str, datetime] = {}
"""Per app: up to when phase ends have been announced."""


def load(app_id: str) -> TimerState | None:
    return _STATES.get(app_id)


def save(app_id: str, state: TimerState) -> None:
    _STATES[app_id] = state


def checked(app_id: str) -> datetime | None:
    return _CHECKED.get(app_id)


def mark_checked(app_id: str, at: datetime) -> None:
    _CHECKED[app_id] = at


def forget(app_id: str) -> None:
    """Drop all state (tests)."""
    _STATES.pop(app_id, None)
    _CHECKED.pop(app_id, None)
