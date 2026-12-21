"""Native race weekend, standings and telemetry pages."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from pixelhub.apps.f1.palette import STATUS_RULE, STATUS_TEXT, team_colour
from pixelhub.apps.f1.race_screens import BOARD_ROWS, _gap_text
from pixelhub.apps.f1.season_screens import ROWS_PER_PAGE, SECTOR_COLOURS
from pixelhub.apps.f1.track import Fit, outline_for
from pixelhub.apps.native import lettering
from pixelhub.sdk import Align
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import clock_text, draw_page_notice
from pixelhub.sdk.panels import HCell, HCol, stack, table
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from pixelhub.apps.f1.config import Screen
    from pixelhub.apps.f1.race import RaceMoment
    from pixelhub.apps.f1.season_screens import NextSession, TableRow
    from pixelhub.apps.f1.track import Outline
    from pixelhub.providers.f1.recording import CarPositions
    from pixelhub.sdk import Canvas, Rect, RenderContext
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.panels import Cell


def weekend(
    canvas: Canvas, ctx: RenderContext, body: Rect, nxt: NextSession, screen: Screen
) -> None:
    style = style_for(ctx)
    m = Metrics.of(canvas.width, canvas.height)
    race = nxt.race
    outline = outline_for(race.circuit_id)
    if screen == "timetable":
        slots: list[list[Cell]] = []
        for session in race.sessions:
            at = session.start
            day = ctx.preferences.localize(at) if at else session.day
            slots.append(
                [
                    HCell(session.name, "strong" if session == nxt.session else "normal"),
                    f"{day:%a %d}",
                    clock_text(at, ctx) if at else "--",
                ]
            )
        _table(
            canvas,
            style,
            body,
            [HCol(1.0, title="Session"), HCol(1.0, title="Date"), HCol(1.0, Align.RIGHT, "Local")],
            slots,
        )
        return
    if outline:
        ratio = 2.8 if screen == "map" else 1.1
        track, body = stack(body, [ratio, 1.0], gap=m.gap, vertical=m.tall)
        circuit(canvas, style, track, outline)
    start = nxt.session.start
    if screen == "map":
        lettering(canvas, style, body, [race.circuit_name, f"Round {race.round}"], limit=m.em * 2)
    elif start:
        hero, caption = stack(body, [2.4, 1.0], gap=m.gap)
        minutes = math.ceil((start - ctx.now).total_seconds() / 60)
        hours, remaining = divmod(minutes, 60)
        text = "In progress · EST" if nxt.under_way else f"{hours}h {remaining:02d}m"
        lettering(canvas, style, hero, [text], limit=m.em * 4, color=style.accent)
        local = ctx.preferences.localize(start)
        lettering(
            canvas, style, caption, [f"{local:%a %d %b} · {clock_text(start, ctx)}"], limit=m.em * 2
        )


def circuit(
    canvas: Canvas,
    style: Style,
    body: Rect,
    outline: Outline,
    *,
    now: RaceMoment | None = None,
    cars: CarPositions | None = None,
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    fit = Fit.into(outline, body.inset(m.gap, m.gap))
    points = [fit.pixel(p) for p in outline.points]
    breaks = (0, *outline.sectors, len(points) - 1)
    with Pen(canvas, style, body) as pen:
        for i, tone in enumerate(SECTOR_COLOURS):
            pen.line(points[breaks[i] : breaks[i + 1] + 1], style.signal(tone), max(3, m.em / 4))
        pen.dot(*points[0], m.em / 3, style.text)
        pen.dot(*points[0], m.em / 6, style.background)
        if not now or not cars:
            return
        positions = cars.at(now.t)
        for car in reversed(now.cars):
            if (xy := positions.get(car.number)) is not None:
                p = fit.pixel(outline.transform.apply(*xy))
                pen.dot(*p, m.em * 0.42, style.text if car.position == 1 else style.background)
                pen.dot(*p, m.em * 0.31, style.signal(team_colour(colour=car.colour)))


def standings(
    canvas: Canvas, style: Style, body: Rect, entries: list[TableRow], screen: Screen, *, page: int
) -> None:
    start = page * ROWS_PER_PAGE
    rows: list[list[Cell]] = [
        [r.position, HCell(r.name, "strong"), r.value]
        for r in entries[start : start + ROWS_PER_PAGE]
    ]
    title = "Team" if screen == "constructors" else "Driver"
    value = "Time" if screen == "result" else "Points"
    identity, score = (1.0, 1.9) if screen == "result" else (1.7, 1.2)
    _table(
        canvas,
        style,
        body,
        [HCol(0.55, title="Pos"), HCol(identity, title=title), HCol(score, Align.RIGHT, value)],
        rows,
    )


def race_card(canvas: Canvas, style: Style, body: Rect, text: str) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    canvas.rect(body.x, body.y, body.width, body.height, style.alert, filled=True)
    lettering(
        canvas,
        style,
        body.inset(m.margin, m.margin),
        [text],
        limit=m.em * 5,
        color=style.background,
    )


def leaderboard(
    canvas: Canvas,
    style: Style,
    body: Rect,
    now: RaceMoment,
    index: int,
    *,
    to_leader: bool,
    started: bool,
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    status, body = stack(body, [m.em * 2, 1.0], gap=m.gap // 2)
    lettering(
        canvas,
        style,
        status,
        [STATUS_TEXT[now.status]],
        limit=m.em * 2,
        color=style.signal(STATUS_RULE[now.status]),
    )
    cols = [HCol(0.6, title="Pos"), HCol(1.1, title="Driver")]
    if not m.tall:
        cols.extend([HCol(2.7, title="Team"), HCol(1.3, title="Tyre")])
    cols.append(HCol(1.3, Align.RIGHT, "Gap" if to_leader else "Interval"))
    rows = []
    first = index * BOARD_ROWS
    for car in now.cars[first : first + BOARD_ROWS]:
        gap, _ = _gap_text(car, to_leader=to_leader, started=started)
        row: list[Cell] = [str(car.position), HCell(car.code, "strong")]
        if not m.tall:
            row.extend([car.team, car.compound])
        row.append(gap or "--")
        rows.append(row)
    _table(canvas, style, body, cols, rows)


def _table(
    canvas: Canvas, style: Style, body: Rect, cols: list[HCol], rows: list[list[Cell]]
) -> None:
    if not rows:
        draw_page_notice(canvas, style, body, "No classification yet")
        return
    m = Metrics.of(canvas.width, canvas.height)
    height = (body.height - 2 * m.em) // len(rows)
    size = min(round(m.em * 1.3), int(height * 0.7))
    table(canvas, style, body, cols, rows, size=max(m.label_for(style), size), row_height=height)
