"""The brightness schedule: a step function over each day.

Each point says "from this moment, run at N %"; the moment is a wall-clock time
or sunrise/sunset plus an offset, worked out per local date. The level at an
instant is set by the latest point at or before it (yesterday's last point
carries over midnight). Under polar day a sunrise point applies from midnight
and sunset points are skipped; under polar night the reverse. Without a
location, sun points are skipped.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING

from pixelhub.scheduler.localtime import at_local, days_around
from pixelhub.scheduler.model import minute_of_day
from pixelhub.scheduler.solar import SunTimes, sun_times

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.scheduler.model import BrightnessPoint
    from pixelhub.sdk import Location


@dataclass(frozen=True, slots=True)
class Step:
    at: datetime
    brightness: int


def _point_time(
    point: BrightnessPoint, day: date, tz: tzinfo, sun: SunTimes | None
) -> datetime | None:
    if point.at == "time":
        return at_local(day, minute_of_day(point.time), tz)
    if sun is None:
        return None
    event = sun.sunrise if point.at == "sunrise" else sun.sunset
    if event is not None:
        return event + timedelta(minutes=point.offset_min)
    if (sun.polar == "day") == (point.at == "sunrise"):
        return at_local(day, 0, tz)  # polar day: "after sunrise" all day (night: "after sunset")
    return None


def steps(
    points: Sequence[BrightnessPoint], around: datetime, tz: tzinfo, location: Location | None
) -> list[Step]:
    """Every point's moment from two days before ``around`` to two days after, in order."""
    out = []
    for day in days_around(around, tz, 2, 2):
        sun = sun_times(day, location.latitude, location.longitude) if location else None
        for point in points:
            at = _point_time(point, day, tz, sun)
            if at is not None:
                out.append(Step(at, point.brightness))
    out.sort(key=lambda s: s.at)
    return out


def scheduled_brightness(
    points: Sequence[BrightnessPoint], now: datetime, tz: tzinfo, location: Location | None
) -> tuple[int | None, datetime | None]:
    """The level now (None if no point can be placed) and when it next changes."""
    found = steps(points, now, tz, location)
    past = [s for s in found if s.at <= now]
    level = past[-1].brightness if past else None
    upcoming = (s.at for s in found if s.at > now and s.brightness != level)
    return level, next(upcoming, None)
