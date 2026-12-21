"""The UK rail app's native layout for e-paper and colour screens: a full station board.

The departures (or arrivals) as a table with time, destination (and ``via``),
platform and expected time; the next service in detail with its calling points as
a line diagram; and the National Rail disruption message when there is one.
Delays are amber on screens and bold on paper; cancellations are red on screens
and an inverse block with the destination struck through on paper.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.uk_rail_screens import board_title, disrupted, late_minutes, platform_text
from pixelhub.providers.raildata import UK, Service, StationBoard, estimate_is_time
from pixelhub.render import Align
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_label, draw_text, wrap
from pixelhub.sdk.page import section_label
from pixelhub.sdk.panels import HCell, HCol, panel, stack, table
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.render import Canvas
    from pixelhub.render.typeface import Weight
    from pixelhub.sdk.panels import Cell

ATTRIBUTION_LINE = "Powered by National Rail Enquiries"


def title_case(name: str) -> str:
    return name.title() if name.isupper() else name


def expected_cell(s: Service) -> HCell:
    """``On time``, ``14:12`` (late), ``Delayed`` or ``Cancelled``, with its emphasis."""
    estimate = (s.estimate or "").strip()
    if s.cancelled or estimate.lower() == "cancelled":
        return HCell("Cancelled", "inverse")
    if estimate.lower() == "on time":
        return HCell("On time", "good")
    if estimate_is_time(estimate):
        return HCell(estimate.rstrip("*"), "caution")
    if estimate.lower() == "delayed":
        return HCell("Delayed", "caution")
    return HCell(estimate or None, "muted")


def board_rows(services: list[Service], now: datetime, *, platforms: bool) -> list[list[Cell]]:
    rows: list[list[Cell]] = []
    for s in services:
        cancelled = disrupted(s, now, 10_000) == "cancelled"
        place = title_case(s.place)
        row: list[Cell] = [
            HCell(s.scheduled, "struck" if cancelled else "strong"),
            HCell(place, "struck" if cancelled else "normal"),
        ]
        if platforms:
            row.append(platform_text(s) or "")
        row.append(expected_cell(s))
        rows.append(row)
    return rows


def draw_board(
    canvas: Canvas,
    style: Style,
    body: Rect,
    board: StationBoard,
    *,
    services: list[Service],
    now: datetime,
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    message = board.messages[0] if board.messages else None
    if not services:
        size = round(m.em * 1.4)
        to = f"to {board.filter_name}" if board.filter_name else "in the next two hours"
        draw_text(
            canvas,
            style,
            body.x,
            body.y + cap(size) + m.gap,
            "No trains",
            size=size,
            weight="semibold",
        )
        draw_text(
            canvas,
            style,
            body.x,
            body.y + cap(size) + 2 * m.gap + cap(m.em) + m.gap,
            to,
            size=m.em,
            color=style.muted,
        )
        if message:
            _message(
                canvas,
                style,
                Rect(body.x, body.bottom - body.height // 2, body.width, body.height // 2),
                message,
            )
        return
    msg_h = 0
    if message:
        lines = 2 if m.tall or m.wide else 3
        msg_h = (
            (cap(m.label_for(style)) + m.gap) * lines
            + m.gap * 2
            + (cap(m.small) + m.gap if not style.eink else 0)
        )
    if m.tall:
        nxt, rest = stack(body, [1.0, 1.0], gap=m.gap * 2)
        board_rect, msg_rect = stack(rest, [1.0, msg_h], gap=m.gap) if message else (rest, None)
    else:
        left, nxt = stack(body, [0.6, 0.4], gap=m.gap * 2, vertical=False)
        board_rect, msg_rect = stack(left, [1.0, msg_h], gap=m.gap) if message else (left, None)
    _table(canvas, style, board_rect, board, services=services, now=now)
    inner = (
        panel(canvas, style, nxt, title="Next train")
        if not style.eink
        else _paper_section(canvas, style, nxt, "Next train")
    )
    _next(canvas, style, inner, services[0], now)
    if msg_rect is not None and message:
        _message(canvas, style, msg_rect, message)


def _paper_section(canvas: Canvas, style: Style, rect: Rect, title: str) -> Rect:
    y = section_label(canvas, style, rect.x, rect.y, title, width=rect.width)
    return Rect(rect.x, y, rect.width, rect.bottom - y)


def _table(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    board: StationBoard,
    *,
    services: list[Service],
    now: datetime,
) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else round(m.em * 0.9)
    size = max(size, min(m.em, round(rect.height / 9)))
    size = max(m.label_for(style), min(size, int(rect.width * 0.6 / 10.7)))  # room for "To"
    columns = [
        HCol(round(size * 3.1), title="Time"),
        HCol(1.0, title="To" if board.kind == "departures" else "From"),
    ]
    if board.platforms:
        columns.append(HCol(round(size * 2.4), Align.CENTER, "Plat"))
    columns.append(HCol(round(size * 5.2), Align.RIGHT, "Expected"))
    table(
        canvas,
        style,
        rect,
        columns,
        board_rows(services, now, platforms=board.platforms),
        size=size,
    )


def _next(canvas: Canvas, style: Style, rect: Rect, s: Service, now: datetime) -> None:
    """The next service: time and destination large, platform, status, calling points."""
    m = Metrics.of(canvas.width, canvas.height)
    big = round(m.em * 1.5)
    y = rect.y + cap(big)
    plat = platform_text(s)
    plat_w = 0
    if plat:
        label = m.label_for(style) if style.eink else m.small
        plat_w = max(round(big * 1.6), round(m.em * 2.6))
        box = Rect(rect.right - plat_w, rect.y, plat_w, cap(big) + cap(label) + m.gap * 2)
        with Pen(canvas, style, box.inset(-1, -1)) as pen:
            pen.rect(box, fill=style.text if style.eink else style.accent, radius=3)
        draw_label(
            canvas,
            style,
            box.x + box.width // 2,
            box.y + cap(label) + m.gap // 2,
            "Plat",
            size=label,
            color=style.background,
            align=Align.CENTER,
        )
        draw_text(
            canvas,
            style,
            box.x + box.width // 2,
            box.bottom - m.gap // 2,
            plat,
            size=big,
            color=style.background,
            weight="semibold",
            align=Align.CENTER,
        )
    width = rect.width - plat_w - m.gap
    draw_fitted(
        canvas,
        style,
        rect.x,
        y,
        f"{s.scheduled or '--'} {title_case(s.place)}",
        width=width,
        size=big,
        weight="semibold",
    )
    y += m.gap + cap(m.em)
    expected = expected_cell(s)
    status = expected.text or "--"
    late = late_minutes(s, now)
    if expected.emphasis == "caution" and late:
        status = f"Expected {status}, {late} min late"
    elif expected.emphasis == "good":
        status = "On time"
    color = {"good": style.good, "caution": style.caution, "inverse": style.alert}.get(
        expected.emphasis, style.muted
    )
    weight: Weight = "semibold" if expected.emphasis != "good" else "regular"
    draw_fitted(
        canvas, style, rect.x, y, status, width=width, size=m.em, color=color, weight=weight
    )
    by = " · ".join(t for t in (s.operator, f"{s.coaches} coaches" if s.coaches else None) if t)
    if s.via:
        by = f"{s.via} · {by}" if by else s.via
    if by:
        y += m.gap + cap(m.label_for(style))
        draw_fitted(
            canvas, style, rect.x, y, by, width=width, size=m.label_for(style), color=style.muted
        )
    reason = s.cancel_reason or s.delay_reason
    if reason:
        y += m.gap
        for line in wrap(reason, m.label_for(style), rect.width)[:2]:
            y += cap(m.label_for(style)) + m.gap // 2
            draw_text(
                canvas,
                style,
                rect.x,
                y,
                line,
                size=m.label_for(style),
                color=style.caution if not style.eink else style.text,
            )
    y = max(y, rect.y + cap(big) + cap(m.label_for(style)) * 2 + m.gap * 3) + m.gap * 2
    _calling(canvas, style, Rect(rect.x, y, rect.width, rect.bottom - y), s)


def _calling(canvas: Canvas, style: Style, rect: Rect, s: Service) -> None:
    """Calling points as a line diagram: a dot per stop, the time at the right."""
    m = Metrics.of(canvas.width, canvas.height)
    points = s.calling_at
    if not points or rect.height < m.em * 2:
        return
    size = m.label_for(style) if style.eink else round(m.em * 0.85)
    step = cap(size) + m.gap
    rows = rect.height // step
    if len(points) > rows < 3:  # noqa: PLR2004 - no room for first, "+n more" and last
        return
    keep = len(points) if len(points) <= rows else rows - 2
    shown = list(points) if len(points) <= rows else [*points[:keep], points[-1]]
    hidden = len(points) - len(shown)
    x_line = rect.x + size // 2
    y0 = rect.y + cap(size) + 2
    ys = [
        y0 + i * step + (step if hidden and i == len(shown) - 1 else 0) for i in range(len(shown))
    ]
    with Pen(canvas, style, Rect(rect.x, rect.y, size + 4, rect.height)) as pen:
        top, bottom = ys[0] - cap(size) // 2, ys[-1] - cap(size) // 2
        pen.line(
            [(x_line, top), (x_line, bottom)], style.muted if not style.eink else style.text, 2
        )
        for i, (p, yy) in enumerate(zip(shown, ys, strict=True)):
            last = i == len(shown) - 1
            fill = style.text if last else style.panel if not style.eink else style.background
            pen.circle(
                x_line, yy - cap(size) / 2, size * 0.28, fill=fill, outline=style.text, width=1.5
            )
            del p
    for p, yy in zip(shown, ys, strict=True):
        cancelled = p.cancelled
        name = title_case(p.name)
        time = p.estimate if p.estimate and estimate_is_time(p.estimate) else p.scheduled
        color = style.faint if cancelled and not style.eink else style.text
        right = draw_text(
            canvas,
            style,
            rect.right,
            yy,
            time or "",
            size=size,
            color=style.muted,
            align=Align.RIGHT,
        )
        draw_fitted(
            canvas,
            style,
            x_line + size,
            yy,
            name,
            width=rect.width - size * 2 - right,
            size=size,
            color=color,
        )
    if hidden:
        more = f"+{hidden} more stops"
        draw_text(
            canvas, style, x_line + size, ys[keep - 1] + step, more, size=size, color=style.muted
        )


def _message(canvas: Canvas, style: Style, rect: Rect, text: str) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    inner = panel(canvas, style, rect, title="Notice") if not style.eink else rect
    size = m.label_for(style)
    if style.eink:
        canvas.rect(inner.x, inner.y, inner.width, 2, style.text, filled=True)
        inner = Rect(inner.x, inner.y + m.gap, inner.width, inner.height - m.gap)
    lines = wrap(" ".join(text.split()), size, inner.width)
    room = max(1, inner.height // (cap(size) + m.gap))
    if len(lines) > room:
        lines = [*lines[: room - 1], lines[room - 1].rstrip(".,") + " …"]
    y = inner.y
    for line in lines[:room]:
        y += cap(size) + (m.gap if y > inner.y else 0)
        draw_text(
            canvas,
            style,
            inner.x,
            y,
            line,
            size=size,
            color=style.caution if not style.eink else style.text,
        )


def page_title(board: StationBoard) -> str:
    return title_case(board_title(board)) if board.name.isupper() else board.name


def clock(now: datetime) -> str:
    return now.astimezone(UK).strftime("%H:%M")
