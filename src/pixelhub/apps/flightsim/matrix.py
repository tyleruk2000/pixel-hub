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
    from pixelhub.render import BitmapFont, Canvas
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
PFD_COLUMNS = 2
COMPACT_LABEL_WIDTH = 27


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
        if compact:
            # Three full rows fit complete radio channels (including the decimal)
            # or the autopilot, fuel and flow. The larger panel shows the full set.
            readings = readings[:3] if page == "systems" else (*readings[:2], readings[-1])
        _readings(canvas, body, readings, compact=compact, columns=1 if compact else 3)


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
        columns=PFD_COLUMNS,
    )


def _progress(canvas: Canvas, body: Rect, view: View, *, compact: bool) -> None:
    p = view.progress
    route = f"{p.origin or '--'} > {p.destination or '--'}"
    top_y = body.y + (0 if compact else 2)
    font = MEDIUM if compact else load_font("7x13B")
    if font.text_width(route) > body.width:
        font = SMALL
    canvas.text(body.x, top_y, route, font, FLIGHT_CYAN)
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
    columns: int,
) -> None:
    rows = (len(readings) + columns - 1) // columns
    # PFD airspeeds need less space than a five-digit altitude or signed climb rate.
    widths = (
        [COMPACT_LABEL_WIDTH, 0]
        if compact and columns == PFD_COLUMNS
        else [body.width // columns] * columns
    )
    for row_i, row in enumerate(body.rows(rows)):
        for col_i, cell in enumerate(row.columns(widths)):
            index = row_i * columns + col_i
            if index >= len(readings):
                return
            label, value, unit = readings[index]
            if compact:
                _compact_reading(canvas, cell, label, value, unit if columns == 1 else "")
            else:
                if label == "PARK BRAKE" and SMALL.text_width(label) > cell.width - 2:
                    label = "PARK BRK"
                canvas.text(
                    cell.x + 1, cell.y, fit_text(label, SMALL, cell.width - 2), SMALL, LABEL
                )
                shown = _value(value, unit, MEDIUM, cell.width - 2)
                canvas.text(cell.x + 1, cell.y + 6, shown, MEDIUM, TEXT)


def _value(value: str, unit: str, font: BitmapFont, width: int) -> str:
    """Drop the unit before sacrificing the reading. Never truncate a number."""
    if unit and font.text_width(f"{value} {unit}") <= width:
        return f"{value} {unit}"
    return value if font.text_width(value) <= width else "--"


def _compact_reading(canvas: Canvas, cell: Rect, label: str, value: str, unit: str) -> None:
    label = {"AUTOPILOT": "AP", "COM1 STBY": "STBY"}.get(label, label)
    available = cell.width - SMALL.text_width(label) - 2
    font = MEDIUM if cell.height >= MEDIUM.line_height and cell.width > canvas.width // 2 else SMALL
    if label == "AP" and font.text_width(value) > available:
        value = "ON"  # Too many active modes to list safely.
    shown = _value(value, unit, font, available)
    canvas.text(cell.x, cell.y + (cell.height - SMALL.line_height) // 2, label, SMALL, LABEL)
    canvas.text(
        cell.right - 1,
        cell.y + (cell.height - font.line_height) // 2,
        shown,
        font,
        TEXT,
        align=Align.RIGHT,
    )
