"""Read-only weekly projection, using the live scheduler's periods and playable targets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from itertools import pairwise
from math import ceil
from typing import TYPE_CHECKING, Literal

from pixelhub.scheduler.localtime import at_local, local_date
from pixelhub.scheduler.model import AppTarget, AutomationSettings, PlaylistTarget, Target
from pixelhub.scheduler.rotation import Step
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


@dataclass(frozen=True)
class Slot:
    start_s: int
    reason: str
    target: Target
    anchor_s: int
    """Keep one rotation across adjacent blocks pointing to the same playlist."""


@dataclass(frozen=True)
class Track:
    id: str
    name: str
    slots: list[Slot]
    playlists: dict[str, list[Step]]


def playback(
    screen: str,
    name: str,
    settings: AutomationSettings,
    day: date,
    tz: tzinfo,
    *,
    location: Location | None,
    available: tuple[str, ...],
    idle_app: str,
    fixed: bool = False,
) -> Track:
    """A day of saved playback, compact enough to scrub locally without per-second requests."""
    projection = preview(
        settings,
        at_local(day, 0, tz),
        tz,
        location,
        available,
        idle_app=idle_app,
        week=0,
    )
    slots: list[Slot] = []
    playlists: dict[str, list[Step]] = {}
    labels = {
        "default": "Fixed assignment" if fixed else "Default",
        "idle": "Fallback",
        "night": "Night mode",
    }
    for block in projection.days[day.weekday()].blocks:
        target = AppTarget(app=idle_app) if fixed and block.source == "idle" else block.target
        if isinstance(target, PlaylistTarget) and target.playlist not in playlists:
            playlist = settings.playlist(target.playlist)
            if playlist is not None:
                playlists[playlist.id] = [
                    Step(i.app, i.duration_s or playlist.default_dwell_s)
                    for i in playlist.items
                    if i.app in available
                ]
        reason = settings.rules[block.rule].name if block.rule is not None else labels[block.source]
        start_s = ceil(block.offset * 60)
        previous = slots[-1] if slots else None
        anchor = previous.anchor_s if previous and previous.target == target else start_s
        slots.append(Slot(start_s, reason, target, anchor))
    return Track(screen, name, slots, playlists)
