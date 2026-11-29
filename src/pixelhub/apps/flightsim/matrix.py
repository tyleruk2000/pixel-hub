"""Compact flight instruments and route pages for both LED matrix sizes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.flightsim.model import ete_text, heading_text, number, source_name
from pixelhub.apps.flightsim.readings import radios, systems
from pixelhub.apps.flightsim.route_map import FLIGHT_CYAN, draw_map
from pixelhub.render import Align, load_font
from pixelhub.sdk import draw_frame, draw_notice
from pixelhub.sdk.data import DataState
from pixelhub.sdk.hires import Style
from pixelhub.sdk.screen import FAINT, LABEL, TEXT, Rect, fit_text, frame_layout

if TYPE_CHECKING:
    from pixelhub.apps.flightsim.config import Page
    from pixelhub.apps.flightsim.model import Landing, View
    from pixelhub.apps.flightsim.readings import Reading
    from pixelhub.render import Canvas
    from pixelhub.sdk import RenderContext

LABELS = {
    "pfd": "PFD",
    "progress": "PROGRESS",
    "map": "ROUTE MAP",
    "systems": "SYSTEMS",
    "radios": "RADIOS",
}
SMALL = load_font("4x6")
MEDIUM = load_font("5x8")


def draw(canvas: Canvas, ctx: RenderContext, view: View, page: Page, card: Landing | None) -> None:
    compact = frame_layout(canvas.width, canvas.height).compact
    if view.phase == "PLAN" and page == "pfd":
        page = "progress"
    title = "LANDING" if card else LABELS[page]
    if page == "pfd" and compact and card is None and view.source:
        title = f"PFD {view.phase}"
    body = draw_frame(
        canvas,
        ctx,
        title=title,
        context=view.callsign or source_name(view).upper(),
        footer=f"{view.phase}  {source_name(view).upper()}",
        rule=FLIGHT_CYAN,
        data=view.freshness,
    )
    if card is not None:
        rate = f"{number(card.fpm)} FPM"
        peak = [f"PEAK {card.peak_g:.2f} G"] if card.peak_g is not None else []
        draw_notice(canvas, body, rate, peak, color=FLIGHT_CYAN)
    elif view.source is None and view.plan is None:
        notice = "SIGNAL LOST" if view.freshness.state == DataState.STALE else "WAITING FOR FLIGHT"
        draw_notice(canvas, body, notice, ["START SIM BRIDGE"])
    elif page == "pfd":
        _pfd(canvas, body, view, compact=compact)
    elif page == "map":
        draw_map(canvas, Style.colour(), body, view, bitmap=True)
    elif page == "progress":
        _progress(canvas, body, view, compact=compact)
    else:
        readings = systems(view) if page == "systems" else radios(view)
        _readings(canvas, body, readings[:6] if compact else readings, compact=compact)


def _pfd(canvas: Canvas, body: Rect, view: View, *, compact: bool) -> None:
    cx = body.x + body.width // 2
    y = body.y + (0 if compact else 2)
    canvas.hline(body.x, y + 5, body.width, FAINT)
    if view.heading is not None:
        for delta in range(-30, 31, 5):
            x = cx + round((delta - view.heading % 5) * body.width / 70)
            canvas.vline(x, y + (0 if delta % 10 == 0 else 2), 6, LABEL)
    band = heading_text(view.heading)
    canvas.rect(cx - 12, y, 25, 9, (8, 27, 34), filled=True)
    canvas.text(cx, y + 1, band, MEDIUM, FLIGHT_CYAN, align=Align.CENTER)
    t = view.telemetry
    readings = (
        ("IAS", number(t.ias_kt if t else None), "KT"),
        (
            "ALT" if t and t.indicated_altitude_ft is not None else "MSL",
            number(view.altitude),
            "FT",
        ),
        ("GS", number(view.gs), "KT"),
        ("VS", number(t.vs_fpm if t else None, signed=True), "FPM"),
    )
    top = y + (10 if compact else 14)
    _readings(
        canvas,
        Rect(body.x, top, body.width, body.bottom - top),
        readings,
        compact=compact,
        columns=2,
    )


def _progress(canvas: Canvas, body: Rect, view: View, *, compact: bool) -> None:
    p = view.progress
    route = f"{p.origin or '--'} > {p.destination or '--'}"
    top_y = body.y + (0 if compact else 2)
    canvas.text(body.x, top_y, route, MEDIUM if compact else load_font("7x13B"), FLIGHT_CYAN)
    prefix = "EST" if p.ete_source == "estimate" else "ETE"
    if compact:
        canvas.text(
            body.x,
            body.y + 8,
            fit_text(f"NEXT {p.next_waypoint or '--'}", SMALL, body.width),
            SMALL,
            TEXT,
        )
        canvas.text(body.x, body.y + 16, f"{prefix} {ete_text(p)}", SMALL, TEXT)
        return
    top = body.y + 16
    items = (
        ("FLOWN", number(p.flown_nm), "NM"),
        ("LEFT EST", number(p.remaining_nm), "NM"),
        (prefix, ete_text(p), ""),
        ("NEXT", p.next_waypoint or "--", ""),
    )
    _readings(
        canvas, Rect(body.x, top, body.width, body.bottom - top), items, compact=False, columns=2
    )


def _readings(
    canvas: Canvas,
    body: Rect,
    readings: tuple[Reading, ...],
    *,
    compact: bool,
    columns: int = 3,
) -> None:
    if compact:
        columns = 2
    rows = (len(readings) + columns - 1) // columns
    for row_i, row in enumerate(body.rows(rows)):
        for col_i, cell in enumerate(row.columns([body.width // columns] * columns, gap=0)):
            index = row_i * columns + col_i
            if index >= len(readings):
                return
            label, value, unit = readings[index]
            if compact:
                label = {"AUTOPILOT": "AP", "ENGINES": "ENG", "COM1 STBY": "STBY"}.get(label, label)
                shown = fit_text(f"{label} {value}", SMALL, cell.width - 1)
                canvas.text(cell.x, cell.y + max(0, (cell.height - 6) // 2), shown, SMALL, TEXT)
            else:
                canvas.text(
                    cell.x + 1, cell.y, fit_text(label, SMALL, cell.width - 2), SMALL, LABEL
                )
                shown = fit_text(f"{value}{' ' + unit if unit else ''}", MEDIUM, cell.width - 2)
                canvas.text(cell.x + 1, cell.y + 6, shown, MEDIUM, TEXT)
