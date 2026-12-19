"""Native layouts for colour screens (the 800x480 LCD is the natural home: a sim dash
with shift lights across the top) and a calm e-paper summary page."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.iracing.model import (
    CarRow,
    delta_text,
    gap_text,
    lap_time,
    light_colour,
    strength_of_field,
)
from pixelhub.render import Align
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, fit_size, width_of
from pixelhub.sdk.page import draw_page, draw_page_notice
from pixelhub.sdk.panels import (
    Emphasis,
    HCell,
    HCol,
    big_number,
    grid,
    panel,
    stack,
    table,
    value_tile,
)
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen, mix
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.apps.iracing.view import Summary, View
    from pixelhub.render import Canvas
    from pixelhub.sdk import Freshness, RenderContext

LIGHTS = 15
UNLIT: tuple[int, int, int] = (26, 28, 30)
BLUE: tuple[int, int, int] = (30, 110, 255)
RED: tuple[int, int, int] = (235, 45, 45)
GREEN: tuple[int, int, int] = (40, 205, 90)
DELTA_RANGE_S = 2.0
SHORT_BODY = 240


def _gear(gear: int) -> str:
    return "R" if gear < 0 else "N" if gear == 0 else str(gear)


def _blink(now: datetime) -> bool:
    return int(now.timestamp() * 8) % 2 == 0


def dash(canvas: Canvas, ctx: RenderContext, view: View, style: Style) -> None:
    w, h = canvas.width, canvas.height
    canvas.fill(style.background)
    m = Metrics.of(w, h)
    margin = max(6, round(min(w, h) * 0.025))
    strip_h = round(min(w, h) * 0.1)
    lit = _shift_lights(canvas, ctx, view, style, Rect(margin, margin, w - 2 * margin, strip_h))
    bar = _rpm_bar(
        canvas,
        view,
        style,
        lit,
        Rect(margin, margin + strip_h + m.gap // 2, w - 2 * margin, max(6, round(h * 0.03))),
    )
    strip = _flag_strip(canvas, view, style, margin)
    _dash_body(
        canvas,
        view,
        style,
        Rect(margin, bar.bottom + m.gap, w - 2 * margin, strip.y - m.gap - bar.bottom - m.gap),
    )


def _shift_lights(canvas: Canvas, ctx: RenderContext, view: View, style: Style, area: Rect) -> int:
    """The lights across the top; returns how many are lit."""
    tel, lights = view.tel, view.lights
    margin, strip_h = area.x, area.height
    w = area.width + 2 * margin
    slot = (w - 2 * margin) / LIGHTS
    r = min(strip_h / 2, slot / 2) * 0.78
    lit = lights.lit(tel.rpm, LIGHTS) if lights else 0
    blink = lights is not None and lights.blinking(tel.rpm)
    cy = margin + strip_h / 2
    with Pen(canvas, style) as pen:
        for i in range(LIGHTS):
            cx = margin + slot * (i + 0.5)
            colour = light_colour(i, LIGHTS) if i < lit else UNLIT
            if blink:
                colour = RED if _blink(ctx.now) else BLUE
            if colour != UNLIT:
                pen.circle(cx, cy, r * 1.25, fill=mix(style.background, colour, 0.25))
            pen.circle(cx, cy, r, fill=colour)
            pen.circle(cx, cy, r, outline=(60, 64, 68) if colour == UNLIT else colour, width=1.5)
    return lit


def _rpm_bar(canvas: Canvas, view: View, style: Style, lit: int, bar: Rect) -> Rect:
    """Engine speed against the redline, with a tick at the car's shift point."""
    tel, lights = view.tel, view.lights
    canvas.rect(bar.x, bar.y, bar.width, bar.height, style.panel, filled=True)
    redline = (view.session.redline_rpm if view.session else None) or (
        lights.last if lights else None
    )
    if redline:
        frac = max(0.0, min(1.0, tel.rpm / redline))
        zone = light_colour(min(LIGHTS - 1, lit - 1), LIGHTS) if lit else style.muted
        canvas.rect(bar.x, bar.y, round(bar.width * frac), bar.height, zone, filled=True)
        if lights:
            x = bar.x + round(bar.width * min(1.0, lights.shift / redline))
            canvas.rect(x - 1, bar.y - 2, 3, bar.height + 4, style.text, filled=True)
    return bar


