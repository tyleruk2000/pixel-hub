"""Native mission board and space weather instruments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from pixelhub.apps.astronomy import solar_elevation
from pixelhub.providers.space import AuroraGrid, Launch, Schedule
from pixelhub.providers.swpc import SpaceWeather, geomagnetic_state
from pixelhub.sdk import (
    Align,
    Canvas,
    DataState,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.charts import bar_chart
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    clock_text,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.screen import CAUTION, LABEL, TEXT, fit_text, largest_font
from pixelhub.sdk.vector import Pen


@dataclass(frozen=True, slots=True)
class Instrument:
    label: str
    value: str
    detail: str
    rows: tuple[tuple[str, str], ...]
    chart: tuple[float | None, ...] = ()
    axis: str = ""
    maximum: float = 100
    matrix_detail: str = ""


TITLES = {
    "launches": ("LAUNCH EST", "Launch schedule · EST"),
    "solar": ("SOLAR", "Solar activity"),
    "aurora": ("AURORA EST", "Aurora · EST"),
}


def _when(event: Launch, ctx: RenderContext) -> str:
    if event.timed and event.net:
        local = ctx.preferences.localize(event.net)
        return f"{local:%d %b}  {clock_text(event.net, ctx)}"
    return event.status or "--"


def _lead(minutes: int | None) -> str:
    if minutes is None:
        return "--"
    hours, mins = divmod(minutes, 60)
    if hours >= 24:  # noqa: PLR2004
        return f"T-{hours // 24}d {hours % 24:02}h"
    return f"T-{hours}h {mins:02}m"


def _schedule(events: Schedule, ctx: RenderContext) -> Instrument | None:
    upcoming = [r for r in events if r.net is None or r.net > ctx.now]
    if not upcoming:
        return None
    first = upcoming[0]
    vehicle, _, payload = first.name.partition(" | ")
    rows = [("Status", first.status or "--"), ("Target", _when(first, ctx))]
    rows.extend((r.name.split(" | ")[0], _when(r, ctx)) for r in upcoming[1:3])
    return Instrument(
        vehicle or "--", _lead(first.remaining(ctx.now)), payload or _when(first, ctx), tuple(rows)
    )


def _solar(data: SpaceWeather) -> Instrument:
    kp = f"{data.kp:.1f}" if data.kp is not None else "--"
    flux = f"{data.sfi:g} sfu" if data.sfi is not None else "--"
    levels = "  ".join(
        f"{k}{v if v is not None else '--'}"
        for k, v in (("R", data.r_scale), ("S", data.s_scale), ("G", data.g_scale))
    )
    return Instrument(
        "Planetary Kp",
        kp,
        geomagnetic_state(data.kp) or "--",
        (
            ("Solar flux", flux),
            ("X-ray", data.xray_class or "--"),
            ("Last flare", data.flare_class or "--"),
            ("NOAA scales", levels),
        ),
        tuple(p.kp for p in data.kp_history),
        "Kp · 3-hour intervals",
        9,
        f"SFI {data.sfi:g}" if data.sfi is not None else "SFI --",
    )


def _aurora(grid: AuroraGrid, ctx: RenderContext) -> Instrument | None:
    home = ctx.preferences.location
    if not home:
        return None
    lat, lon = home.latitude, home.longitude

    def score(delta: int) -> str:
        n = grid.at(lat + delta, lon)
        return str(n) if n is not None else "--"

    at = clock_text(grid.forecast, ctx)
    return Instrument(
        home.name or "Home",
        f"{score(0)} / 100",
        f"OVATION · {at}",
        (
            ("Sun elevation", f"{solar_elevation(grid.forecast, lat, lon):+.0f}°"),
            ("5° north", score(5)),
            ("5° south", score(-5)),
            ("Observed", clock_text(grid.observation, ctx)),
        ),
        tuple(grid.at(lat + i, lon) for i in range(-10, 11)),
        "Intensity · south to north",
    )


def _matrix(canvas: Canvas, body: Rect, d: Instrument) -> None:
    tiny = load_font("4x6")
    cx = canvas.width // 2
    compact = body.height < 36  # noqa: PLR2004
    font = largest_font(
        d.value, body.width, ("6x10", "5x8", "4x6") if compact else ("10x20", "7x13B", "6x10")
    )
    y = body.y + (body.height - font.line_height) // 2
    canvas.text(
        cx, body.y, fit_text(d.label.upper(), tiny, body.width), tiny, TEXT, align=Align.CENTER
    )
    canvas.text(cx, y, fit_text(d.value, font, body.width), font, CAUTION, align=Align.CENTER)
    canvas.text(
        cx,
        body.bottom - 6,
        fit_text((d.matrix_detail or d.detail).upper(), tiny, body.width),
        tiny,
        LABEL,
        align=Align.CENTER,
    )


def _rocket(canvas: Canvas, style: Style, area: Rect) -> None:
    """A neutral launch vehicle, twin fins and a small exhaust plume."""
    x = area.x + area.width / 2
    scale = min(area.height / 64, area.width / 43)
    y = area.y + (area.height - scale * 64) / 2
    with Pen(canvas, style, area) as pen:

        def shape(pts: list[tuple[int, int]], *, accent: bool = False) -> None:
            pen.polygon(
                [(x + dx * scale, y + dy * scale) for dx, dy in pts],
                fill=style.accent if accent else style.panel,
                outline=style.text,
                width=1.4,
            )

        shape([(-4, 38), (-12, 50), (-11, 54), (0, 47), (11, 54), (12, 50), (4, 38)], accent=True)
        shape([(-6, 46), (-6, 15), (-4, 8), (0, 1), (4, 8), (6, 15), (6, 46)])
        shape([(-6, 31), (6, 31), (6, 35), (-6, 35)], accent=True)
        pen.circle(x, y + 19 * scale, 3 * scale, outline=style.text, width=1.5)
        pen.line(
            [(x - 3 * scale, y + 51 * scale), (x, y + 62 * scale), (x + 3 * scale, y + 51 * scale)],
            style.accent,
            2,
        )
        for side in (-1, 1):
            for i in range(5):
                y0 = y + (11 + 7 * i) * scale
                pen.line(
                    [
                        (x + side * 13 * scale, y0),
                        (x + side * (18 if i % 2 == 0 else 16) * scale, y0),
                    ],
                    style.muted,
                )


def _hero(canvas: Canvas, style: Style, box: Rect, d: Instrument) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    area = box.inset(m.gap, m.gap)
    label = m.label_for(style)
    canvas.rect(box.x, box.y, box.width, box.height, style.panel, filled=True)
    canvas.rect(box.x, box.y, box.width, box.height, style.border)
    if d.chart:
        chart = Rect(
            area.x,
            area.y + round(area.height * 0.56),
            area.width,
            round(area.height * 0.42) - label - m.gap,
        )
        bar_chart(canvas, style, chart, d.chart, hi=d.maximum, color=style.good)
        canvas.hline(chart.x, chart.bottom, chart.width, style.border)
        draw_fitted(
            canvas,
            style,
            area.x,
            area.bottom - 1,
            d.axis,
            width=area.width,
            size=label,
            color=style.muted,
        )
        area = Rect(area.x, area.y, area.width, round(area.height * 0.52))
    elif m.tall:
        art, area = area.rows(2, m.gap)
        _rocket(canvas, style, art)
    else:
        art, area = area.columns([area.width // 4, 0], m.gap)
        _rocket(canvas, style, art)
    cx = area.x + area.width // 2
    top = area.y + round(area.height * 0.13) + cap(label) // 2
    draw_fitted(
        canvas,
        style,
        cx,
        top,
        d.label,
        width=area.width,
        size=round(m.em * 1.3),
        weight="semibold",
        align=Align.CENTER,
    )
    size = min(round(area.height * 0.48), m.em * 5)
    draw_fitted(
        canvas,
        style,
        cx,
        area.y + area.height // 2 + cap(size) // 2,
        d.value,
        width=area.width,
        size=size,
        color=style.accent,
        weight="semibold",
        align=Align.CENTER,
    )
    draw_fitted(
        canvas,
        style,
        cx,
        area.bottom - round(area.height * 0.08),
        d.detail,
        width=area.width,
        size=m.em,
        color=style.muted,
        align=Align.CENTER,
    )


def _page(canvas: Canvas, style: Style, body: Rect, d: Instrument) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    main, table = body.rows(2, m.gap) if m.tall else body.columns([body.width // 2, 0], m.margin)
    _hero(canvas, style, main, d)
    for row, (key, value) in zip(table.rows(len(d.rows)), d.rows, strict=True):
        y = row.y + row.height // 2
        label = m.label_for(style)
        if not m.tall and row.height < 3 * m.em:
            left, right = row.columns([round(row.width * 0.42), 0], m.gap)
            draw_fitted(
                canvas,
                style,
                left.x,
                y + cap(label) // 2,
                key,
                width=left.width,
                size=label,
                color=style.muted,
            )
            draw_fitted(
                canvas,
                style,
                right.right,
                y + cap(m.em) // 2,
                value,
                width=right.width,
                size=m.em,
                weight="semibold",
                align=Align.RIGHT,
            )
        else:
            draw_fitted(
                canvas,
                style,
                row.x,
                y - m.gap // 2,
                key.upper(),
                width=row.width,
                size=label,
                color=style.muted,
            )
            draw_fitted(
                canvas,
                style,
                row.x,
                y + cap(m.em) + m.gap,
                value,
                width=row.width,
                size=round(m.em * 1.25),
                weight="semibold",
            )
        if row.bottom < body.bottom:
            canvas.hline(row.x, row.bottom, row.width, style.border)


def draw_space(
    canvas: Canvas,
    ctx: RenderContext,
    view: str,
    data: Schedule | SpaceWeather | AuroraGrid | None,
    fresh: Freshness,
    *,
    fetched: datetime | None,
) -> None:
    d = None
    message = "No upcoming launch"
    if isinstance(data, AuroraGrid):
        d = _aurora(data, ctx)
        message = "Set location"
    elif isinstance(data, SpaceWeather):
        d = _solar(data)
    elif data is not None:
        d = _schedule(data, ctx)
    source = "The Space Devs" if view == "launches" else "NOAA SWPC"
    small, large = TITLES[view]
    if fresh.state == DataState.STALE and view != "solar":
        message = "Stale data"
        d = None
    if ctx.profile is RenderProfile.MATRIX:
        body = draw_frame(canvas, ctx, title=small, data=fresh, footer=source)
        if not fresh.has_data:
            draw_data_notice(canvas, body, fresh)
        elif d:
            _matrix(canvas, body, d)
        else:
            draw_notice(canvas, body, message.upper())
        return
    style = style_for(ctx)
    body = draw_page(canvas, ctx, style, title=large, footer=source, data=fresh, updated=fetched)
    if not fresh.has_data:
        draw_page_data_notice(canvas, style, body, fresh)
    elif d:
        _page(canvas, style, body, d)
    else:
        draw_page_notice(canvas, style, body, message)
    apply_burn_in_shift(canvas, ctx)
