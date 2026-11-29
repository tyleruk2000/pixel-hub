"""What the aircraft app shows when the sky is clear: never an empty screen.

* ``summary``: a small radar with aircraft farther out, and when one was last seen.
* ``clock``: the time, large, with the same summary in one line.
* ``nearest_airport_metar``: the latest METAR of the nearest airport that reports one
  (the airport weather app's provider; one shared request every 5 minutes).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_sky import Sky
from pixelhub.apps.metar import (
    category_color,
    clouds_text,
    qnh_text,
    temps_text,
    visibility_text,
    wind_text,
)
from pixelhub.sdk import Align, Rect, Row, draw_notice, format_age, load_font
from pixelhub.sdk.screen import CAUTION, FAINT, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import draw_rows

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.apps.aircraft_sky import Units
    from pixelhub.providers.aviationweather import Metar
    from pixelhub.render import RGB, Canvas

SCOPE: RGB = (110, 185, 255)


@dataclass(frozen=True, slots=True)
class Clear:
    """What the idle screens say about the empty sky."""

    radius: str
    radius_km: float
    last_seen: tuple[str, datetime] | None
    now: datetime

    @property
    def last(self) -> str:
        if self.last_seen is None:
            return "NONE SEEN YET"
        label, at = self.last_seen
        return f"LAST {label} {format_age(self.now - at)} AGO"


def _polar(cx: int, cy: int, r: float, bearing: float) -> tuple[int, int]:
    rad = math.radians(bearing)
    return cx + round(r * math.sin(rad)), cy - round(r * math.cos(rad))


def _ring(canvas: Canvas, centre: tuple[int, int], r: int, color: RGB, step: int) -> None:
    for degrees in range(0, 360, step):
        canvas.pixel(*_polar(*centre, r, degrees), color)


def draw_scope(canvas: Canvas, body: Rect, view: Sky, clear: Clear) -> None:
    """A small radar: the watched radius ring, and dots for aircraft farther out."""
    cx, cy, outer = body.x + 22, body.y + body.height // 2, 21
    reach_km = max([clear.radius_km * 3, *(s.distance_km for s in view.beyond)])
    inner = max(3, round(outer * clear.radius_km / reach_km))
    _ring(canvas, (cx, cy), outer, FAINT, 10)
    _ring(canvas, (cx, cy), inner, SCOPE, 30 if inner < 8 else 15)  # noqa: PLR2004
    canvas.pixel(cx, cy, TEXT)
    for s in view.beyond:
        x, y = _polar(cx, cy, outer * min(1.0, s.distance_km / reach_km), s.bearing)
        canvas.pixel(x, y, CAUTION if s.aircraft.military else LABEL)


def summary(canvas: Canvas, body: Rect, view: Sky, clear: Clear, *, compact: bool) -> None:
    if compact:
        draw_notice(canvas, body, "SKY IS CLEAR", [f"NONE IN {clear.radius}", clear.last])
        return
    draw_scope(canvas, body, view, clear)
    beyond = f"{len(view.beyond)} FARTHER OUT" if view.beyond else "NONE FARTHER OUT"
    text = Rect(body.x + 48, body.y, body.width - 48, body.height)
    draw_notice(canvas, text, "SKY IS CLEAR", [f"NONE IN {clear.radius}", beyond, clear.last])


def clock(
    canvas: Canvas, body: Rect, clear: Clear, local: datetime, hour_format: int, *, compact: bool
) -> None:
    hour = local.hour % 12 or 12 if hour_format == 12 else local.hour  # noqa: PLR2004
    time = f"{hour}:{local.minute:02d}" if hour_format == 12 else f"{hour:02d}:{local.minute:02d}"  # noqa: PLR2004
    big = load_font("7x13B" if compact else "10x20")
    tiny = load_font("4x6")
    cx = body.x + body.width // 2
    y = body.y + (0 if compact else 3)
    canvas.text(cx, y, time, big, TEXT, align=Align.CENTER)
    lines = [f"SKY IS CLEAR · {clear.radius}"] + ([] if compact else [clear.last])
    y = body.bottom - len(lines) * 7 + 1
    for line in lines:
        canvas.text(cx, y, fit_text(line, tiny, body.width), tiny, LABEL, align=Align.CENTER)
        y += 7


def metar(canvas: Canvas, body: Rect, report: Metar, units: Units, *, compact: bool) -> None:
    tiny, small = load_font("4x6"), load_font("5x8")
    wind = wind_text(report.wind_direction, report.wind_variable, report.wind_kt, report.gust_kt)
    cat = report.category
    if compact:
        rows = [
            Row("W", wind),
            Row("V", f"{visibility_text(report.visibility, units)} {clouds_text(report, 1)}"),
        ]
        draw_rows(canvas, body, rows, label_font=tiny, value_font=tiny, row_height=7, gap=2)
        canvas.text(body.x, body.bottom - 6, "SKY IS CLEAR", tiny, LABEL)
        return
    badge: RGB = category_color(cat)
    canvas.rect(body.x, body.y + 1, 26, 9, badge, filled=True)
    canvas.text(
        body.x + 13, body.y + 1, cat.value if cat else "--", small, (0, 0, 0), align=Align.CENTER
    )
    rows = [
        Row("WIND", wind),
        Row("VIS", visibility_text(report.visibility, units)),
        Row("SKY", clouds_text(report)),
        Row("T/DP", f"{temps_text(report)} {qnh_text(report, units).split()[0]}"),
    ]
    area = Rect(body.x + 31, body.y + 1, body.width - 31, body.height - 1)
    draw_rows(
        canvas,
        area,
        rows,
        label_font=tiny,
        value_font=small,
        row_height=9,
        label_width=tiny.text_width("T/DP"),
        gap=4,
    )
    canvas.text(body.x, body.y + 14, "SKY", tiny, LABEL)
    canvas.text(body.x, body.y + 21, "CLEAR", tiny, LABEL)
