"""The weather app's native layouts for e-paper and colour screens.

One page, built from blocks that each adapt to the rectangle they get:

* **now**: icon, temperature (as large as fits), condition, feels-like, high/low;
* **hours**: the next 24 hours as a temperature curve over precipitation bars;
* **days**: five days as rows (low, a range bar, high) or as columns;
* **wind**: a compass with the wind arrow, speed and gusts;
* **sun**: sunrise and sunset.

Colour screens get all of it as panels; paper gets a calm typographic page (now,
hours, days; wind and sun as a line of text) that changes only when the data does
or the hour turns.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pixelhub.apps.weather_icons import Icon, condition_text, icon_for
from pixelhub.providers.openmeteo import DailyPoint, Forecast, upcoming
from pixelhub.render import Align
from pixelhub.sdk.charts import bar_chart, compass_rose, line_chart
from pixelhub.sdk.hires import (
    Metrics,
    Style,
    cap,
    draw_fitted,
    draw_label,
    draw_text,
    fit_size,
    weight_for,
    width_of,
    wrap,
)
from pixelhub.sdk.icons import IconName, draw_icon
from pixelhub.sdk.page import clock_text, section_label
from pixelhub.sdk.panels import panel, stack
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.context import RenderContext

    Block = Callable[[Canvas, Style, Rect, "Wx"], None]

HOURS = 24
DAYS = 5
WARM: RGB = (255, 150, 60)
COOL: RGB = (110, 180, 255)
RAIN: RGB = (96, 160, 255)
COMPASS16 = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSW",
    "SW",
    "WSW",
    "W",
    "WNW",
    "NW",
    "NNW",
)

ICONS: dict[Icon, IconName] = {
    Icon.CLEAR_DAY: IconName.SUN,
    Icon.CLEAR_NIGHT: IconName.MOON,
    Icon.PARTLY_DAY: IconName.PARTLY_DAY,
    Icon.PARTLY_NIGHT: IconName.PARTLY_NIGHT,
    Icon.CLOUD: IconName.CLOUD,
    Icon.FOG: IconName.FOG,
    Icon.DRIZZLE: IconName.DRIZZLE,
    Icon.RAIN: IconName.RAIN,
    Icon.SNOW: IconName.SNOW,
    Icon.THUNDER: IconName.THUNDER,
}


@dataclass(frozen=True, slots=True)
class Wx:
    """What the blocks need: the forecast and how to show it."""

    forecast: Forecast
    imperial: bool
    ctx: RenderContext

    def temp(self, celsius: float | None, *, degree: bool = True) -> str:
        if celsius is None:
            return "--"
        value = round(celsius * 9 / 5 + 32) if self.imperial else round(celsius)
        return f"{value}°" if degree else str(value)

    def wind(self, kmh: float | None) -> str:
        if kmh is None:
            return "--"
        return f"{round(kmh / 1.609344)}" if self.imperial else f"{round(kmh)}"

    @property
    def wind_unit(self) -> str:
        return "mph" if self.imperial else "km/h"

    def clock(self, at: datetime) -> str:
        return clock_text(at, self.ctx)

    def hour(self, at: datetime) -> str:
        local = self.ctx.preferences.localize(at)
        if self.ctx.preferences.hour_format == 12:  # noqa: PLR2004
            return f"{local.hour % 12 or 12}{'a' if local.hour < 12 else 'p'}"  # noqa: PLR2004
        return f"{local:%H}"

    def today(self) -> DailyPoint | None:
        day = self.ctx.preferences.localize(self.ctx.now).date()
        return next((d for d in self.forecast.daily if d.day >= day), None)

    def days(self) -> list[DailyPoint]:
        day = self.ctx.preferences.localize(self.ctx.now).date()
        return [d for d in self.forecast.daily if d.day >= day][:DAYS]


def icon_name(code: int | None, *, is_day: bool = True) -> IconName | None:
    icon = icon_for(code, is_day=is_day)
    return ICONS[icon] if icon is not None else None


def sentence(text: str | None) -> str:
    return text.capitalize() if text else "--"


def compass16(degrees: float | None) -> str:
    return "" if degrees is None else COMPASS16[round(degrees / 22.5) % 16]


# -- blocks ----------------------------------------------------------------------------------


def draw_now(canvas: Canvas, style: Style, rect: Rect, wx: Wx) -> None:
    """Icon and temperature side by side, then the condition and feels-like / high-low."""
    m = Metrics.of(canvas.width, canvas.height)
    c = wx.forecast.current
    today = wx.today()
    line = m.em if not style.eink else max(m.label_for(style), m.em)
    lines_h = 2 * (cap(line) + m.gap) + m.gap // 2
    top_h = max(cap(m.em) * 2, rect.height - lines_h)
    icon = min(top_h, rect.width // 3)
    name = icon_name(c.code, is_day=c.is_day)
    if name is not None:
        draw_icon(canvas, style, name, rect.x, rect.y + (top_h - icon) // 2, size=icon)
    temp = wx.temp(c.temperature_c)
    tx = rect.x + icon + m.gap
    size = fit_size(temp, rect.right - tx, max_size=400, max_cap=top_h, weight="semibold")
    base = rect.y + (top_h + cap(size)) // 2
    ink = style.text
    if not style.eink and c.temperature_c is not None:
        ink = WARM if c.temperature_c >= 25 else COOL if c.temperature_c <= 0 else style.text  # noqa: PLR2004
    draw_text(canvas, style, tx, base, temp, size=size, color=ink, weight="semibold")
    y = rect.y + top_h + m.gap + cap(line)
    draw_fitted(
        canvas,
        style,
        rect.x,
        y,
        sentence(condition_text(c.code)),
        width=rect.width,
        size=round(line * 1.15),
        weight="semibold",
    )
    y += cap(line) + m.gap + m.gap // 2
    parts = [f"Feels {wx.temp(c.apparent_c)}"]
    if today is not None:
        parts.append(f"H {wx.temp(today.max_c)}  L {wx.temp(today.min_c)}")
    draw_fitted(
        canvas, style, rect.x, y, "   ".join(parts), width=rect.width, size=line, color=style.muted
    )


def draw_hours(canvas: Canvas, style: Style, rect: Rect, wx: Wx) -> None:
    """Temperature curve with values every few hours, rain chance as bars, hour labels."""
    m = Metrics.of(canvas.width, canvas.height)
    points = upcoming(wx.forecast.hourly, wx.ctx.now)[:HOURS]
    if len(points) < 2:  # noqa: PLR2004
        draw_text(
            canvas,
            style,
            rect.x,
            rect.y + cap(m.em),
            "No hourly forecast",
            size=m.em,
            color=style.muted,
        )
        return
    label = m.label_for(style) if style.eink else m.small
    every = label_step(
        rect.width / len(points),
        max(width_of("Now", label), width_of("-10°", label, "semibold")) + m.gap,
    )
    hours_h = cap(label) + m.gap
    plot = Rect(
        rect.x, rect.y + cap(label) + m.gap, rect.width, rect.height - hours_h - cap(label) - m.gap
    )
    rain_h = max(6, plot.height // 4)
    rain = Rect(plot.x, plot.bottom - rain_h, plot.width, rain_h)
    if not style.eink:
        canvas.hline(plot.x, plot.bottom, plot.width, style.border)
    rain_values = [p.precipitation_pct for p in points]
    bar_chart(canvas, style, rain, rain_values, hi=100, color=RAIN, gap=0.5, pattern=Pattern.SOLID)
    temps = [p.temperature_c for p in points]
    known = [t for t in temps if t is not None]
    lo, hi = (min(known), max(known)) if known else (0.0, 1.0)
    span = max(hi - lo, 4.0)
    curve = Rect(plot.x, plot.y, plot.width, plot.height - rain_h - m.gap // 2)
    scale = line_chart(
        canvas,
        style,
        curve,
        temps,
        lo=lo - span * 0.15,
        hi=hi + span * 0.1,
        color=style.accent if not style.eink else style.text,
        area=not style.eink,
        width=3.0 if style.eink else 2.0,
    )
    for i, p in enumerate(points):
        if i % every:
            continue
        x = round(scale.x(i))
        align = Align.LEFT if i == 0 else Align.CENTER
        if p.temperature_c is not None:
            # A fixed row above the plot stays clear of steep climbs and falls.
            y = rect.y + cap(label)
            draw_text(
                canvas,
                style,
                x,
                y,
                wx.temp(p.temperature_c),
                size=label,
                align=align,
                weight="semibold",
            )
        text = "Now" if i == 0 else wx.hour(p.time)
        draw_text(canvas, style, x, rect.bottom, text, size=label, color=style.muted, align=align)


def label_step(pitch: float, needed: float) -> int:
    """Label every n-th hour so labels ``needed`` pixels wide never touch."""
    return next((n for n in (1, 2, 3, 4, 6, 8, 12) if n * pitch >= needed), 24)


def draw_days(canvas: Canvas, style: Style, rect: Rect, wx: Wx) -> None:
    """Rows (day, icon, low, range bar, high) when there is height; columns otherwise."""
    m = Metrics.of(canvas.width, canvas.height)
    days = wx.days()
    if not days:
        return
    lows = [d.min_c for d in days if d.min_c is not None]
    highs = [d.max_c for d in days if d.max_c is not None]
    lo, hi = (min(lows), max(highs)) if lows and highs else (0.0, 1.0)
    row_h = rect.height // len(days)
    if row_h < m.em * 1.5 and rect.width > rect.height:
        _day_columns(canvas, style, rect, wx, days)
        return
    size = min(m.em, max(m.label_for(style), round(row_h * 0.5)))
    today = wx.ctx.preferences.localize(wx.ctx.now).date()
    name_w = width_of("Today", size, "semibold") + m.gap
    temp_w = width_of("-00°", size, "semibold")
    icon = min(row_h - 4, round(size * 1.6))
    bar_x0 = rect.x + name_w + icon + m.gap * 2 + temp_w
    bar_x1 = rect.right - temp_w - m.gap
    for i, d in enumerate(days):
        top = rect.y + i * row_h
        base = top + (row_h + cap(size)) // 2
        name = "Today" if d.day == today else d.day.strftime("%a")
        draw_text(
            canvas,
            style,
            rect.x,
            base,
            name,
            size=size,
            weight="semibold" if d.day == today else "regular",
        )
        glyph = icon_name(d.code)
        if glyph is not None:
            draw_icon(canvas, style, glyph, rect.x + name_w, top + (row_h - icon) // 2, size=icon)
        draw_text(
            canvas,
            style,
            bar_x0 - m.gap // 2,
            base,
            wx.temp(d.min_c),
            size=size,
            color=style.muted,
            align=Align.RIGHT,
        )
        draw_text(
            canvas,
            style,
            rect.right,
            base,
            wx.temp(d.max_c),
            size=size,
            weight="semibold",
            align=Align.RIGHT,
        )
        if bar_x1 - bar_x0 > m.em and d.min_c is not None and d.max_c is not None:
            _range_bar(
                canvas,
                style,
                ((bar_x0 + m.gap // 2, bar_x1), base - cap(size) // 2),
                (lo, hi),
                (d.min_c, d.max_c),
            )
        if style.eink and i < len(days) - 1:
            canvas.hline(rect.x, top + row_h - 1, rect.width, style.text)


def _range_bar(
    canvas: Canvas,
    style: Style,
    at: tuple[tuple[int, int], int],
    span: tuple[float, float],
    value: tuple[float, float],
) -> None:
    span_x, y = at
    x0, x1 = span_x
    lo, hi = span
    width = x1 - x0
    k = width / max(0.1, hi - lo)
    a = x0 + (value[0] - lo) * k
    b = x0 + (value[1] - lo) * k
    thick = 4 if style.eink else 6
    with Pen(canvas, style, Rect(x0 - 4, y - 6, width + 8, 13)) as pen:
        if not style.eink:
            pen.line([(x0, y), (x1, y)], style.faint, thick)
            pen.line([(a, y), (max(a + 1, b), y)], COOL if value[1] < 8 else WARM, thick)  # noqa: PLR2004
        else:
            pen.line([(x0, y), (x1, y)], style.text, 1)
            pen.line([(a, y), (max(a + 1, b), y)], style.text, thick)


def _day_columns(canvas: Canvas, style: Style, rect: Rect, wx: Wx, days: list[DailyPoint]) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    today = wx.ctx.preferences.localize(wx.ctx.now).date()
    cols = stack(rect, [1.0] * len(days), gap=m.gap // 2, vertical=False)
    size = m.label_for(style) if style.eink else m.small
    big = min(m.em, max(size, rect.height // 6))
    icon = max(12, min(cols[0].width - 8, rect.height - cap(size) - 2 * cap(big) - 4 * m.gap // 2))
    for d, col in zip(days, cols, strict=False):
        cx = col.x + col.width // 2
        y = col.y + cap(size)
        name = "Today" if d.day == today else d.day.strftime("%a")
        draw_text(
            canvas,
            style,
            cx,
            y,
            name,
            size=size,
            color=style.muted,
            align=Align.CENTER,
            weight="semibold",
        )
        glyph = icon_name(d.code)
        if glyph is not None:
            draw_icon(canvas, style, glyph, cx - icon // 2, y + m.gap // 2, size=icon)
        y += m.gap + icon + cap(big)
        draw_text(
            canvas, style, cx, y, wx.temp(d.max_c), size=big, align=Align.CENTER, weight="semibold"
        )
        y += m.gap // 2 + cap(big)
        draw_text(
            canvas, style, cx, y, wx.temp(d.min_c), size=big, color=style.muted, align=Align.CENTER
        )


def draw_wind(canvas: Canvas, style: Style, rect: Rect, wx: Wx) -> None:
    """Compass with the arrow (where the wind blows to), speed and gusts beside or below."""
    m = Metrics.of(canvas.width, canvas.height)
    c = wx.forecast.current
    side = rect.width > rect.height * 1.6
    text_h = round(m.em * 1.4 * 0.7) + 2 * m.gap + cap(m.label_for(style))
    r = (
        min(rect.height, rect.width // 2) if side else min(rect.width, rect.height - text_h)
    ) / 2 - 2
    cx = rect.x + r + 1 if side else rect.x + rect.width / 2
    cy = rect.y + rect.height / 2 if side else rect.y + r + 1
    calm = c.wind_kmh is not None and c.wind_kmh < 1
    compass_rose(canvas, style, cx, cy, r, direction_from=None if calm else c.wind_direction)
    tx = round(cx + r + m.gap) if side else rect.x
    width = rect.right - tx
    size = round(m.em * 1.4)
    y = round(cy - m.gap // 2) if side else round(cy + r + m.gap + cap(size))
    speed = "Calm" if calm else wx.wind(c.wind_kmh)
    used = draw_text(canvas, style, tx, y, speed, size=size, weight="semibold") if side else 0
    if not side:
        line = speed if calm else f"{speed} {wx.wind_unit} {compass16(c.wind_direction)}"
        draw_fitted(
            canvas,
            style,
            rect.x + rect.width // 2,
            y,
            line,
            width=rect.width,
            size=size,
            weight="semibold",
            align=Align.CENTER,
        )
    elif not calm:
        draw_text(
            canvas,
            style,
            tx + used + m.gap // 3,
            y,
            wx.wind_unit,
            size=m.label_for(style),
            color=style.muted,
        )
    gust = f"Gusts {wx.wind(c.gust_kmh)}" if c.gust_kmh is not None else ""
    direction = (
        f"from {compass16(c.wind_direction)}"
        if side and not calm and c.wind_direction is not None
        else ""
    )
    detail = "  ".join(t for t in (direction, gust) if t)
    if detail:
        y2 = y + m.gap + cap(m.label_for(style)) + (0 if side else m.gap // 2)
        align = Align.LEFT if side else Align.CENTER
        x = tx if side else rect.x + rect.width // 2
        draw_fitted(
            canvas,
            style,
            x,
            y2,
            detail,
            width=width,
            size=m.label_for(style),
            color=style.muted,
            align=align,
        )


def draw_sun(canvas: Canvas, style: Style, rect: Rect, wx: Wx) -> None:
    """Sunrise and sunset, each with its icon, side by side or stacked."""
    m = Metrics.of(canvas.width, canvas.height)
    today = wx.today()
    items = (
        (IconName.SUNRISE, "Sunrise", today.sunrise if today else None),
        (IconName.SUNSET, "Sunset", today.sunset if today else None),
    )
    label = m.label_for(style) if style.eink else m.small
    need = round(m.em * 1.6) + m.gap + width_of("Sunrise", label, "semibold") * 1.2
    across = rect.width >= 2 * need + m.gap and rect.width > rect.height
    cells = stack(rect, [1.0, 1.0], gap=m.gap, vertical=not across)
    label = m.label_for(style) if style.eink else m.small
    for (glyph, name, at), cell in zip(items, cells, strict=True):
        icon = min(cell.height, cell.width // 3, round(m.em * 2.2))
        draw_icon(canvas, style, glyph, cell.x, cell.y + (cell.height - icon) // 2, size=icon)
        x = cell.x + icon + m.gap
        size = fit_size(
            "00:00 pm",
            cell.right - x,
            max_size=round(m.em * 1.3),
            max_cap=cell.height - cap(label) - m.gap // 2,
            weight="semibold",
        )
        block = cap(label) + m.gap // 2 + cap(size)
        y = cell.y + (cell.height - block) // 2 + cap(label)
        draw_label(canvas, style, x, y, name, size=label)
        draw_text(
            canvas,
            style,
            x,
            y + m.gap // 2 + cap(size),
            wx.clock(at) if at else "--",
            size=size,
            weight="semibold",
        )


def sun_line(wx: Wx) -> str:
    today = wx.today()
    if today is None or today.sunrise is None or today.sunset is None:
        return ""
    return f"Sunrise {wx.clock(today.sunrise)}  ·  Sunset {wx.clock(today.sunset)}"


def wind_line(wx: Wx) -> str:
    c = wx.forecast.current
    if c.wind_kmh is None:
        return ""
    if c.wind_kmh < 1:
        return "Wind calm"
    gust = f", gusts {wx.wind(c.gust_kmh)}" if c.gust_kmh is not None else ""
    return f"Wind {wx.wind(c.wind_kmh)} {wx.wind_unit} {compass16(c.wind_direction)}{gust}"


# -- pages -----------------------------------------------------------------------------------


def draw_colour(canvas: Canvas, style: Style, body: Rect, wx: Wx) -> None:
    """Everything, as panels: landscape in two rows, portrait as a column."""
    m = Metrics.of(canvas.width, canvas.height)
    g = m.gap
    if m.tall:
        now, hours, days, extra = stack(body, [0.27, 0.25, 0.3, 0.18], gap=g)
        _panel(canvas, style, now, None, block=draw_now, wx=wx)
        _panel(canvas, style, hours, "Next 24 hours", block=draw_hours, wx=wx)
        _panel(canvas, style, days, "5 days", block=draw_days, wx=wx)
        if extra.width < m.em * 18:  # too narrow for two instruments: say it in words
            _panel(canvas, style, extra, "Wind and sun", block=_words, wx=wx)
            return
        wind, sun = stack(extra, [0.5, 0.5], gap=g, vertical=False)
        _panel(canvas, style, wind, "Wind", block=draw_wind, wx=wx)
        _panel(canvas, style, sun, "Sun", block=draw_sun, wx=wx)
        return
    top, bottom = stack(body, [0.5, 0.5], gap=g)
    now, wind, sun = stack(top, [0.48, 0.28, 0.24], gap=g, vertical=False)
    hours, days = stack(bottom, [0.55, 0.45], gap=g, vertical=False)
    _panel(canvas, style, now, None, block=draw_now, wx=wx)
    _panel(canvas, style, wind, "Wind", block=draw_wind, wx=wx)
    _panel(canvas, style, sun, "Sun", block=draw_sun, wx=wx)
    _panel(canvas, style, hours, "Next 24 hours", block=draw_hours, wx=wx)
    _panel(canvas, style, days, "5 days", block=draw_days, wx=wx)


def _panel(
    canvas: Canvas, style: Style, rect: Rect, title: str | None, *, block: Block, wx: Wx
) -> None:
    inner = panel(canvas, style, rect, title=title)
    block(canvas, style, inner, wx)


def draw_paper(canvas: Canvas, style: Style, body: Rect, wx: Wx) -> None:
    """A calm typographic page: now, the next hours, the days; wind and sun in words."""
    m = Metrics.of(canvas.width, canvas.height)
    g = m.gap * 2
    if m.tall:
        now, words, hours, days = stack(
            body, [0.27, int(cap(m.label_for(style)) * 2 + m.gap * 3), 0.3, 0.43], gap=g
        )
        draw_now(canvas, style, now, wx)
        _words(canvas, style, words, wx)
        _section(canvas, style, hours, "Next 24 hours", block=draw_hours, wx=wx)
        _section(canvas, style, days, "Next days", block=draw_days, wx=wx)
        return
    now, hours, days = stack(body, [0.34, 0.33, 0.33], gap=g, vertical=False)
    upper, words = stack(now, [1.0, int(cap(m.label_for(style)) * 2 + m.gap * 2)], gap=m.gap)
    draw_now(canvas, style, upper, wx)
    _words(canvas, style, words, wx)
    _section(canvas, style, hours, "Next 24 hours", block=draw_hours, wx=wx)
    _section(canvas, style, days, "Next days", block=draw_days, wx=wx)
    for x in (hours.x - g // 2, days.x - g // 2):
        canvas.vline(x, body.y, body.height, style.text)


def _words(canvas: Canvas, style: Style, rect: Rect, wx: Wx) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.em
    y = rect.y + cap(size)
    for text in (wind_line(wx), sun_line(wx)):
        for line in wrap(text, size, rect.width, weight_for(style, size, "regular")):
            if y > rect.bottom:
                return
            draw_text(canvas, style, rect.x, y, line, size=size)
            y += cap(size) + m.gap


def _section(canvas: Canvas, style: Style, rect: Rect, title: str, *, block: Block, wx: Wx) -> None:
    y = section_label(canvas, style, rect.x, rect.y, title, width=rect.width)
    block(canvas, style, Rect(rect.x, y, rect.width, rect.bottom - y), wx)


def paper_next_change(fetched_at: datetime | None, now: datetime, refresh: timedelta) -> datetime:
    """Paper changes when new data is due or the hour turns (the hourly strip moves on)."""
    hour = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    if fetched_at is None:
        return min(hour, now.replace(second=0, microsecond=0) + timedelta(minutes=1))
    due = fetched_at + refresh
    floor = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return max(floor, min(hour, due))
