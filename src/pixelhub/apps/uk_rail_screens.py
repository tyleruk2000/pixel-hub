"""Drawing for the UK rail app: the departure board, one service's details, and the
National Rail disruption messages. Pure functions of a board and the time."""

from __future__ import annotations

from datetime import datetime

from pixelhub.providers.raildata import (
    Service,
    StationBoard,
    estimate_is_time,
    service_time,
    stations_text,
)
from pixelhub.sdk import RGB, Align, Canvas, Cell, Column, Rect, load_font
from pixelhub.sdk.screen import ALERT, CAUTION, FAINT, GOOD, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, draw_page_dots, draw_table

ROW, COMPACT_ROW = 9, 8


def expected(service: Service, *, compact: bool = False) -> tuple[str, RGB]:
    """The expected column: ON TIME green, a later time amber, CANCELLED red."""
    estimate = (service.estimate or "").strip()
    if service.cancelled or estimate.lower() == "cancelled":
        return ("CANX" if compact else "CANCELLED"), ALERT
    if estimate.lower() == "on time":
        return ("OK" if compact else "ON TIME"), GOOD
    if estimate_is_time(estimate):
        return estimate.upper(), CAUTION
    if estimate.lower() == "delayed":
        return ("DELAY" if compact else "DELAYED"), CAUTION
    if not estimate:
        return MISSING, FAINT
    return estimate.upper(), LABEL


def departure_time(service: Service, around: datetime) -> datetime | None:
    """When it actually goes: the estimate if it is a time, else the schedule."""
    estimate = (service.estimate or "").rstrip("*")
    if estimate_is_time(estimate):
        return service_time(estimate, around)
    return service_time(service.scheduled, around)


def late_minutes(service: Service, around: datetime) -> int:
    scheduled = service_time(service.scheduled, around)
    actual = departure_time(service, around)
    if scheduled is None or actual is None:
        return 0
    return max(0, round((actual - scheduled).total_seconds() / 60))


def platform_text(service: Service) -> str | None:
    if service.kind == "bus":
        return "BUS"
    return service.platform


def board_rows(services: list[Service], *, compact: bool) -> list[list[str | Cell | None]]:
    rows: list[list[str | Cell | None]] = []
    for s in services:
        text, color = expected(s, compact=compact)
        if compact:  # no room for two times: when it actually goes, coloured by status
            shown = text if estimate_is_time(text) else s.scheduled
            rows.append([Cell(shown, color), s.place.upper()])
            continue
        row: list[str | Cell | None] = [s.scheduled, s.place.upper()]
        row += [platform_text(s), Cell(text, color)]
        rows.append(row)
    return rows


def board_columns(*, compact: bool) -> list[Column]:
    if compact:
        return [Column(20), Column(0)]
    return [Column(20), Column(0), Column(12, Align.RIGHT), Column(36, Align.RIGHT)]


def draw_board(
    canvas: Canvas,
    body: Rect,
    services: list[Service],
    *,
    compact: bool,
    page: int,
) -> int:
    font = load_font("4x6")
    return draw_table(
        canvas,
        body,
        board_columns(compact=compact),
        board_rows(services, compact=compact),
        font=font,
        row_height=COMPACT_ROW if compact else ROW,
        page=page,
        gap=1 if compact else 2,
    )


def detail_lines(service: Service, *, operator: bool) -> list[tuple[str, str | None, RGB]]:
    """Label, value, colour rows for the service detail page."""
    text, color = expected(service)
    rows: list[tuple[str, str | None, RGB]] = [
        ("EXP", text, color),
        ("PLAT", platform_text(service), TEXT),
    ]
    if operator:
        rows.append(("BY", (service.operator or "").upper() or None, TEXT))
    rows.append(("COACH", str(service.coaches) if service.coaches else None, TEXT))
    return rows


def draw_detail(
    canvas: Canvas, body: Rect, service: Service, *, operator: bool, compact: bool
) -> None:
    big = load_font("5x8")
    small = load_font("4x6")
    head = f"{service.scheduled or MISSING} {service.place.upper()}"
    canvas.text(body.x, body.y, fit_text(head, big, body.width), big, TEXT)
    y = body.y + big.line_height + 1
    if service.via and not compact:
        canvas.text(body.x, y, fit_text(service.via.upper(), small, body.width), small, LABEL)
        y += small.line_height + 1
    lines = detail_lines(service, operator=operator)
    if compact:
        lines = lines[:2]
    label_w = small.text_width("COACH") + 3
    for label, value, color in lines:
        if y + small.line_height > body.bottom:
            break
        canvas.text(body.x, y, label, small, LABEL)
        shown = fit_text(value or MISSING, small, body.width - label_w)
        canvas.text(body.x + label_w, y, shown, small, color if value else FAINT)
        y += small.line_height + 1


def wrap(text: str, font_width: int, width: int) -> list[str]:
    """Greedy word wrap for a monospaced font; long words are cut."""
    per_line = max(1, width // font_width)
    lines: list[str] = []
    line = ""
    for whole in text.split():
        word = whole[:per_line]
        candidate = f"{line} {word}".strip()
        if len(candidate) <= per_line:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def draw_message(canvas: Canvas, body: Rect, text: str, page: int) -> int:
    """One NRCC message, word-wrapped and paged; returns the number of pages."""
    font = load_font("4x6")
    step = font.line_height + 1
    per_page = max(1, body.height // step)
    lines = wrap(text.upper(), font.text_width("M"), body.width - 4)
    pages = max(1, -(-len(lines) // per_page))
    page %= pages
    for i, line in enumerate(lines[page * per_page : (page + 1) * per_page]):
        canvas.text(
            body.x, body.y + i * step, line, font, CAUTION if i == 0 and page == 0 else TEXT
        )
    if pages > 1:
        draw_page_dots(canvas, body.right - 1, body.y, pages, page)
    return pages


def board_title(board: StationBoard) -> str:
    name = board.name.upper()
    return name.removeprefix("LONDON ") if len(name) > 16 else name  # noqa: PLR2004


def disrupted(service: Service, around: datetime, threshold: int) -> str | None:
    """``cancelled`` or ``delayed`` (by at least ``threshold`` minutes), else None."""
    if service.cancelled or (service.estimate or "").lower() == "cancelled":
        return "cancelled"
    late = late_minutes(service, around)
    if late >= threshold or (service.estimate or "").lower() == "delayed":
        return "delayed"
    return None


def footer_calling(service: Service | None, *, operator: bool) -> str:
    """The footer ticker for the next service: who runs it and where it calls."""
    if service is None:
        return ""
    by = f"{service.operator}: " if operator and service.operator else ""
    if not service.calling_at:
        return f"{by}{service.scheduled or ''} TO {service.place}".upper()
    return f"{by}CALLING AT {stations_text(service.calling_at)}".upper()
