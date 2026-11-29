"""Drawing helpers for the satellite app: the world map, the sky dome, text formats."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import Image

from pixelhub.apps.orbit import CIVIL_TWILIGHT, julian_date, solar_elevation_at, subsolar_point
from pixelhub.apps.passes import Pass, TrackPoint, position_at
from pixelhub.apps.world_map import WorldMap, world_map
from pixelhub.render import Bitmap
from pixelhub.sdk.screen import FAINT, LABEL, TEXT

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.sdk import RGB, Canvas, Rect

LAND_DAY: RGB = (34, 96, 58)
LAND_NIGHT: RGB = (14, 34, 46)
TRACK: RGB = (255, 190, 60)
TRACK_PAST: RGB = (110, 80, 30)
SATELLITE: RGB = (255, 255, 255)
HOME: RGB = (110, 185, 255)
VISIBLE: RGB = (255, 190, 60)
"""Sunlit (could be seen): the same warm colour as the track."""
SHADING_MINUTES = 5
"""The day/night shading moves this often (the terminator moves 1.25 degrees)."""


@lru_cache(maxsize=4)
def _night(width: int, height: int, slot: int) -> Bitmap:
    """Pixels of the map where the Sun is below civil twilight at time slot ``slot``."""
    chart = world_map(width, height)
    subsolar = subsolar_point(julian_date_of_slot(slot))
    mask = Image.new("1", (chart.width, chart.height), 0)
    mask.putdata(
        [
            1 if solar_elevation_at(*chart.latlon(x, y), subsolar) < CIVIL_TWILIGHT else 0
            for y in range(chart.height)
            for x in range(chart.width)
        ]
    )
    return Bitmap(mask)


def julian_date_of_slot(slot: int) -> float:
    return slot * SHADING_MINUTES * 60 / 86400.0 + 2440587.5


def draw_map(
    canvas: Canvas,
    area: Rect,
    track: tuple[TrackPoint, ...],
    now: datetime,
    home: tuple[float, float] | None,
) -> TrackPoint | None:
    """The world map with day/night land, the ground track and the satellite; returns
    the satellite's interpolated position."""
    chart = world_map(area.width, area.height)
    x0 = area.x + (area.width - chart.width) // 2
    y0 = area.y + (area.height - chart.height) // 2
    canvas.blit(chart.land, x0, y0, LAND_DAY)
    slot = int(julian_to_slot(now))
    land_night = _intersect(chart, _night(chart.width, chart.height, slot))
    canvas.blit(land_night, x0, y0, LAND_NIGHT)
    for point in track:
        xy = chart.xy(point.latitude, point.longitude)
        if xy is not None:
            canvas.pixel(x0 + xy[0], y0 + xy[1], TRACK if point.at >= now else TRACK_PAST)
    if home is not None and (xy := chart.xy(*home)) is not None:
        _plus(canvas, x0 + xy[0], y0 + xy[1], HOME, arm=1)
    here = position_at(track, now)
    if here is not None and (xy := chart.xy(here.latitude, here.longitude)) is not None:
        _plus(canvas, x0 + xy[0], y0 + xy[1], SATELLITE, arm=1 if chart.width < 100 else 2)  # noqa: PLR2004
    return here


def julian_to_slot(now: datetime) -> float:
    return (julian_date(now) - 2440587.5) * 86400.0 / (SHADING_MINUTES * 60)


@lru_cache(maxsize=4)
def _intersect_cached(rows: tuple[str, ...], night: Bitmap) -> Bitmap:
    land = Image.new("1", (len(rows[0]), len(rows)), 0)
    land.putdata([1 if c == "#" else 0 for row in rows for c in row])
    from PIL import ImageChops  # noqa: PLC0415

    return Bitmap(ImageChops.logical_and(land, night.image))


def _intersect(chart: WorldMap, night: Bitmap) -> Bitmap:
    return _intersect_cached(chart.rows, night)


def _plus(canvas: Canvas, x: int, y: int, color: RGB, *, arm: int) -> None:
    canvas.hline(x - arm, y, 2 * arm + 1, color)
    canvas.vline(x, y - arm, 2 * arm + 1, color)


# -- the sky dome --------------------------------------------------------------------------


def dome_xy(cx: int, cy: int, radius: int, azimuth: float, elevation: float) -> tuple[int, int]:
    r = radius * (90.0 - max(0.0, elevation)) / 90.0
    a = math.radians(azimuth)
    return cx + round(r * math.sin(a)), cy - round(r * math.cos(a))


def draw_dome(
    canvas: Canvas, cx: int, cy: int, radius: int, sky_pass: Pass, now: datetime
) -> None:
    """A polar plot of the sky (zenith in the centre, north up) with the pass track."""
    for ring, step in ((radius, 8), (radius * 2 // 3, 15), (radius // 3, 30)):
        for degrees in range(0, 360, step):
            x, y = dome_xy(cx, cy, ring, degrees, 0.0)
            canvas.pixel(x, y, FAINT)
    canvas.pixel(cx, cy - radius - 1, LABEL)  # north
    canvas.pixel(cx, cy, FAINT)
    previous: tuple[int, int] | None = None
    for point in sky_pass.track:
        xy = dome_xy(cx, cy, radius, point.azimuth, point.elevation)
        color = VISIBLE if point.sunlit and sky_pass.visible else LABEL
        if previous is not None:
            _line(canvas, previous, xy, color)
        previous = xy
    rise = sky_pass.track[0] if sky_pass.track else None
    if rise is not None:
        x, y = dome_xy(cx, cy, radius, rise.azimuth, 0.0)
        canvas.rect(x - 1, y - 1, 3, 3, TEXT if sky_pass.rise > now else LABEL)
    here = sky_pass.where(now)
    if here is not None:
        _plus(canvas, *dome_xy(cx, cy, radius, here.azimuth, here.elevation), SATELLITE, arm=1)


def _line(canvas: Canvas, a: tuple[int, int], b: tuple[int, int], color: RGB) -> None:
    steps = max(abs(b[0] - a[0]), abs(b[1] - a[1]), 1)
    for i in range(steps + 1):
        canvas.pixel(
            a[0] + round((b[0] - a[0]) * i / steps), a[1] + round((b[1] - a[1]) * i / steps), color
        )


# -- text ----------------------------------------------------------------------------------


def countdown(seconds: float) -> str:
    """``4:07``, ``1:23:45``, ``1D 02H``."""
    s = max(0, int(seconds))
    if s >= 86400:  # noqa: PLR2004
        return f"{s // 86400}D {s % 86400 // 3600:02d}H"
    if s >= 3600:  # noqa: PLR2004
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def clock(at: datetime, hour_format: int) -> str:
    if hour_format == 12:  # noqa: PLR2004
        return f"{at.hour % 12 or 12}:{at.minute:02d}{'A' if at.hour < 12 else 'P'}"  # noqa: PLR2004
    return f"{at:%H:%M}"


def tle_age(hours: float) -> str:
    return f"{round(hours)}H" if hours < 48 else f"{round(hours / 24)}D"  # noqa: PLR2004
