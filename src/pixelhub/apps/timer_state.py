"""The timers' state machine: start, pause, reset and next phase as pure functions.

The app's actions (``AppPlugin.on_action``) apply them and keep the result in the
app's storage, so a timer survives settings saves and restarts of PixelHub.

* ``start``: running; resumes a paused timer, begins a Pomodoro phase that is
  waiting, restarts a finished kitchen timer; a running one carries on;
* ``pause``: frozen where it is;
* ``reset``: back to the start (the first phase, full time), not running;
* ``next_phase`` (Pomodoro): on to the next phase, running if the timer was.

Time is wall-clock: a running timer is an anchor (when its phase started, shifted by
pauses), so it keeps time while it is not on screen and while PixelHub is stopped.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal

from pydantic import JsonValue

Mode = Literal["timer", "pomodoro"]
PhaseKind = Literal["timer", "work", "short", "long"]
Status = Literal["stopped", "running", "paused", "waiting", "finished"]
"""``waiting``: a Pomodoro phase ended without auto-advance; ``finished``: the kitchen
timer reached zero."""
STATUSES: frozenset[str] = frozenset({"stopped", "running", "paused", "waiting", "finished"})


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


def initial(plan: Plan) -> TimerState:
    return TimerState(plan.mode, "stopped", 0, 0.0)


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


def start(state: TimerState, plan: Plan, now: datetime) -> TimerState:
    here = view(state, plan, now)
    if here.status == "running":
        return state
    if here.status in {"stopped", "finished"}:
        return _run(initial(plan), now)
    if here.status == "waiting":
        return _run(replace(initial(plan), phase=here.phase + 1), now)
    held = replace(initial(plan), phase=here.phase, elapsed=here.elapsed)
    return replace(held, status="running", anchor=now - timedelta(seconds=here.elapsed))


def pause(state: TimerState, plan: Plan, now: datetime) -> TimerState:
    here = view(state, plan, now)
    if here.status != "running":
        return state
    return replace(initial(plan), status="paused", phase=here.phase, elapsed=here.elapsed)


def next_phase(state: TimerState, plan: Plan, now: datetime) -> TimerState:
    """Skip to the next Pomodoro phase: running if the timer was, else paused at its start."""
    here = view(state, plan, now)
    following = replace(initial(plan), phase=here.phase + 1)
    if here.status in {"running", "waiting"}:
        return _run(following, now)
    return replace(following, status="paused")


def adopt(state: TimerState | None, plan: Plan) -> TimerState:
    """The stored state under (possibly changed) settings: another mode starts afresh."""
    return state if state is not None and state.mode == plan.mode else initial(plan)


def to_json(state: TimerState) -> JsonValue:
    return {
        "mode": state.mode,
        "status": state.status,
        "phase": state.phase,
        "elapsed": state.elapsed,
        "anchor": state.anchor.isoformat() if state.anchor else None,
    }


def from_json(raw: object) -> TimerState | None:
    """A stored state, or None if it is missing or from an incompatible version."""
    if not isinstance(raw, dict):
        return None
    try:
        anchor = raw.get("anchor")
        state = TimerState(
            raw["mode"],
            raw["status"],
            int(raw["phase"]),
            float(raw["elapsed"]),
            datetime.fromisoformat(anchor) if isinstance(anchor, str) else None,
        )
    except (KeyError, TypeError, ValueError):
        return None
    valid = state.mode in {"timer", "pomodoro"} and state.status in STATUSES
    if not valid or (state.status == "running") != (state.anchor is not None):
        return None
    return state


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


def _run(state: TimerState, now: datetime) -> TimerState:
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