def _flag_strip(canvas: Canvas, view: View, style: Style, margin: int) -> Rect:
    """The flag across the bottom: a solid band while a flag is out."""
    w, h = canvas.width, canvas.height
    m = Metrics.of(w, h)
    flag = view.flag
    strip = Rect(0, h - round(h * 0.085), w, round(h * 0.085))
    if flag.key not in ("none", "green"):
        canvas.rect(strip.x, strip.y, strip.width, strip.height, flag.colour, filled=True)
        size = round(strip.height * 0.6)
        draw_fitted(
            canvas,
            style,
            w // 2,
            strip.y + (strip.height + cap(size)) // 2,
            flag.label + (" · SIM" if view.simulated else ""),
            width=w - 2 * margin,
            size=size,
            color=flag.ink,
            weight="semibold",
            align=Align.CENTER,
        )
    else:
        colour = GREEN if flag.key == "green" else style.faint
        canvas.rect(0, strip.bottom - 4, w, 4, colour, filled=True)
        size = m.small
        draw_text(
            canvas,
            style,
            margin,
            strip.bottom - 10,
            flag.label or "NO FLAG",
            size=size,
            color=colour,
            weight="semibold",
            tracking=0.08,
        )
        if view.simulated:
            draw_text(
                canvas,
                style,
                w - margin,
                strip.bottom - 10,
                "SIMULATED",
                size=size,
                color=style.sim,
                weight="semibold",
                align=Align.RIGHT,
                tracking=0.08,
            )
    return strip


def _dash_body(canvas: Canvas, view: View, style: Style, body: Rect) -> None:
    """On portrait screens put gear and speed above both telemetry columns."""
    m = Metrics.of(canvas.width, canvas.height)
    tel = view.tel
    if m.tall:
        top, bottom = stack(body, [1.0, 2.0], gap=m.gap)
        _portrait_gear(canvas, style, top, view, m)
        left, right = stack(bottom, [1.0, 1.0], gap=m.gap, vertical=False)
    else:
        left, centre, right = stack(body, [0.29, 0.42, 0.29], gap=m.gap, vertical=False)
        _gear_panel(canvas, style, centre, view)
    pos = tel.class_position or tel.position
    overall = f"Overall {tel.position}" if tel.position and tel.position != pos else None
    short = body.height < SHORT_BODY  # a wide, low strip: two tiles a side
    tiles_l = stack(left, [1.0] * (2 if short else 3), gap=m.gap)
    value_tile(canvas, style, tiles_l[0], "Position", f"P{pos}" if pos else None, sub=overall)
    value_tile(canvas, style, tiles_l[1], "Lap", view.laps_text, sub=view.remaining_text)
    if not short:
        value_tile(
            canvas,
            style,
            tiles_l[2],
            "Last lap",
            lap_time(tel.lap_last_s),
            sub=f"Best {lap_time(tel.lap_best_s) or '--'}",
        )
    tiles_r = stack(right, [1.0] * (2 if short else 3), gap=m.gap)
    _delta_tile(canvas, style, tiles_r[0], tel.delta_best_s)
    plan = view.plan
    units = view.units
    laps = f"{plan.laps_left:.1f} laps EST" if plan.laps_left is not None else "laps: measuring"
    low = plan.laps_left is not None and plan.laps_left < 2  # noqa: PLR2004
    value_tile(
        canvas,
        style,
        tiles_r[1],
        "Fuel",
        units.fuel_text(plan.fuel_l),
        unit=units.fuel_label,
        sub=laps,
        color=style.caution if low else None,
    )
    if not short:
        value_tile(
            canvas,
            style,
            tiles_r[2],
            "Incidents",
            view.incidents_text,
            color=style.caution if (tel.incidents or 0) > 0 else None,
        )


