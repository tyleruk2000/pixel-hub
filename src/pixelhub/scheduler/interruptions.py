"""Event interruptions: which trigger handles an event, and the queue of interruptions.

Policy (also in docs/automation.md):

* Triggers are tried in order; the first enabled one whose source, kind, minimum
  priority and days/hours match handles the event. No match: the event is only
  logged.
* An event is relevant for its hold time from when it arrives. Repeats (same
  dedupe key) while it is showing, announced or queued extend it, up to the
  trigger's ``max_hold_s`` after it first arrived, and refresh its title and detail.
  A trigger with ``until_clear`` holds for ``max_hold_s`` unless the source ends it.
* An event with ``clear`` ends whatever has its dedupe key (shown, announced or
  queued) and never starts anything; so does an event whose kind is the
  ``ends_kind`` of the trigger that started an interruption from the same source.
* Repeats within ``debounce_s`` after it ended are dropped; so is any new event
  for a trigger within ``cooldown_s`` of its last firing, and any event during
  night mode for a trigger that stays quiet at night. Critical events ignore the
  cooldown and night mode.
* **Announce.** A takeover from the normal display whose trigger has
  ``announce_s`` is first *pending* for that long (the current screen shows a
  countdown), then shown. *Stay* cancels it (repeats are then ignored until it
  would have ended); *Go now* shows it at once. Critical events never wait.
* **Minimum gap.** After a takeover ends, the next waits until ``min_gap_s`` has
  passed (critical ones do not).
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
    "shown",
    "announced",
    "queued",
    "extended",
    "cleared",
    "stayed",
    "debounced",
    "cooldown",
    "quiet",
    "unmatched",
    "dropped",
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
    announce_s: int = 0
    """Seconds it is announced on the current screen before it is shown."""
    ends_kind: str | None = None
    """An event of this kind from the same source ends it."""
    starts_at: datetime | None = None
    """While announced (pending): when it will be shown."""

    @property
    def priority(self) -> int:
        return self.event.priority


@dataclass(frozen=True, slots=True)
class Submission:
    outcome: Outcome
    trigger: str | None = None
    interruption: Interruption | None = None


def _always(_trigger: EventTrigger) -> bool:
    return True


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
    in_window: Callable[[EventTrigger], bool] = _always
    """Whether a trigger's days and hours contain now."""
    min_gap_s: float = 0.0
    """Minimum time between the end of one takeover and the start of the next."""


def matches(trigger: EventTrigger, event: AppEvent) -> bool:
    return (
        trigger.enabled
        and trigger.source in (None, event.source)
        and trigger.kind in (None, event.kind)
        and event.priority >= trigger.min_priority
    )


def _key(event: AppEvent) -> tuple[str, str]:
    """Custom keys are chosen independently by each source."""
    return event.source, event.key


