"""Read-only weekly projection, using the live scheduler's periods and playable targets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from itertools import pairwise
from typing import TYPE_CHECKING, Literal

from pixelhub.scheduler.localtime import at_local, local_date
from pixelhub.scheduler.model import AppTarget, AutomationSettings, Target
from pixelhub.scheduler.timetable import Period, current, night_periods, rule_periods

if TYPE_CHECKING:
    from pixelhub.sdk import Location

Source = Literal["night", "rule", "default", "idle"]


@dataclass(frozen=True)
class Block:
    start: str
    end: str
    offset: float
    duration: float
    source: Source
    target: Target
    rule: int | None
    overrides: list[int]


@dataclass(frozen=True)
class Day:
    date: date
    minutes: float
    now: float | None
    blocks: list[Block]


@dataclass(frozen=True)
class Preview:
    today: date
    days: list[Day]
    unavailable: list[int]
    fallback: Target
    idle: bool


def preview(
    settings: AutomationSettings,
    now: datetime,
    tz: tzinfo,
    location: Location | None,
    available: tuple[str, ...],
    *,
    idle_app: str,
    week: int,
) -> Preview:
    today = local_date(now, tz)
    monday = today + timedelta(weeks=week, days=-today.weekday())
    start = at_local(monday, 0, tz)
    idle = settings.usable(settings.default, available) is None
    fallback = AppTarget(app=available[0] if available else idle_app) if idle else settings.default
    unavailable = []
    windows: dict[int, tuple[Period, ...]] = {}
    for i, rule in enumerate(settings.rules):
        if settings.usable(rule.target, available) is None:
            unavailable.append(i)
        elif rule.enabled:
            windows[i] = rule_periods(rule, start, tz, location)
    night = settings.night
    quiet = night_periods(night, start, tz) if night.enabled and night.app in available else ()
    edges = {
        edge for periods in [quiet, *windows.values()] for p in periods for edge in (p.start, p.end)
    }

    def block(left: datetime, right: datetime, first: datetime, last: datetime) -> Block:
        # Keep losing rules so both the agenda and the editor can explain overlaps.
        matches = [i for i, periods in windows.items() if current(periods, left)]
        winner = None
        source: Source
        target: Target
        if night.app and current(quiet, left):
            source, target = "night", AppTarget(app=night.app)
        elif matches:
            winner = matches.pop(0)
            source, target = "rule", settings.rules[winner].target
        else:
            source, target = "idle" if idle else "default", fallback
        return Block(
            left.astimezone(tz).strftime("%H:%M"),
            "24:00" if right == last else right.astimezone(tz).strftime("%H:%M"),
            (left - first).total_seconds() / 60,
            (right - left).total_seconds() / 60,
            source,
            target,
            winner,
            matches,
        )

    days = []
    for index in range(7):
        day = monday + timedelta(days=index)
        first, last = at_local(day, 0, tz), at_local(day + timedelta(days=1), 0, tz)
        boundaries = [first, *sorted(edge for edge in edges if first < edge < last), last]
        blocks = [block(a, b, first, last) for a, b in pairwise(boundaries)]
        marker = (now - first).total_seconds() / 60 if day == today else None
        days.append(Day(day, (last - first).total_seconds() / 60, marker, blocks))
    return Preview(today, days, unavailable, fallback, idle)