def _portrait_gear(canvas: Canvas, style: Style, rect: Rect, view: View, m: Metrics) -> None:
    gear, speed = stack(rect, [0.36, 0.64], gap=m.gap, vertical=False)
    lights = view.lights
    shift = lights is not None and lights.shift_now(view.tel.rpm)
    big_number(
        canvas,
        style,
        panel(canvas, style, gear, title="Gear"),
        _gear(view.tel.gear),
        max_size=rect.height,
        color=RED if shift else style.text,
        align=Align.CENTER,
    )
    big_number(
        canvas,
        style,
        panel(canvas, style, speed, title=view.units.speed_label),
        str(view.units.speed(view.tel.speed_mps)),
        max_size=rect.height,
        align=Align.CENTER,
    )


def _gear_panel(canvas: Canvas, style: Style, rect: Rect, view: View) -> None:
    inner = panel(canvas, style, rect)
    tel = view.tel
    lights = view.lights
    shift = lights is not None and lights.shift_now(tel.rpm)
    speed_size = max(14, round(inner.height * 0.16))
    gear_room = inner.height - cap(speed_size) * 2 - 6
    size = fit_size(
        "8", inner.width, max_size=round(gear_room / 0.72), max_cap=gear_room, weight="semibold"
    )
    gear_colour = RED if shift else style.text
    base = inner.y + (gear_room + cap(size)) // 2
    draw_text(
        canvas,
        style,
        inner.x + inner.width // 2,
        base,
        _gear(tel.gear),
        size=size,
        color=gear_colour,
        weight="semibold",
        align=Align.CENTER,
    )
    speed = str(view.units.speed(tel.speed_mps))
    y = inner.bottom - 2
    width = width_of(speed, speed_size, "semibold")
    unit_size = round(speed_size * 0.5)
    cx = inner.x + inner.width // 2 - (width + unit_size * 2) // 2
    x = cx + draw_text(canvas, style, cx, y, speed, size=speed_size, weight="semibold")
    draw_text(canvas, style, x + 6, y, view.units.speed_label, size=unit_size, color=style.muted)


def _delta_tile(canvas: Canvas, style: Style, rect: Rect, delta: float | None) -> None:
    colour = None if delta is None else (style.good if delta < 0 else style.alert)
    value_tile(canvas, style, rect, "Delta to best", delta_text(delta), color=colour)
    inner = Rect(rect.x + 8, rect.bottom - 12, rect.width - 16, 5)
    mid = inner.x + inner.width // 2
    canvas.rect(inner.x, inner.y, inner.width, inner.height, style.border, filled=True)
    if delta is not None and colour is not None:
        reach = round(min(1.0, abs(delta) / DELTA_RANGE_S) * inner.width / 2)
        x = mid - reach if delta < 0 else mid
        canvas.rect(x, inner.y, reach, inner.height, colour, filled=True)
    canvas.rect(mid - 1, inner.y - 3, 2, inner.height + 6, style.text, filled=True)


# -- pages --------------------------------------------------------------------------------


def _page(
    canvas: Canvas, ctx: RenderContext, style: Style, view: View, *, title: str, data: Freshness
) -> Rect:
    s = view.session
    context = f"{s.track_name} · {s.session_type}" if s else "iRacing"
    status = view.flag.colour if view.flag.key not in ("none", "green") else None
    return draw_page(
        canvas,
        ctx,
        style,
        title=title,
        context=context,
        footer=f"Lap {view.laps_text}",
        data=data,
        status=status,
    )


