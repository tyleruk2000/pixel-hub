"""LED matrix layouts (128x64 and 64x32): the dash, flag cards and the data pages."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.iracing.model import (
    CarRow,
    FlagState,
    delta_text,
    gap_text,
    lap_time,
    light_colour,
    strength_of_field,
)
from pixelhub.render import Align, load_font
from pixelhub.sdk import Cell, Column, Row, draw_frame, draw_notice
from pixelhub.sdk.screen import (
    ACCENT,
    ALERT,
    CAUTION,
    FAINT,
    GOOD,
    LABEL,
    SIM,
    TEXT,
    Rect,
    draw_tag,
)
from pixelhub.sdk.widgets import draw_rows, draw_table, page_index

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.apps.iracing.view import Summary, View
    from pixelhub.render import Canvas
    from pixelhub.sdk import Freshness, RenderContext

DELTA_RANGE_S = 2.0
LOW_FUEL_LAPS = 2.0
LAPPING: tuple[int, int, int] = (255, 110, 90)
LAPPED: tuple[int, int, int] = (90, 150, 255)
DIM_LIGHT: tuple[int, int, int] = (24, 24, 24)


def _blink(now: datetime, hz: float = 4.0) -> bool:
    return int(now.timestamp() * hz * 2) % 2 == 0


def shift_lights(
    canvas: Canvas, view: View, now: datetime, *, y: int, height: int, count: int
) -> None:
    lights = view.lights
    cell = canvas.width // count
    lit = lights.lit(view.tel.rpm, count) if lights else 0
    blink = lights is not None and lights.blinking(view.tel.rpm)
    for i in range(count):
        colour = light_colour(i, count) if i < lit else DIM_LIGHT
        if blink:
            colour = (235, 45, 45) if _blink(now) else (30, 110, 255)
        canvas.rect(i * cell, y, cell - 1, height, colour, filled=True)


def delta_bar(canvas: Canvas, rect: Rect, delta: float | None) -> None:
    x, y, width, height = rect.x, rect.y, rect.width, rect.height
    centre = x + width // 2
    canvas.hline(x, y + height, width, FAINT)
    canvas.vline(centre, y - 1, height + 2, LABEL)
    if delta is None:
        return
    reach = round(min(1.0, abs(delta) / DELTA_RANGE_S) * (width // 2))
    colour = GOOD if delta < 0 else ALERT
    if delta < 0:
        canvas.rect(centre - reach, y, reach, height, colour, filled=True)
    else:
        canvas.rect(centre + 1, y, reach, height, colour, filled=True)


def _delta_colour(delta: float | None) -> tuple[int, int, int]:
    if delta is None:
        return LABEL
    return GOOD if delta < 0 else ALERT


def _gear(gear: int) -> str:
    return "R" if gear < 0 else "N" if gear == 0 else str(gear)


def dash(canvas: Canvas, ctx: RenderContext, view: View) -> None:
    if canvas.height < 48 or canvas.width < 96:  # noqa: PLR2004
        _dash_small(canvas, ctx, view)
        return
    tel, units = view.tel, view.units
    shift_lights(canvas, view, ctx.now, y=0, height=3, count=16)
    flag = view.flag
    canvas.hline(0, 4, canvas.width, flag.colour if flag.key != "none" else FAINT)
    big, small, tiny = load_font("7x13B"), load_font("4x6"), load_font("tom-thumb")
    lights = view.lights
    gear_colour = ALERT if lights and lights.shift_now(tel.rpm) else TEXT
    canvas.text(
        64, 7, _gear(tel.gear), load_font("10x20"), gear_colour, align=Align.CENTER, scale=2
    )
    pos = tel.class_position or tel.position
    canvas.text(2, 7, f"P{pos}" if pos else "P--", big, TEXT)
    if tel.position and tel.class_position and tel.position != tel.class_position:
        canvas.text(2, 21, f"OA {tel.position}", small, LABEL)
    canvas.text(2, 29, f"L{view.laps_text}", small, TEXT)
    if remaining := view.remaining_text:
        canvas.text(2, 36, remaining, tiny, CAUTION if "FINAL" in remaining else LABEL)
    right = canvas.width - 2
    canvas.text(right, 7, str(units.speed(tel.speed_mps)), big, TEXT, align=Align.RIGHT)
    canvas.text(right, 21, units.speed_label, small, LABEL, align=Align.RIGHT)
    fuel = units.fuel_text(view.plan.fuel_l)
    canvas.text(
        right, 29, f"{fuel}{units.fuel_label}" if fuel else "--", small, TEXT, align=Align.RIGHT
    )
    laps = view.plan.laps_left
    low = laps is not None and laps < 2  # noqa: PLR2004
    canvas.text(
        right,
        36,
        f"{laps:.1f} LAPS" if laps is not None else "-- LAPS",
        tiny,
        CAUTION if low else LABEL,
        align=Align.RIGHT,
    )
    canvas.text(right, 42, "EST", tiny, FAINT, align=Align.RIGHT)
    delta = tel.delta_best_s
    canvas.text(
        64,
        48,
        delta_text(delta) or "--.--",
        load_font("6x10"),
        _delta_colour(delta),
        align=Align.CENTER,
    )
    canvas.text(2, 50, view.incidents_text or "", small, LABEL)
    last = lap_time(tel.lap_last_s)
    canvas.text(right, 50, last or "", small, LABEL, align=Align.RIGHT)
    delta_bar(canvas, Rect(2, 59, canvas.width - 4, 3), delta)
    if view.simulated:
        draw_tag(canvas, 16, 43, "SIM", SIM)


def _dash_small(canvas: Canvas, ctx: RenderContext, view: View) -> None:
    tel = view.tel
    shift_lights(canvas, view, ctx.now, y=0, height=2, count=8)
    flag = view.flag
    canvas.hline(0, 3, canvas.width, flag.colour if flag.key != "none" else FAINT)
    lights = view.lights
    gear_colour = ALERT if lights and lights.shift_now(tel.rpm) else TEXT
    mid = canvas.width // 2
    canvas.text(mid, 6, _gear(tel.gear), load_font("9x18B"), gear_colour, align=Align.CENTER)
    small, tiny = load_font("5x8"), load_font("tom-thumb")
    pos = tel.class_position or tel.position
    canvas.text(1, 6, f"P{pos}" if pos else "P-", small, TEXT)
    canvas.text(1, 16, view.laps_text, tiny, LABEL)
    right = canvas.width - 1
    canvas.text(right, 6, str(view.units.speed(tel.speed_mps)), small, TEXT, align=Align.RIGHT)
    fuel = view.units.fuel_text(view.plan.fuel_l)
    canvas.text(
        right,
        16,
        f"{fuel}{view.units.fuel_label}" if fuel else "--",
        tiny,
        LABEL,
        align=Align.RIGHT,
    )
    canvas.text(1, 23, delta_text(tel.delta_best_s) or "", tiny, _delta_colour(tel.delta_best_s))
    delta_bar(canvas, Rect(0, 29, canvas.width, 2), tel.delta_best_s)
    if view.simulated:
        draw_tag(canvas, right, 23, "SIM", SIM)


def flag_card(canvas: Canvas, flag: FlagState, *, simulated: bool) -> None:
    w, h = canvas.width, canvas.height
    if flag.key == "checkered":
        square = max(4, h // 8)
        for y in range(0, h, square):
            for x in range(0, w, square):
                on = (x // square + y // square) % 2 == 0
                canvas.rect(x, y, square, square, (235, 235, 235) if on else (0, 0, 0), filled=True)
    elif flag.key == "meatball":
        canvas.fill((0, 0, 0))
        r = h // 3
        for dy in range(-r, r + 1):
            span = int((r * r - dy * dy) ** 0.5)
            canvas.hline(w // 2 - span, h // 2 + dy, 2 * span + 1, flag.colour)
    elif flag.key == "black":
        canvas.fill((0, 0, 0))
        canvas.rect(0, 0, w, h, (255, 255, 255))
        canvas.rect(1, 1, w - 2, h - 2, (255, 255, 255))
    else:
        canvas.fill(flag.colour)
    font = load_font("7x13B" if w >= 96 else "5x8")  # noqa: PLR2004
    label = flag.label
    tw = font.text_width(label)
    box_h = font.line_height + 4
    y = (h - box_h) // 2
    if flag.key in ("checkered", "meatball"):
        canvas.rect((w - tw) // 2 - 3, y, tw + 6, box_h, (0, 0, 0), filled=True)
        ink = (255, 255, 255)
    else:
        ink = flag.ink
    canvas.text(w // 2, y + 2, label, font, ink, align=Align.CENTER)
    if simulated:
        draw_tag(canvas, w - 2, 3, "SIM", SIM)


def _rows(canvas: Canvas, body: Rect, rows: list[Row]) -> None:
    compact = body.height < 30  # noqa: PLR2004
    font = load_font("tom-thumb" if compact else "5x8")
    draw_rows(
        canvas,
        body.inset(1, 0),
        rows,
        label_font=load_font("tom-thumb" if compact else "4x6"),
        value_font=font,
        row_height=6 if compact else 9,
    )


def timing(canvas: Canvas, ctx: RenderContext, view: View, data: Freshness) -> None:
    tel = view.tel
    body = draw_frame(
        canvas, ctx, title="TIMING", context=f"L{view.laps_text}", rule=view.flag.colour, data=data
    )
    _rows(
        canvas,
        body,
        [
            Row("LAST", lap_time(tel.lap_last_s)),
            Row("BEST", lap_time(tel.lap_best_s), GOOD),
            Row("DELTA", delta_text(tel.delta_best_s), _delta_colour(tel.delta_best_s)),
            Row("OPTIMAL", delta_text(tel.delta_optimal_s), _delta_colour(tel.delta_optimal_s)),
            Row(
                "SESSION",
                delta_text(tel.delta_session_best_s),
                _delta_colour(tel.delta_session_best_s),
            ),
        ],
    )


def _car_cells(row: CarRow, gap: str | None, *, wide: bool) -> list[str | Cell | None]:
    name_colour = (
        ACCENT
        if row.is_player
        else (LAPPING if row.laps_relative > 0 else LAPPED if row.laps_relative < 0 else TEXT)
    )
    if row.in_pit:
        name_colour = LABEL
    cells: list[str | Cell | None] = [
        Cell(str(row.class_position or row.position), LABEL),
        Cell(row.number, row.class_colour or TEXT),
        Cell(row.short.upper(), name_colour),
    ]
    if wide:
        cells.append(Cell("PIT", CAUTION) if row.in_pit else "")
    cells.append(Cell(gap or "", name_colour))
    return cells


def car_table(
    canvas: Canvas,
    ctx: RenderContext,
    view: View,
    rows: list[CarRow],
    *,
    title: str,
    relative_gaps: bool,
    data: Freshness,
    page_seconds: int,
) -> None:
    body = draw_frame(
        canvas, ctx, title=title, context=view.laps_text, rule=view.flag.colour, data=data
    )
    if not rows:
        draw_notice(canvas, body, "NO CARS", ["WAITING FOR STANDINGS"], color=LABEL)
        return
    wide = canvas.width >= 96  # noqa: PLR2004
    font = load_font("4x6" if wide else "tom-thumb")
    columns = (
        [
            Column(10, Align.RIGHT),
            Column(14, Align.RIGHT),
            Column(56),
            Column(12),
            Column(24, Align.RIGHT),
        ]
        if wide
        else [Column(8, Align.RIGHT), Column(10, Align.RIGHT), Column(18), Column(20, Align.RIGHT)]
    )
    cells = []
    for row in rows:
        gap = (
            gap_text(row.gap_s)
            if relative_gaps
            else ("LEAD" if row.gap_s == 0 else gap_text(row.gap_s))
        )
        if row.is_player and relative_gaps:
            gap = ""
        cells.append(_car_cells(row, gap, wide=wide))
    per_page = max(1, body.height // (font.line_height + 1))
    pages = max(1, -(-len(cells) // per_page))
    page = 0 if relative_gaps else page_index(ctx.now, page_seconds, pages)
    draw_table(canvas, body, columns, cells, font=font, row_height=font.line_height + 1, page=page)


def fuel(canvas: Canvas, ctx: RenderContext, view: View, data: Freshness) -> None:
    plan, units, tel = view.plan, view.units, view.tel
    body = draw_frame(canvas, ctx, title="FUEL", context="EST", rule=view.flag.colour, data=data)
    unit = units.fuel_label
    rows = [
        Row("FUEL", f"{units.fuel_text(plan.fuel_l)} {unit}" if plan.fuel_l is not None else None),
        Row("PER LAP", f"{units.fuel_text(plan.per_lap_l, 2)} {unit}" if plan.per_lap_l else None),
        Row(
            "LAPS",
            f"{plan.laps_left:.1f}" if plan.laps_left is not None else None,
            CAUTION if plan.laps_left is not None and plan.laps_left < LOW_FUEL_LAPS else None,
        ),
        Row(
            "TO FINISH",
            (f"+{units.fuel_text(plan.to_finish_l)} {unit}" if plan.to_finish_l else "OK")
            if plan.to_finish_l is not None
            else None,
            CAUTION if plan.to_finish_l else GOOD,
        ),
    ]
    tyres = tel.tyres
    if tyres is not None and body.height >= 40:  # noqa: PLR2004
        wear = [getattr(tyres, c).wear_pct for c in ("lf", "rf", "lr", "rr")]
        if all(w is not None for w in wear):
            rows.append(Row("TYRES", " ".join(f"{round(min(w))}" for w in wear if w)))
    _rows(canvas, body, rows)


def session(canvas: Canvas, ctx: RenderContext, view: View, data: Freshness) -> None:
    s = view.session
    body = draw_frame(
        canvas,
        ctx,
        title="SESSION",
        context=(s.session_type.upper() if s else ""),
        rule=view.flag.colour,
        data=data,
    )
    me = next((d for d in s.drivers if d.is_player), None) if s else None
    sof = strength_of_field(s)
    air = (
        view.tel.air_temp_c
        if view.tel.air_temp_c is not None
        else (s.weather_temp_c if s else None)
    )
    track = (
        view.tel.track_temp_c
        if view.tel.track_temp_c is not None
        else (s.track_temp_c if s else None)
    )
    _rows(
        canvas,
        body,
        [
            Row("TRACK", s.track_name.upper() if s else None),
            Row(
                "AIR/TRK",
                f"{air:.0f}/{track:.0f}C" if air is not None and track is not None else None,
            ),
            Row("SOF EST", str(sof) if sof else None),
            Row("IRATING", str(me.irating) if me and me.irating else None, ACCENT),
            Row("LICENCE", me.licence if me and me.licence else None),
        ],
    )


def idle(canvas: Canvas, ctx: RenderContext, summary: Summary | None, *, simulated: bool) -> None:
    body = draw_frame(canvas, ctx, title="IRACING", context="SIM" if simulated else "", rule=FAINT)
    if summary is None:
        draw_notice(
            canvas, body, "NOT RUNNING", ["START IRACING AND", "THE SIM BRIDGE"], color=LABEL
        )
        return
    pos = summary.class_position or summary.position
    draw_notice(
        canvas,
        body,
        f"LAST P{pos}" if pos else "LAST SESSION",
        [summary.track.upper(), f"BEST {lap_time(summary.best_lap_s) or '--'}"],
        color=TEXT,
    )
