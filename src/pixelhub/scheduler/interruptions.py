"""Event interruptions: which trigger handles an event, and the queue of interruptions.

Policy (also in docs/automation.md):

* Triggers are tried in order; the first enabled one whose source, kind and
  minimum priority match handles the event. No match: the event is only logged.
* An event is relevant for its hold time from when it arrives. Repeats (same
  dedupe key) while it is showing or queued extend it, up to the trigger's
  ``max_hold_s`` after it first arrived, and refresh its title and detail.
* Repeats within ``debounce_s`` after it ended are dropped; so is any new event
  for a trigger within ``cooldown_s`` of its last firing, and any event during
  night mode for a trigger that stays quiet at night. Critical events ignore the
  cooldown and night mode.
* A higher priority interrupts the current interruption, which goes back to the
  queue with whatever relevance it has left. Equal or lower priority waits in
  the queue (highest priority first, then oldest). The queue holds at most
  ``MAX_QUEUE``; beyond that the lowest-priority, newest entry is dropped.
  Entries with less than ``MIN_SHOW_SECONDS`` of relevance left are dropped
  rather than flashed up.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pixelhub.scheduler.model import EventTrigger
    from pixelhub.sdk.events import AppEvent

MAX_QUEUE = 8
MIN_SHOW_SECONDS = 3.0
MAX_REMEMBERED = 128
"""Dedupe keys remembered for debouncing (oldest forgotten first)."""

Outcome = Literal[
    "shown", "queued", "extended", "debounced", "cooldown", "quiet", "unmatched", "dropped"
]


@dataclass(frozen=True, slots=True)
class Interruption:
    event: AppEvent
    trigger: str
    trigger_name: str
    app: str
    """What the display shows: the chosen app or the alert screen."""
    arrived: datetime
    until: datetime
    """When it stops being relevant (extended by repeats, never past ``cap``)."""
    cap: datetime

    @property
    def priority(self) -> int:
        return self.event.priority


@dataclass(frozen=True, slots=True)
class Submission:
    outcome: Outcome
    trigger: str | None = None
    interruption: Interruption | None = None


@dataclass(frozen=True, slots=True)
class Context:
    """What the scheduler tells the router about the moment an event arrives."""

    now: datetime
    night: bool
    """Night mode is on (quiet hours)."""
    held: bool
    """A diagnostic override is showing: non-critical events wait in the queue."""
    target: Callable[[EventTrigger, AppEvent], str]
    """The app to show for an event under a trigger."""


def matches(trigger: EventTrigger, event: AppEvent) -> bool:
    return (
        trigger.enabled
        and trigger.source in (None, event.source)
        and trigger.kind in (None, event.kind)
        and event.priority >= trigger.min_priority
    )


class Interruptions:
    def __init__(self) -> None:
        self.current: Interruption | None = None
        self.queue: list[Interruption] = []
        self._fired: dict[str, datetime] = {}
        self._seen: OrderedDict[str, datetime] = OrderedDict()

    def submit(self, event: AppEvent, triggers: Sequence[EventTrigger], ctx: Context) -> Submission:
        trigger = next((t for t in triggers if matches(t, event)), None)
        if trigger is None:
            return Submission("unmatched")
        now, key = ctx.now, event.key
        hold = timedelta(seconds=min(event.hold_s or trigger.hold_s, trigger.max_hold_s))
        extended = self._extend(key, event, now + hold)
        last_seen = self._remember(key, now)
        if extended is not None:
            return Submission("extended", trigger.id, extended)
        refused = self._refusal(trigger, event, ctx, last_seen)
        if refused is not None:
            return Submission(refused, trigger.id)
        self._fired[trigger.id] = now
        new = Interruption(
            event=event,
            trigger=trigger.id,
            trigger_name=trigger.name,
            app=ctx.target(trigger, event),
            arrived=now,
            until=now + hold,
            cap=now + timedelta(seconds=trigger.max_hold_s),
        )
        current = self.current
        if (not ctx.held or event.critical) and (
            current is None or new.priority > current.priority
        ):
            if current is not None:
                self._enqueue(current, now)
            self.current = new
            return Submission("shown", trigger.id, new)
        if self._enqueue(new, now):
            return Submission("queued", trigger.id, new)
        return Submission("dropped", trigger.id)

    def _refusal(
        self, trigger: EventTrigger, event: AppEvent, ctx: Context, last_seen: datetime | None
    ) -> Outcome | None:
        """Why a new (not repeated) event is dropped, if it is."""
        if event.critical:
            return None
        if ctx.night and trigger.suppress_at_night:
            return "quiet"
        if last_seen is not None and ctx.now - last_seen <= timedelta(seconds=trigger.debounce_s):
            return "debounced"
        fired = self._fired.get(trigger.id)
        if fired is not None and ctx.now - fired < timedelta(seconds=trigger.cooldown_s):
            return "cooldown"
        return None

    def advance(self, now: datetime, *, held: bool) -> bool:
        """End what is no longer relevant and start the next; True if ``current`` changed."""
        before = self.current
        self.queue = [i for i in self.queue if _left(i, now) >= MIN_SHOW_SECONDS]
        if self.current is not None and now >= self.current.until:
            self.current = None
        if self.queue and not held and self.current is None:
            self.current = self.queue.pop(0)
        return self.current is not before

    def dismiss(self) -> Interruption | None:
        """End the current interruption now; the queue carries on."""
        ended, self.current = self.current, None
        return ended

    def clear(self) -> None:
        """Drop every interruption except critical ones (a person chose what to show)."""
        if self.current is not None and not self.current.event.critical:
            self.current = None
        self.queue = [i for i in self.queue if i.event.critical]

    def next_deadline(self) -> datetime | None:
        return self.current.until if self.current is not None else None

    def _extend(self, key: str, event: AppEvent, until: datetime) -> Interruption | None:
        def grow(item: Interruption) -> Interruption:
            return replace(item, event=event, until=min(item.cap, max(item.until, until)))

        if self.current is not None and self.current.event.key == key:
            self.current = grow(self.current)
            return self.current
        for index, item in enumerate(self.queue):
            if item.event.key == key:
                self.queue[index] = grow(item)
                return self.queue[index]
        return None

    def _remember(self, key: str, now: datetime) -> datetime | None:
        """Record ``key`` as seen now; returns when it was seen before (if remembered)."""
        previous = self._seen.pop(key, None)
        self._seen[key] = now
        while len(self._seen) > MAX_REMEMBERED:
            self._seen.popitem(last=False)
        return previous

    def _enqueue(self, item: Interruption, now: datetime) -> bool:
        """Queue ``item`` in priority order; False if it was dropped (stale or queue full)."""
        if _left(item, now) < MIN_SHOW_SECONDS:
            return False
        self.queue.append(item)
        self.queue.sort(key=lambda i: (-i.priority, i.arrived))
        if len(self.queue) > MAX_QUEUE:
            dropped = max(self.queue, key=lambda i: (-i.priority, i.arrived))
            self.queue.remove(dropped)
            return dropped is not item
        return True


def _left(item: Interruption, now: datetime) -> float:
    return (item.until - now).total_seconds()
