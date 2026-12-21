"""Which schedule rule applies at an instant, and when that can next change.

Pure functions of an instant and a time zone, so midnight, weekdays and DST
transitions are tested without a running scheduler.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from functools import lru_cache
from itertools import pairwise
from typing import TYPE_CHECKING

from pixelhub.scheduler.localtime import at_local, local_date
from pixelhub.scheduler.model import WEEKDAYS, minute_of_day
from pixelhub.scheduler.solar import sun_times

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from pixelhub.scheduler.model import NightMode, ScheduleRule, SunCondition, Weekday
    from pixelhub.sdk import Location

LOOKAHEAD_DAYS = 8
"""Far enough to find the next start of a rule that runs once a week."""


@dataclass(frozen=True, slots=True)
class Period:
    start: datetime
    end: datetime

    def contains(self, instant: datetime) -> bool:
        return self.start <= instant < self.end


@lru_cache(maxsize=32)
def _solar_periods(
    today: date, tz: tzinfo, location: Location, condition: SunCondition
) -> tuple[Period, ...]:
    """Daylight or darkness across the week, including the adjacent solar days.

    A sunset may fall after local midnight. Use actual instants rather than
    assuming the sun is down at midnight or splitting overnight windows.
    """
    edges: list[tuple[datetime, SunCondition]] = []
    for offset in range(-3, LOOKAHEAD_DAYS + 4):
        day = today + timedelta(days=offset)
        sun = sun_times(day, location.latitude, location.longitude)
        if sun.sunrise is not None and sun.sunset is not None:
            edges.extend(((sun.sunrise, "day"), (sun.sunset, "night")))
        elif sun.polar:
            edges.append((at_local(day, 0, tz), sun.polar))
    edges.sort()
    out: list[Period] = []
    for (start, phase), (end, _) in pairwise(edges):
        if phase != condition or end <= start:
            continue
        left = out.pop().start if out and out[-1].end == start else start
        out.append(Period(left, end))
    return tuple(out)


def periods(
    days: Iterable[Weekday],
    start: str,
    end: str,
    around: datetime,
    tz: tzinfo,
    *,
    sun: SunCondition | None = None,
    location: Location | None = None,
) -> tuple[Period, ...]:
    """Occurrences starting from yesterday through the next week."""
    return _periods(
        tuple(days),
        start,
        end,
        local_date(around, tz),
        tz,
        sun=sun,
        location=location if sun else None,
    )


@lru_cache(maxsize=256)
def _periods(
    days: tuple[Weekday, ...],
    start: str,
    end: str,
    today: date,
    tz: tzinfo,
    *,
    sun: SunCondition | None,
    location: Location | None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[Period, ...]:
    # The timetable only changes once a day. Share immutable windows across
    # playlist ticks, event announcements and displays using the same plan.
    if sun and not location:
        return ()
    light = _solar_periods(today, tz, location, sun) if sun and location else ()
    first, last = minute_of_day(start), minute_of_day(end)
    out = []
    for offset in range(-1, LOOKAHEAD_DAYS + 1):
        day = today + timedelta(days=offset)
        if (start_date and day < start_date) or (end_date and day > end_date):
            continue
        if WEEKDAYS[day.weekday()] not in days:
            continue
        end_day = day if last > first else day + timedelta(days=1)
        period = Period(at_local(day, first, tz), at_local(end_day, last, tz))
        if period.end <= period.start:  # a DST gap can swallow a very short period
            continue
        if sun is None:
            out.append(period)
        else:
            for window in light:
                left = max(period.start, window.start)
                right = min(period.end, window.end)
                if left < right:
                    out.append(Period(left, right))
    return tuple(out)


def rule_periods(
    rule: ScheduleRule, around: datetime, tz: tzinfo, location: Location | None = None
) -> tuple[Period, ...]:
    today = local_date(around, tz)
    # Start the search at a future first date so a sleeping display can wake for it.
    anchor = max(today, rule.start_date) if rule.start_date else today
    return _periods(
        rule.days,
        rule.start,
        rule.end,
        anchor,
        tz,
        sun=rule.sun,
        location=location if rule.sun else None,
        start_date=rule.start_date,
        end_date=rule.end_date,
    )


def night_periods(night: NightMode, around: datetime, tz: tzinfo) -> tuple[Period, ...]:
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
    location: Location | None = None,
) -> tuple[ScheduleRule, Period] | None:
    """The first enabled, usable rule whose period contains ``now`` (rule order = priority)."""
    for rule in rules:
        if not rule.enabled or not usable(rule):
            continue
        period = current(rule_periods(rule, now, tz, location), now)
        if period is not None:
            return rule, period
    return None


def next_boundary(
    rules: Sequence[ScheduleRule], now: datetime, tz: tzinfo, location: Location | None = None
) -> datetime | None:
    """When the set of active rules can next change (any enabled rule starts or ends)."""
    edges = [next_edge(rule_periods(r, now, tz, location), now) for r in rules if r.enabled]
    # In polar seasons a condition may never match within the lookahead.
    # Re-evaluate tomorrow instead of sleeping until someone changes settings.
    today = local_date(now, tz)
    if (
        location
        and not any(edges)
        and any(r.enabled and r.sun and (r.end_date is None or r.end_date > today) for r in rules)
    ):
        return at_local(today + timedelta(days=1), 0, tz)
    return min((e for e in edges if e is not None), default=None)
