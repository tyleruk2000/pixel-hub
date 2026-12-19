"""Stop-local departures on LED matrices, e-paper and colour panels."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from pixelhub.render import Align, load_font
from pixelhub.sdk import DataState, RenderProfile
from pixelhub.sdk.hires import Metrics, cap, draw_fitted, style_for, width_of
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import HCell, HCol, table
from pixelhub.sdk.screen import (
    ALERT,
    BAND,
    CAUTION,
    LABEL,
    TEXT,
    draw_data_notice,
    draw_frame,
    draw_notice,
    fit_text,
    frame_layout,
)

if TYPE_CHECKING:
    from pixelhub.providers.gtfs import Board, Departure
    from pixelhub.render import Canvas
    from pixelhub.sdk import Freshness, RenderContext
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.screen import Rect

ROW_MIN_WIDTH = 92


def _display_time(trip: Departure, zone: ZoneInfo) -> str:
    """Only a prediction is a usable time, even if a cancelled trip carries a timestamp."""
    if trip.status in {"cancelled", "skipped"}:
        return trip.status.capitalize()
    if trip.status == "estimated" and trip.when is not None:
        return f"EST {trip.when.astimezone(zone):%H:%M}"
    return "--"


def render(
    canvas: Canvas,
    ctx: RenderContext,
    board: Board | None,
    data: Freshness,
    attribution: str,
    *,
    configured: bool,
) -> None:
    """Keep departure times and the update stamp in the same stop-local time zone."""
    if ctx.profile == RenderProfile.MATRIX:
        body = _frame(canvas, ctx, board, attribution, data)
        if not configured:
            draw_notice(canvas, body, "OPEN APPS", ["FEED + STOP ID"])
        elif draw_data_notice(canvas, body, data):
            return
        elif data.state == DataState.STALE:
            draw_notice(canvas, body, "STALE", ["NO FRESH TIMES"], color=CAUTION)
        elif not board or not board.departures:
            draw_notice(canvas, body, "NO DEPARTURES")
        else:
            _matrix(canvas, body, board)
        return

    _native(canvas, ctx, board, data, attribution, configured=configured)
    apply_burn_in_shift(canvas, ctx)


def _native(
    canvas: Canvas,
    ctx: RenderContext,
    board: Board | None,
    data: Freshness,
    attribution: str,
    *,
    configured: bool,
) -> None:
    style = style_for(ctx)
    if board:
        prefs = replace(ctx.preferences, timezone=ZoneInfo(board.timezone), hour_format=24)
        ctx = replace(ctx, preferences=prefs)
    stamp = board.as_of if board else None
    # The shared footer defaults to the render clock on computed pages.
    footer_data = replace(data, state=DataState.WAITING) if data.has_data and not stamp else data
    footer = "Local time" if Metrics.of(canvas.width, canvas.height).tall else "Departures"
    body = draw_page(
        canvas,
        ctx,
        style,
        title=board.stop if board else "Departures",
        context=attribution,
        footer=footer if data.state == DataState.OK and board else "",
        data=footer_data,
        updated=stamp,
    )
    if not configured:
        draw_page_notice(canvas, style, body, "Set stop ID", ["Choose a feed and stop ID in Apps."])
    elif draw_page_data_notice(canvas, style, body, data):
        return
    elif data.state == DataState.STALE:
        draw_page_notice(canvas, style, body, "Stale feed", ["No fresh departure times"])
    elif not board or not board.departures:
        draw_page_notice(canvas, style, body, "No departures")
    elif body.height > body.width:
        _portrait(canvas, style, body, board)
    else:
        _landscape(canvas, style, body, board)


def _frame(
    canvas: Canvas, ctx: RenderContext, board: Board | None, credit: str, data: Freshness
) -> Rect:
    layout = frame_layout(canvas.width, canvas.height)
    font = load_font("4x6")
    title = board.stop.upper() if board else "GTFS"
    if layout.compact and credit:
        # The compact status badge can replace the context. Keep the source in the title.
        title, credit = credit, title
    elif credit:
        title = fit_text(title, font, layout.body.width - font.text_width(credit) - 4)
    return draw_frame(
        canvas, ctx, title=title, context=credit, footer="DEPARTURES   LOCAL TIME", data=data
    )


def _matrix(canvas: Canvas, body: Rect, board: Board) -> None:
    narrow = body.width < ROW_MIN_WIDTH
    font = load_font("4x6" if narrow else "5x8")
    count = max(1, body.height // (12 if narrow else 9))
    trips = board.departures[:count]
    zone = ZoneInfo(board.timezone)
    route_width = min(body.width // 4, max(font.text_width(t.route.upper()) for t in trips))
    for i, (row, trip) in enumerate(zip(body.rows(count), trips, strict=False)):
        if i % 2:
            canvas.rect(0, row.y, canvas.width, row.height, BAND, filled=True)
        status = _display_time(trip, zone).upper()
        ink = (
            ALERT
            if trip.status in {"cancelled", "skipped"}
            else LABEL
            if status == "--"
            else CAUTION
        )
        y = row.y if narrow else row.y + (row.height - font.line_height) // 2
        right = row.right - font.text_width(status) - 2
        width = right - row.x if narrow else route_width
        canvas.text(row.x, y, fit_text(trip.route.upper(), font, width), font, TEXT)
        canvas.text(row.right, y, status, font, ink, align=Align.RIGHT)
        x = row.x if narrow else row.x + route_width + 4
        destination = fit_text(trip.headsign.upper(), font, (row.right if narrow else right) - x)
        canvas.text(
            x, y + font.line_height if narrow else y, destination, font, LABEL if narrow else TEXT
        )


def _landscape(canvas: Canvas, style: Style, body: Rect, board: Board) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    zone = ZoneInfo(board.timezone)
    label = m.label_for(style)
    pad = max(4, m.gap // 2)
    available = body.height - cap(label) - pad - pad // 2
    size = max(label, min(round(m.em * 1.55), available // 8))
    height = min(round(size * 2.3), available // max(1, min(len(board.departures), 5)))
    height = max(round(size * 1.5), height)
    columns = (
        HCol(max(4 * label, body.width // 6), title="Route"),
        HCol(1.0, title="To"),
        HCol(width_of("Cancelled", size, "semibold") + m.gap, Align.RIGHT, "Departure"),
    )
    rows = []
    for trip in board.departures:
        disrupted = trip.status in {"cancelled", "skipped"}
        status = _display_time(trip, zone)
        rows.append(
            [
                HCell(trip.route, "strong"),
                HCell(trip.headsign, "struck" if disrupted else "normal"),
                HCell(status, "inverse" if disrupted else "muted" if status == "--" else "caution"),
            ]
        )
    table(
        canvas,
        style,
        body,
        columns,
        rows,
        size=size,
        row_height=height,
        weights=("semibold", "regular", "semibold"),
    )


def _portrait(canvas: Canvas, style: Style, body: Rect, board: Board) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    zone = ZoneInfo(board.timezone)
    count = min(max(3, len(board.departures)), 6, max(1, body.height // (4 * m.em)))
    for i, (row, trip) in enumerate(zip(body.rows(count), board.departures, strict=False)):
        if i:
            canvas.hline(row.x, row.y, row.width, style.border)
        status = _display_time(trip, zone)
        disrupted = trip.status in {"cancelled", "skipped"}
        tone = style.alert if disrupted else style.muted if status == "--" else style.caution
        size = max(m.label_for(style), min(round(m.em * 1.7), row.height // 3))
        baseline = row.y + row.height // 3 + cap(size) // 2
        room = row.width * 2 // 3
        draw_fitted(
            canvas,
            style,
            row.x,
            baseline,
            trip.route,
            width=row.width - room - m.gap,
            size=size,
            weight="semibold",
        )
        draw_fitted(
            canvas,
            style,
            row.right,
            baseline,
            status,
            width=room,
            size=size,
            weight="semibold",
            color=tone,
            align=Align.RIGHT,
        )
        draw_fitted(
            canvas,
            style,
            row.x,
            baseline + min(size + m.gap, row.height // 3),
            trip.headsign,
            size=max(m.label_for(style), round(size * 0.8)),
            width=row.width,
            color=style.muted,
        )