class Interruptions:
    def __init__(self) -> None:
        self.current: Interruption | None = None
        self.pending: Interruption | None = None
        """Announced on the current screen; shown at ``starts_at``."""
        self.queue: list[Interruption] = []
        self._fired: dict[str, datetime] = {}
        self._seen: OrderedDict[tuple[str, str], datetime] = OrderedDict()
        self._stayed: dict[tuple[str, str], datetime] = {}
        """Keys a person chose to stay on, until they would have ended."""
        self.last_end: datetime | None = None
        """When the last takeover ended by itself (the minimum gap counts from here)."""

    # -- arriving ------------------------------------------------------------------------

    def submit(  # noqa: PLR0911 - one return per outcome
        self, event: AppEvent, triggers: Sequence[EventTrigger], ctx: Context
    ) -> Submission:
        now = ctx.now
        ended = self._end_by(event, now)
        if ended is not None:
            return Submission("cleared", ended.trigger, ended)
        if event.clear:
            return Submission("unmatched")
        trigger = next((t for t in triggers if matches(t, event) and ctx.in_window(t)), None)
        if trigger is None:
            return Submission("unmatched")
        key = _key(event)
        seconds = (
            trigger.max_hold_s
            if trigger.until_clear
            else min(event.hold_s or trigger.hold_s, trigger.max_hold_s)
        )
        hold = timedelta(seconds=seconds)
        extended = self._extend(event, now + hold, ctx)
        last_seen = self._remember(key, now)
        if extended is not None:
            return Submission("extended", trigger.id, extended)
        stayed = self._stayed.get(key)
        if stayed is not None and now < stayed and not event.critical:
            return Submission("stayed", trigger.id)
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
            announce_s=trigger.announce_s,
            ends_kind=trigger.ends_kind,
        )
        return self._place(new, ctx)

    def _place(self, new: Interruption, ctx: Context) -> Submission:
        now, current, pending = ctx.now, self.current, self.pending
        blocked = ctx.held and not new.event.critical
        if not blocked and current is None:
            if pending is not None and new.priority <= pending.priority:
                return self._queued(new, now)
            if self._in_gap(now, ctx.min_gap_s) and not new.event.critical:
                return self._queued(new, now)
            if pending is not None:
                self.pending = None
                self._enqueue(_unannounced(pending), now)
            outcome = self._begin(new, now)
            return Submission(outcome, new.trigger, self.pending or self.current)
        if not blocked and current is not None and new.priority > current.priority:
            self._enqueue(current, now)
            self.current = new
            return Submission("shown", new.trigger, new)
        return self._queued(new, now)

    def _queued(self, item: Interruption, now: datetime) -> Submission:
        if self._enqueue(item, now):
            return Submission("queued", item.trigger, item)
        return Submission("dropped", item.trigger)

    def _begin(self, item: Interruption, now: datetime) -> Outcome:
        """Show ``item`` now, or announce it first (never a critical one)."""
        if item.announce_s > 0 and not item.event.critical:
            wait = timedelta(seconds=item.announce_s)
            self.pending = replace(
                item, starts_at=now + wait, until=item.until + wait, cap=item.cap + wait
            )
            return "announced"
        self.current = item
        return "shown"

    def _in_gap(self, now: datetime, gap_s: float) -> bool:
        return (
            gap_s > 0
            and self.last_end is not None
            and now < self.last_end + timedelta(seconds=gap_s)
        )

    def _end_by(self, event: AppEvent, now: datetime) -> Interruption | None:
        """End what ``event`` says is over: same key with ``clear``, or an ``ends_kind``."""

        def over(item: Interruption) -> bool:
            if event.clear and _key(item.event) == _key(event):
                return True
            return (
                item.ends_kind == event.kind
                and item.event.source == event.source
                and (event.dedupe_key is None or event.dedupe_key == item.event.dedupe_key)
            )

        ended: Interruption | None = None
        if self.current is not None and over(self.current):
            ended, self.current = self.current, None
            self.last_end = now
        if self.pending is not None and over(self.pending):
            ended, self.pending = ended or self.pending, None
        kept = [i for i in self.queue if not over(i)]
        if len(kept) != len(self.queue):
            ended = ended or next(i for i in self.queue if over(i))
            self.queue = kept
        return ended

    def _refusal(
        self, trigger: EventTrigger, event: AppEvent, ctx: Context, last_seen: datetime | None
    ) -> Outcome | None:
        """Why a new (not repeated) event is dropped, if it is."""
        if event.critical:
            return None
        if ctx.night and trigger.suppress_at_night:
            return "quiet"
        if (
            trigger.debounce_s
            and last_seen is not None
            and ctx.now - last_seen <= timedelta(seconds=trigger.debounce_s)
        ):
            return "debounced"
        fired = self._fired.get(trigger.id)
        if fired is not None and ctx.now - fired < timedelta(seconds=trigger.cooldown_s):
            return "cooldown"
        return None

    # -- time passing --------------------------------------------------------------------

    def advance(self, now: datetime, *, held: bool, min_gap_s: float = 0.0) -> bool:
        """End what is no longer relevant and start the next; True if ``current`` changed."""
        before = self.current
        self.queue = [i for i in self.queue if _left(i, now) >= MIN_SHOW_SECONDS]
        self._stayed = {k: v for k, v in self._stayed.items() if v > now}
        if self.current is not None and now >= self.current.until:
            self.current = None
            self.last_end = now
        pending = self.pending
        if pending is not None:
            if held:
                self.pending = None
                self._enqueue(_unannounced(pending), now)
            elif pending.starts_at is not None and now >= pending.starts_at:
                self.pending = None
                self.current = replace(pending, starts_at=None)
        if self.queue and not held and self.current is None and self.pending is None:
            head = self.queue[0]
            if head.event.critical or not self._in_gap(now, min_gap_s):
                self.queue.pop(0)
                self._begin(head, now)
        return self.current is not before

    def next_deadline(self, min_gap_s: float = 0.0) -> datetime | None:
        """The next time ``advance`` has something to do by itself."""
        found: list[datetime] = []
        if self.current is not None:
            found.append(self.current.until)
        if self.pending is not None and self.pending.starts_at is not None:
            found.append(self.pending.starts_at)
        if (
            self.queue
            and self.current is None
            and self.pending is None
            and self.last_end is not None
            and min_gap_s > 0
        ):
            found.append(self.last_end + timedelta(seconds=min_gap_s))
        return min(found, default=None)

    # -- people --------------------------------------------------------------------------

    def stay(self) -> Interruption | None:
        """Cancel the announced takeover; its repeats are ignored until it would have ended."""
        pending, self.pending = self.pending, None
        if pending is not None:
            self._stayed[_key(pending.event)] = pending.cap
        return pending

    def go(self) -> Interruption | None:
        """Show the announced takeover now."""
        pending, self.pending = self.pending, None
        if pending is not None:
            self.current = replace(pending, starts_at=None)
        return pending

    def dismiss(self) -> Interruption | None:
        """End the current interruption now; the queue carries on."""
        ended, self.current = self.current, None
        return ended

    def clear(self) -> None:
        """Drop every interruption except critical ones (a person chose what to show)."""
        if self.current is not None and not self.current.event.critical:
            self.current = None
        self.pending = None
        self.queue = [i for i in self.queue if i.event.critical]

    # -- bookkeeping ---------------------------------------------------------------------

    def _extend(self, event: AppEvent, until: datetime, ctx: Context) -> Interruption | None:
        key = _key(event)

        def grow(item: Interruption) -> Interruption:
            later = until
            if item.starts_at is not None:  # announced: relevance counts from the switch
                later = until + timedelta(seconds=item.announce_s)
            return replace(item, event=event, until=min(item.cap, max(item.until, later)))

        if self.current is not None and _key(self.current.event) == key:
            self.current = grow(self.current)
            return self.current
        if self.pending is not None and _key(self.pending.event) == key:
            if event.critical:
                self.current = grow(_unannounced(self.pending))
                self.pending = None
                return self.current
            self.pending = grow(self.pending)
            return self.pending
        for index, item in enumerate(self.queue):
            if _key(item.event) == key:
                updated = grow(item)
                if updated.priority > item.priority:
                    # Compare the escalation against what is showing or pending,
                    # without resetting its original arrival or relevance cap.
                    self.queue.pop(index)
                    self._place(updated, ctx)
                else:
                    self.queue[index] = updated
                    self.queue.sort(key=lambda i: (-i.priority, i.arrived))
                return updated
        return None

    def _remember(self, key: tuple[str, str], now: datetime) -> datetime | None:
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


def _unannounced(item: Interruption) -> Interruption:
    """A pending item going back to the queue: its announcement starts again later."""
    if item.starts_at is None:
        return item
    wait = timedelta(seconds=item.announce_s)
    return replace(item, starts_at=None, until=item.until - wait, cap=item.cap - wait)


def _left(item: Interruption, now: datetime) -> float:
    return (item.until - now).total_seconds()