def timing(canvas: Canvas, ctx: RenderContext, view: View, style: Style, data: Freshness) -> None:
    body = _page(canvas, ctx, style, view, title="Timing", data=data)
    tel = view.tel
    m = Metrics.of(canvas.width, canvas.height)
    cells = grid(body, 1, 6, gap=m.gap) if m.tall else grid(body, 3, 2, gap=m.gap)
    for rect, (label, value, colour) in zip(
        cells,
        (
            ("Last lap", lap_time(tel.lap_last_s), None),
            ("Best lap", lap_time(tel.lap_best_s), style.good),
            ("Current", lap_time(tel.lap_current_s), None),
            ("Delta to best", delta_text(tel.delta_best_s), _delta(style, tel.delta_best_s)),
            (
                "Delta to optimal",
                delta_text(tel.delta_optimal_s),
                _delta(style, tel.delta_optimal_s),
            ),
            (
                "Delta to session best",
                delta_text(tel.delta_session_best_s),
                _delta(style, tel.delta_session_best_s),
            ),
        ),
        strict=True,
    ):
        value_tile(canvas, style, rect, label, value, color=colour)


def _delta(style: Style, delta: float | None) -> tuple[int, int, int] | None:
    return None if delta is None else (style.good if delta < 0 else style.alert)


