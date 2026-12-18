"""Native colour instruments and a monochrome route overview for e-paper."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.flightsim.model import ete_text, heading_text, number, source_name
from pixelhub.apps.flightsim.readings import radios, systems
from pixelhub.apps.flightsim.route_map import FLIGHT_CYAN, draw_map
from pixelhub.render import Align
from pixelhub.sdk.data import DataState
from pixelhub.sdk.hires import Metrics, cap, draw_fitted, draw_text, style_for
from pixelhub.sdk.page import draw_page, draw_page_notice
from pixelhub.sdk.panels import grid, panel, stack, value_tile
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from pixelhub.apps.flightsim.config import Page
    from pixelhub.apps.flightsim.model import Landing, View
    from pixelhub.apps.flightsim.readings import Reading
    from pixelhub.render import Canvas
    from pixelhub.sdk import RenderContext
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.screen import Rect

TITLES = {
    "pfd": "Flight instruments",
    "progress": "Flight progress",
    "map": "Flight route",
    "systems": "Aircraft systems",
    "radios": "Radio stack",
}


def draw(canvas: Canvas, ctx: RenderContext, view: View, page: Page, card: Landing | None) -> None:
    style = style_for(ctx)
    m = Metrics.of(canvas.width, canvas.height)
    if style.eink:
        page, card = "map", None
    elif view.phase == "PLAN" and page == "pfd":
        page = "progress"
    body = draw_page(
        canvas,
        ctx,
        style,
        title="Landing" if card else TITLES[page],
        context=" · ".join(part for part in (view.callsign, view.phase) if part),
        footer=source_name(view) + (" · Natural Earth" if page == "map" and not card else ""),
        data=view.freshness,
        updated=view.fetched_at,
        status=style.signal(FLIGHT_CYAN),
    )
    if card:
        _landing(canvas, style, body, m, card)
    elif view.source is None and view.plan is None:
        message = (
            "Flight signal lost"
            if view.freshness.state == DataState.STALE
            else "Waiting for flight"
        )
        draw_page_notice(canvas, style, body, message, ("Start the PixelHub Sim Bridge.",))
    elif page == "pfd":
        _pfd(canvas, style, body, m, view)
    elif page == "map":
        _map(canvas, style, body, m, view)
    elif page == "progress":
        _progress(canvas, style, body, m, view)
    else:
        readings = systems(view) if page == "systems" else radios(view)
        _tiles(canvas, style, body, m, readings, columns=2 if m.tall else 3)


def _landing(canvas: Canvas, style: Style, body: Rect, m: Metrics, card: Landing) -> None:
    scene, readings = stack(body, [1.0, 1.25], gap=m.gap, vertical=m.tall)
    _runway(canvas, style, panel(canvas, style, scene))
    vertical, load = readings.rows(2, gap=m.gap)
    value_tile(
        canvas,
        style,
        vertical,
        "TOUCHDOWN RATE",
        number(card.fpm),
        unit="FPM",
        color=style.signal(FLIGHT_CYAN),
    )
    value_tile(
        canvas,
        style,
        load,
        "PEAK LOAD",
        f"{card.peak_g:.2f}" if card.peak_g is not None else None,
        unit="g",
    )


def _runway(canvas: Canvas, style: Style, rect: Rect) -> None:
    """A fixed pictogram, independent of airframe, runway or recorded attitude."""
    cx = rect.x + rect.width / 2
    scale = min(rect.width, rect.height) / 100
    horizon = rect.y + rect.height / 2 + 3 * scale
    cyan = style.signal(FLIGHT_CYAN)

    def p(x: float, y: float) -> tuple[float, float]:
        return cx + x * scale, horizon + y * scale

    with Pen(canvas, style, rect) as pen:
        pen.line([p(-46, 0), p(46, 0)], style.border, scale * 0.5)
        pen.polygon(
            [p(-6, 0), p(6, 0), p(35, 37), p(-35, 37)],
            fill=style.border,
        )
        for side in (-1, 1):
            pen.line([p(side * 6, 0), p(side * 35, 37)], style.muted, 0.6 * scale)
            for y in (2, 5, 10, 17, 26, 37):
                pen.dot(*p(side * (8 + y * 0.9), y), scale * (0.35 + y / 50), cyan)
            for x in (12, 16, 20, 24):
                pen.line([p(side * x * 0.76, 25), p(side * x, 33)], style.text, scale * 1.6)
        for y, length in ((3, 1.5), (7, 3), (14, 5), (24, 9)):
            pen.line([p(0, y), p(0, y + length)], style.text, scale * 0.8)

        # Rear view with swept wings, paired engines and extended main gear.
        for side in (-1, 1):
            pen.polygon(
                [p(0, -15), p(side * 39, -21), p(side * 41, -24), p(side * 40, -19), p(0, -11)],
                fill=style.text,
            )
            pen.circle(*p(side * 17, -12.7), 3.7 * scale, outline=style.text, width=scale)
            pen.line([p(side * 7, -13), p(side * 7, -5)], style.muted, scale)
            pen.line([p(side * 7, -6), p(side * 7, -3)], style.text, scale * 2.5)
            pen.line([p(0, -22), p(side * 13, -24)], style.text, scale * 1.5)
        pen.polygon([p(-2, -18), p(-0.6, -35), p(0.6, -35), p(2, -18)], fill=cyan)
        pen.circle(*p(0, -15), scale * 6, fill=style.panel, outline=style.text, width=scale * 1.5)


def _pfd(canvas: Canvas, style: Style, body: Rect, m: Metrics, view: View) -> None:
    tape, tiles = stack(body, [1.0, 3.0], gap=m.gap)
    _tape(canvas, style, tape, m, view.heading)
    t = view.telemetry
    data = (
        ("INDICATED AIRSPEED", number(t.ias_kt if t else None), "KT"),
        (
            "INDICATED ALTITUDE" if t and t.indicated_altitude_ft is not None else "ALTITUDE MSL",
            number(view.altitude),
            "FT",
        ),
        ("GROUND SPEED", number(view.gs), "KT"),
        ("VERTICAL SPEED", number(t.vs_fpm if t else None, signed=True), "FPM"),
    )
    _tiles(canvas, style, tiles, m, data, columns=2)


def _tape(canvas: Canvas, style: Style, rect: Rect, m: Metrics, heading: float | None) -> None:
    cx = rect.x + rect.width // 2
    baseline = rect.y + rect.height * 0.62
    readout = style.signal(FLIGHT_CYAN)
    canvas.rect(rect.x, rect.y, rect.width, rect.height, style.panel, filled=True)
    canvas.hline(rect.x + m.gap, round(baseline), rect.width - 2 * m.gap, style.border)
    if heading is not None:
        for i in range(-35, 36, 5):
            x = round(cx + (i - heading % 5) * rect.width / 85)
            h = m.gap if i % 10 == 0 else m.gap // 2
            canvas.vline(x, round(baseline) - h, h, style.muted)
            if i % 10 == 0:
                angle = round(heading - heading % 5 + i) % 360
                draw_text(
                    canvas,
                    style,
                    x,
                    round(baseline) + m.small + 1,
                    f"{angle:03d}",
                    size=m.small,
                    color=style.muted,
                    align=Align.CENTER,
                )
    box_w = 5 * m.em
    with Pen(canvas, style, rect) as pen:
        pen.rect(
            type(rect)(round(cx - box_w / 2), rect.y + 3, box_w, rect.height - 7),
            fill=style.background,
            outline=readout,
        )
    draw_text(
        canvas,
        style,
        cx,
        round(baseline) + 3,
        heading_text(heading),
        size=round(m.em * 1.6),
        weight="semibold",
        color=readout,
        align=Align.CENTER,
    )
    draw_text(
        canvas,
        style,
        cx,
        rect.bottom - 9,
        "HEADING MAG" if heading is not None else "HEADING",
        size=m.small,
        color=style.muted,
        align=Align.CENTER,
    )


def _progress(canvas: Canvas, style: Style, body: Rect, m: Metrics, view: View) -> None:
    p = view.progress
    header, tiles = stack(body, [1.0, 3.0], gap=m.gap)
    _route_heading(canvas, style, header, m, view)
    data = (
        ("DISTANCE FLOWN", number(p.flown_nm), "NM"),
        ("DISTANCE LEFT · EST", number(p.remaining_nm), "NM"),
        ("ETE · EST" if p.ete_source == "estimate" else "ETE", ete_text(p), ""),
        ("NEXT WAYPOINT", p.next_waypoint or "--", ""),
    )
    _tiles(canvas, style, tiles, m, data, columns=2)


def _route_heading(canvas: Canvas, style: Style, rect: Rect, m: Metrics, view: View) -> int:
    p = view.progress
    size = min(m.em * 2, max(m.em, rect.height // 2))
    baseline = rect.y + cap(size) + m.gap
    draw_fitted(
        canvas,
        style,
        rect.x,
        baseline,
        f"{p.origin or '--'} → {p.destination or '--'}",
        width=rect.width,
        size=size,
        weight="semibold",
    )
    return baseline


def _map(canvas: Canvas, style: Style, body: Rect, m: Metrics, view: View) -> None:
    map_rect, facts = stack(body, [3.0, 2.0], gap=m.gap, vertical=m.tall)
    draw_map(canvas, style, map_rect, view)
    p = view.progress
    y = _route_heading(canvas, style, facts, m, view) + m.gap
    label = m.label_for(style)
    facts_list = (
        (f"ETE  {ete_text(p)}" + ("  EST" if p.ete_source == "estimate" else "")),
        f"Remaining  {number(p.remaining_nm)} NM" + ("  EST" if p.remaining_nm is not None else ""),
        f"Next  {p.next_waypoint or '--'}",
    )
    for line in facts_list:
        y += label + max(2, m.gap // 2)
        if y >= facts.bottom:
            break
        draw_fitted(
            canvas, style, facts.x, y, line, width=facts.width, size=label, color=style.muted
        )


def _tiles(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    m: Metrics,
    readings: tuple[Reading, ...],
    *,
    columns: int,
) -> None:
    cells = grid(rect, columns, (len(readings) + columns - 1) // columns, gap=m.gap)
    for cell, (label, value, unit) in zip(cells, readings, strict=False):
        value_tile(canvas, style, cell, label, value, unit=unit)
