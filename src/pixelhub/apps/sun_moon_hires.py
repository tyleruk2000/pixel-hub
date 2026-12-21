"""The sun & moon app's native page for e-paper and colour screens: both on one page.

The sun: today's elevation across the local day as a curve over the horizon, with
twilight shaded below it, the sun where it is now, and sunrise, sunset, civil dawn
and dusk, solar noon and day length. The moon: its disc in the current phase, the
phase name, how much is lit, and the next full and new moons. Paper moves the sun
marker in 10-minute steps, so the page changes six times an hour at most.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pixelhub.apps.astronomy import MoonNow, SunDay, solar_elevation
from pixelhub.render import Align
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_label, draw_text, width_of
from pixelhub.sdk.icons import IconName, draw_icon, moon_outline
from pixelhub.sdk.page import clock_text, section_label
from pixelhub.sdk.panels import grid, panel, stack
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen, mix

if TYPE_CHECKING:
    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.context import Location, RenderContext

SUN: RGB = (255, 196, 40)
DAY_SKY: RGB = (40, 90, 160)
NIGHT_SKY: RGB = (14, 18, 40)
MOON: RGB = (236, 230, 200)
STEP_MINUTES = 10
"""Paper: the sun marker moves in steps of this many minutes."""
SAMPLES = 96


@dataclass(frozen=True, slots=True)
class SkyToday:
    ctx: RenderContext
    location: Location
    day: SunDay
    moon: MoonNow
    at: datetime
    """``ctx.now``, rounded down to the step on paper."""

    def clock(self, at: datetime | None) -> str:
        return clock_text(at, self.ctx) if at is not None else "--"


def paper_time(now: datetime) -> datetime:
    """``now`` rounded down to the paper step."""
    return now.replace(minute=now.minute - now.minute % STEP_MINUTES, second=0, microsecond=0)


def next_step(now: datetime) -> datetime:
    return paper_time(now) + timedelta(minutes=STEP_MINUTES)


def day_length(day: SunDay) -> str:
    minutes = round(day.length.total_seconds() / 60)
    return f"{minutes // 60} h {minutes % 60:02d} min"


def draw(canvas: Canvas, style: Style, body: Rect, sky: SkyToday) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    if m.tall:
        sun, moon = stack(body, [0.62, 0.38], gap=m.gap * 2)
    else:
        sun, moon = stack(body, [0.64, 0.36], gap=m.gap * 2, vertical=False)
    _sun(
        canvas,
        style,
        panel(canvas, style, sun, title="Sun")
        if not style.eink
        else _section(canvas, style, sun, "Sun"),
        sky,
    )
    _moon(
        canvas,
        style,
        panel(canvas, style, moon, title="Moon")
        if not style.eink
        else _section(canvas, style, moon, "Moon"),
        sky,
    )
    if style.eink and not m.tall:
        canvas.vline(moon.x - m.gap, body.y, body.height, style.text)


def _section(canvas: Canvas, style: Style, rect: Rect, title: str) -> Rect:
    y = section_label(canvas, style, rect.x, rect.y, title, width=rect.width)
    return Rect(rect.x, y, rect.width, rect.bottom - y)


def _sun(canvas: Canvas, style: Style, rect: Rect, sky: SkyToday) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    label = m.label_for(style) if style.eink else m.small
    big = round(m.em * 1.3)
    row_h = cap(label) + m.gap // 2 + cap(big) + m.gap
    times = [
        (IconName.SUNRISE, "Sunrise", sky.clock(sky.day.sunrise)),
        (IconName.SUNSET, "Sunset", sky.clock(sky.day.sunset)),
    ]
    facts = [
        ("Dawn", sky.clock(sky.day.dawn)),
        ("Noon", sky.clock(sky.day.noon)),
        ("Dusk", sky.clock(sky.day.dusk)),
        (
            "Daylight" if rect.width > m.em * 24 else "Day",
            day_length(sky.day) if not sky.day.polar else f"Polar {sky.day.polar}",
        ),
    ]
    facts_h = cap(label) + m.gap // 2 + cap(m.em)
    # Two rows on narrow panels leave room for the duration and 12-hour clocks.
    two_rows = m.tall and rect.width < 4 * (width_of("12 h 00 min", m.em) + m.gap)
    columns = 2 if two_rows else 4
    if two_rows:
        facts_h = 2 * facts_h + m.gap
    chart, times_row, facts_row = stack(rect, [1.0, row_h, facts_h], gap=m.gap * 2)
    _curve(canvas, style, chart, sky)
    cells = stack(times_row, [1.0, 1.0], gap=m.gap, vertical=False)
    for (glyph, name, value), cell in zip(times, cells, strict=True):
        icon = min(cell.height, round(m.em * 2))
        draw_icon(canvas, style, glyph, cell.x, cell.y, size=icon)
        x = cell.x + icon + m.gap
        draw_label(canvas, style, x, cell.y + cap(label), name, size=label)
        base = cell.y + cap(label) + m.gap // 2 + cap(big)
        draw_fitted(
            canvas, style, x, base, value, width=cell.right - x, size=big, weight="semibold"
        )
    cells = grid(facts_row, columns, 4 // columns, gap=m.gap)
    for (name, value), cell in zip(facts, cells, strict=True):
        draw_label(canvas, style, cell.x, cell.y + cap(label), name, size=label)
        draw_fitted(canvas, style, cell.x, cell.bottom, value, width=cell.width, size=m.em)


def _curve(canvas: Canvas, style: Style, rect: Rect, sky: SkyToday) -> None:
    """Elevation through the local day: the sky above the horizon, twilight below."""
    m = Metrics.of(canvas.width, canvas.height)
    local = sky.ctx.preferences.localize(sky.at)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    lat, lon = sky.location.latitude, sky.location.longitude
    values = [
        solar_elevation(start + timedelta(days=1) * (i / SAMPLES), lat, lon)
        for i in range(SAMPLES + 1)
    ]
    top = max(10.0, max(values) + 5)
    bottom = -18.0
    label = m.label_for(style) if style.eink else m.small
    plot = Rect(rect.x, rect.y, rect.width, rect.height - cap(label) - m.gap)

    def xy(i: float, elevation: float) -> tuple[float, float]:
        y = plot.y + (top - elevation) / (top - bottom) * (plot.height - 1)
        return plot.x + i / SAMPLES * (plot.width - 1), y

    horizon = xy(0, 0)[1]
    points = [xy(i, max(bottom, v)) for i, v in enumerate(values)]
    with Pen(canvas, style, rect.inset(-3, -3)) as pen:
        below = Rect(plot.x, round(horizon), plot.width, plot.bottom - round(horizon))
        if style.eink:
            pen.rect(below, fill=style.text, pattern=Pattern.DOTS)
        else:
            pen.shaded(
                [
                    (plot.x, horizon),
                    (plot.right, horizon),
                    (plot.right, plot.bottom),
                    (plot.x, plot.bottom),
                ],
                mix(style.panel, NIGHT_SKY, 0.9),
                style.panel,
            )
            day = [
                (points[0][0], horizon),
                *[(x, min(y, horizon)) for x, y in points],
                (points[-1][0], horizon),
            ]
            pen.shaded(day, mix(style.panel, DAY_SKY, 0.55), mix(style.panel, DAY_SKY, 0.12))
        pen.line(
            [(plot.x, horizon), (plot.right, horizon)],
            style.text if style.eink else style.muted,
            1.5,
        )
        for hour in (6, 12, 18):
            x = plot.x + hour / 24 * (plot.width - 1)
            pen.dashed(
                (x, plot.y),
                (x, plot.bottom),
                style.text if style.eink else style.faint,
                width=1,
                dash=2,
                gap=4,
            )
        pen.line(points, style.text if style.eink else SUN, 2.5 if style.eink else 2.0)
        now_i = (local - start).total_seconds() / 86400 * SAMPLES
        sx, sy = xy(now_i, solar_elevation(sky.at, lat, lon))
        r = max(5.0, m.em * 0.45)
        if style.eink:
            pen.circle(sx, sy, r, fill=style.background, outline=style.text, width=2.5)
            pen.circle(sx, sy, r * 0.45, fill=style.text)
        else:
            pen.circle(sx, sy, r * 1.8, fill=mix(style.panel, SUN, 0.25))
            pen.circle(sx, sy, r, fill=SUN)
    for hour in (0, 6, 12, 18, 24):
        x = round(plot.x + hour / 24 * (plot.width - 1))
        align = Align.LEFT if hour == 0 else Align.RIGHT if hour == 24 else Align.CENTER  # noqa: PLR2004
        text = clock_text(start + timedelta(hours=hour), sky.ctx) if hour < 24 else "24:00"  # noqa: PLR2004
        if sky.ctx.preferences.hour_format == 12:  # noqa: PLR2004
            text = {0: "12a", 6: "6a", 12: "12p", 18: "6p", 24: "12a"}[hour]
        draw_text(canvas, style, x, rect.bottom, text, size=label, color=style.muted, align=align)


def _moon(canvas: Canvas, style: Style, rect: Rect, sky: SkyToday) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    moon = sky.moon
    text_h = cap(round(m.em * 1.2)) + 3 * (cap(m.em) + m.gap) + m.gap
    side = rect.width > rect.height * 1.25
    r = (
        min(rect.height, rect.width * 0.45) if side else min(rect.width, rect.height - text_h)
    ) / 2 - 2
    cx = rect.x + r + 1 if side else rect.x + rect.width / 2
    cy = rect.y + rect.height / 2 if side else rect.y + r + 1
    with Pen(
        canvas,
        style,
        Rect(round(cx - r - 2), round(cy - r - 2), round(2 * r + 5), round(2 * r + 5)),
    ) as pen:
        shape = moon_outline((cx, cy), r, moon.illumination, waxing=moon.waxing)
        if style.eink:
            pen.circle(cx, cy, r, fill=style.text, pattern=Pattern.CROSS)
            pen.polygon(shape, fill=style.background)
            pen.circle(cx, cy, r, outline=style.text, width=2)
        else:
            pen.circle(cx, cy, r, fill=mix(style.panel, MOON, 0.1))
            pen.polygon(shape, fill=MOON)
    x = round(cx + r + m.gap * 2) if side else rect.x
    width = rect.right - x
    y = rect.y + (max(0, (rect.height - text_h) // 2) if side else round(2 * r + m.gap * 2))
    big = round(m.em * 1.2)
    y += cap(big)
    align = Align.LEFT if side else Align.CENTER
    tx = x if side else rect.x + rect.width // 2
    draw_fitted(
        canvas,
        style,
        tx,
        y,
        moon.name.capitalize(),
        width=width,
        size=big,
        weight="semibold",
        align=align,
    )
    lines = [
        f"{round(moon.illumination * 100)}% lit · {'waxing' if moon.waxing else 'waning'}",
        f"Full {_date(moon.next_full, sky.ctx)}",
        f"New {_date(moon.next_new, sky.ctx)}",
    ]
    for line in lines:
        y += m.gap + cap(m.em)
        draw_fitted(
            canvas, style, tx, y, line, width=width, size=m.em, color=style.muted, align=align
        )


def _date(at: datetime, ctx: RenderContext) -> str:
    local = ctx.preferences.localize(at)
    return f"{local:%a %d %b}"