def cars(
    canvas: Canvas,
    ctx: RenderContext,
    view: View,
    style: Style,
    data: Freshness,
    *,
    rows: list[CarRow],
    relative_gaps: bool,
    page_seconds: int,
) -> None:
    body = _page(
        canvas, ctx, style, view, title="Relative" if relative_gaps else "Standings", data=data
    )
    if not rows:
        draw_page_notice(canvas, style, body, "No cars yet", ["Waiting for standings"])
        return
    m = Metrics.of(canvas.width, canvas.height)
    room = body.height - cap(m.small) - m.gap
    size = m.em
    row_h = round(m.em * 1.75)
    if m.tall:
        # Fit two lines per car, leaving extra space in short relative lists.
        row_h = max(m.em, min(m.em * 2, room // (2 * len(rows))))
        size = min(m.em, max(m.small, row_h * 4 // 5))
    car_h = row_h * 2 if m.tall else row_h
    per_page = max(1, room // car_h)
    pages = max(1, -(-len(rows) // per_page))
    page = 0 if relative_gaps else page_index(ctx.now, page_seconds, pages)
    shown = rows[page * per_page : (page + 1) * per_page]
    pos_width = round(m.em * (2.6 if m.tall else 2.2))
    columns = [HCol(pos_width, Align.RIGHT, "Pos")]
    if not m.tall:
        columns.append(HCol(round(size * 2.6), Align.RIGHT, "No."))
    columns.append(HCol(1.0, Align.LEFT, "Driver"))
    if not m.tall:
        columns.append(HCol(round(size * 7.5), Align.LEFT, "Licence"))
        columns.append(HCol(round(size * 3.2), Align.LEFT, "Pit"))
    gap_label = "Gap EST" if m.tall else "Gap"
    columns.append(HCol(round(m.em * 4.4), Align.RIGHT, gap_label if relative_gaps else "Behind"))
    cells = []
    for row in shown:
        emphasis: Emphasis = (
            "strong"
            if row.is_player
            else (
                "alert" if row.laps_relative > 0 else "muted" if row.laps_relative < 0 else "normal"
            )
        )
        gap = (
            ""
            if row.is_player and relative_gaps
            else ("Leader" if not relative_gaps and row.gap_s == 0 else gap_text(row.gap_s))
        )
        separator = " · " if m.tall else " "
        licence = separator.join(x for x in (row.licence, str(row.irating or "")) if x)
        position = HCell(str(row.class_position or row.position or "--"))
        driver = HCell(row.name or None, emphasis)
        rating = HCell(licence or None, "muted")
        pit = HCell("PIT", "caution") if row.in_pit else HCell("")
        interval = HCell(gap, emphasis)
        if m.tall:
            cells.append([position, driver, interval])
            cells.append([HCell(f"#{row.number}" if row.number else None, "muted"), rating, pit])
        else:
            cells.append([position, HCell(row.number, "muted"), driver, rating, pit, interval])
    table(canvas, style, body, columns, cells, size=size, row_height=row_h)
    if not style.eink:
        _class_bars(canvas, body, shown, pos_width=pos_width, row_h=car_h, m=m)


def _class_bars(
    canvas: Canvas, body: Rect, rows: list[CarRow], *, pos_width: int, row_h: int, m: Metrics
) -> None:
    """A class colour bar beside each car number, as iRacing's own boxes show it."""
    pad = max(4, m.gap // 2)
    y = body.y + cap(m.small) + pad + pad // 2
    x = body.x + pos_width + (pad - 2 if m.tall else pad * 2)
    for row in rows:
        if row.class_colour:
            canvas.rect(x, y + 4, 4, row_h - 8, row.class_colour, filled=True)
        y += row_h


def fuel(canvas: Canvas, ctx: RenderContext, view: View, style: Style, data: Freshness) -> None:
    body = _page(canvas, ctx, style, view, title="Fuel & tyres", data=data)
    plan, units, tel = view.plan, view.units, view.tel
    m = Metrics.of(canvas.width, canvas.height)
    top, bottom = stack(body, [1.0, 1.0], gap=m.gap)
    columns = 2 if m.tall else 4
    tiles = grid(top, columns, 4 // columns, gap=m.gap)
    unit = units.fuel_label
    low = plan.laps_left is not None and plan.laps_left < 2  # noqa: PLR2004
    value_tile(canvas, style, tiles[0], "Fuel", units.fuel_text(plan.fuel_l), unit=unit)
    value_tile(
        canvas,
        style,
        tiles[1],
        "Per lap EST",
        units.fuel_text(plan.per_lap_l, 2),
        unit=unit,
        sub=f"{plan.measured_laps} lap{'s' if plan.measured_laps != 1 else ''} measured",
    )
    value_tile(
        canvas,
        style,
        tiles[2],
        "Laps left EST",
        f"{plan.laps_left:.1f}" if plan.laps_left is not None else None,
        color=style.caution if low else None,
    )
    add = plan.to_finish_l
    value_tile(
        canvas,
        style,
        tiles[3],
        "To finish EST",
        None if add is None else (f"+{units.fuel_text(add)}" if add > 0 else "Enough"),
        unit=unit if add else "",
        color=style.caution if add else style.good,
    )
    if tel.tyres is None:
        inner = panel(canvas, style, bottom, title="Tyres")
        draw_page_notice(
            canvas,
            style,
            inner,
            "Tyres: in the pits only",
            ["iRacing measures wear and temperatures in the pit stall"],
        )
        return
    corners = grid(bottom, columns, 4 // columns, gap=m.gap)
    for rect, (label, corner) in zip(
        corners,
        (
            ("Left front", tel.tyres.lf),
            ("Right front", tel.tyres.rf),
            ("Left rear", tel.tyres.lr),
            ("Right rear", tel.tyres.rr),
        ),
        strict=True,
    ):
        wear = corner.wear_pct
        temp = corner.temp_c
        value_tile(
            canvas,
            style,
            rect,
            label,
            f"{min(wear):.0f}" if wear else None,
            unit="%",
            sub=("  ".join(f"{t:.0f}°" for t in temp) if temp else None),
        )


def session(canvas: Canvas, ctx: RenderContext, view: View, style: Style, data: Freshness) -> None:
    body = _page(canvas, ctx, style, view, title="Session", data=data)
    s, tel = view.session, view.tel
    me = next((d for d in s.drivers if d.is_player), None) if s else None
    m = Metrics.of(canvas.width, canvas.height)
    cells = grid(body, 1, 6, gap=m.gap) if m.tall else grid(body, 3, 2, gap=m.gap)
    air = tel.air_temp_c if tel.air_temp_c is not None else (s.weather_temp_c if s else None)
    track = tel.track_temp_c if tel.track_temp_c is not None else (s.track_temp_c if s else None)
    sof = strength_of_field(s)
    laps = (
        f"{s.session_laps} laps"
        if s and s.session_laps
        else (f"{round(s.session_time_s / 60)} min" if s and s.session_time_s else None)
    )
    for rect, (label, value, unit, sub) in zip(
        cells,
        (
            ("Track", s.track_name if s else None, "", s.track_config if s else None),
            ("Session", s.session_type if s else None, "", laps),
            (
                "Weather",
                f"{air:.0f}" if air is not None else None,
                "°C",
                (f"Track {track:.0f}°C · {s.skies}" if track is not None and s else None),
            ),
            ("Strength of field EST", str(sof) if sof else None, "", "Mean iRating, your class"),
            ("Your iRating", str(me.irating) if me and me.irating else None, "", None),
            ("Licence", me.licence if me and me.licence else None, "", None),
        ),
        strict=True,
    ):
        value_tile(canvas, style, rect, label, value, unit=unit, sub=sub)


def idle(
    canvas: Canvas, ctx: RenderContext, style: Style, summary: Summary | None, data: Freshness
) -> None:
    body = draw_page(
        canvas,
        ctx,
        style,
        title="iRacing",
        context="Last session" if summary else "Sim bridge",
        data=data,
        updated=(summary.ended_at or summary.recorded_at) if summary else None,
    )
    if summary is None:
        draw_page_notice(
            canvas,
            style,
            body,
            "iRacing is not running",
            ["Start iRacing and the PixelHub Sim Bridge on your PC"],
        )
        return
    _summary(canvas, style, body, summary)


def summary_page(
    canvas: Canvas,
    ctx: RenderContext,
    style: Style,
    summary: Summary | None,
    data: Freshness,
    *,
    live: bool,
) -> None:
    """E-paper: the session in a few calm numbers (refreshed at most once a minute)."""
    title = "iRacing · last session"
    if live:
        title = "iRacing · replay" if data.simulated else "iRacing · live"
    body = draw_page(
        canvas,
        ctx,
        style,
        title=title,
        context=summary.track if summary else "",
        data=data,
        updated=(summary.ended_at or summary.recorded_at) if summary and not live else None,
    )
    if summary is None:
        draw_page_notice(
            canvas, style, body, "No session yet", ["Results appear here after you drive"]
        )
        return
    _summary(canvas, style, body, summary)


def _summary(canvas: Canvas, style: Style, body: Rect, summary: Summary) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    left, right = stack(body, [0.4, 0.6], gap=m.gap, vertical=m.tall)
    pos = summary.class_position or summary.position
    inner = panel(canvas, style, left)
    draw_text(
        canvas,
        style,
        inner.x,
        inner.y + cap(m.label_for(style)),
        summary.session_type or "Session",
        size=m.label_for(style),
        color=style.muted,
    )
    size = fit_size(
        f"P{pos or '-'}",
        inner.width,
        max_size=round(inner.height * 0.9),
        max_cap=inner.height - cap(m.label_for(style)) * 3,
        weight="semibold",
    )
    draw_text(
        canvas,
        style,
        inner.x,
        inner.bottom - cap(m.label_for(style)) * 2,
        f"P{pos}" if pos else "P-",
        size=size,
        weight="semibold",
    )
    if summary.position and summary.position != pos:
        draw_fitted(
            canvas,
            style,
            inner.x,
            inner.bottom,
            f"Overall P{summary.position}",
            width=inner.width,
            size=m.label_for(style),
            color=style.muted,
        )
    tiles = grid(right, 2, 2, gap=m.gap * 2 if style.eink else m.gap)
    if style.eink:
        x = tiles[0].right + m.gap
        y = tiles[0].bottom + m.gap
        canvas.vline(x, right.y, right.height, style.border)
        canvas.hline(right.x, y, right.width, style.border)
    value_tile(canvas, style, tiles[0], "Best lap", lap_time(summary.best_lap_s))
    value_tile(canvas, style, tiles[1], "Laps", str(summary.laps))
    value_tile(
        canvas,
        style,
        tiles[2],
        "Incidents",
        f"{summary.incidents}x" if summary.incidents is not None else None,
    )
    value_tile(
        canvas,
        style,
        tiles[3],
        "iRating",
        str(summary.irating) if summary.irating else None,
        sub=summary.licence or None,
    )
