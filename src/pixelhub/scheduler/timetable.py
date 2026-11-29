"""Which schedule rule applies at an instant, and when that can next change.

Pure functions of an instant and a time zone, so midnight, weekdays and DST
transitions are tested without a running scheduler.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING

from pixelhub.scheduler.localtime import at_local, days_around
from pixelhub.scheduler.model import WEEKDAYS, minute_of_day

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from pixelhub.scheduler.model import NightMode, ScheduleRule, Weekday

LOOKAHEAD_DAYS = 8
"""Far enough to find the next start of a rule that runs once a week."""


@dataclass(frozen=True, slots=True)
class Period:
    start: datetime
    end: datetime

    def contains(self, instant: datetime) -> bool:
        return self.start <= instant < self.end


def periods(
    days: Iterable[Weekday], start: str, end: str, around: datetime, tz: tzinfo
) -> list[Period]:
    """Occurrences starting from the day before ``around`` to ``LOOKAHEAD_DAYS`` after it."""
    wanted = set(days)
    first, last = minute_of_day(start), minute_of_day(end)
    out = []
    for day in days_around(around, tz, 1, LOOKAHEAD_DAYS):
        if WEEKDAYS[day.weekday()] not in wanted:
            continue
        end_day = day if last > first else day + timedelta(days=1)
        period = Period(at_local(day, first, tz), at_local(end_day, last, tz))
        if period.end > period.start:  # a DST gap can swallow a very short period
            out.append(period)
    return out


def rule_periods(rule: ScheduleRule, around: datetime, tz: tzinfo) -> list[Period]:
    return periods(rule.days, rule.start, rule.end, around, tz)


def night_periods(night: NightMode, around: datetime, tz: tzinfo) -> list[Period]:
    return periods(WEEKDAYS, night.start, night.end, around, tz)


def current(found: Sequence[Period], now: datetime) -> Period | None:
    return next((p for p in found if p.contains(now)), None)


def next_edge(found: Iterable[Period], now: datetime) -> datetime | None:
    """The first start or end strictly after ``now``."""
    edges = [edge for p in found for edge in (p.start, p.end) if edge > now]
    return min(edges, default=None)


def matching_rule(
    rules: Sequence[ScheduleRule],
    now: datetime,
    tz: tzinfo,
    usable: Callable[[ScheduleRule], bool] = lambda _rule: True,
) -> tuple[ScheduleRule, Period] | None:
    """The first enabled, usable rule whose period contains ``now`` (rule order = priority)."""
    for rule in rules:
        if not rule.enabled or not usable(rule):
            continue
        period = current(rule_periods(rule, now, tz), now)
        if period is not None:
            return rule, period
    return None


def next_boundary(rules: Sequence[ScheduleRule], now: datetime, tz: tzinfo) -> datetime | None:
    """When the set of active rules can next change (any enabled rule starts or ends)."""
    edges = [next_edge(rule_periods(r, now, tz), now) for r in rules if r.enabled]
    return min((e for e in edges if e is not None), default=None)
