"""Replay and live screens: the leaderboard, the circuit with cars, takeover cards."""

from __future__ import annotations

import math

from pixelhub.apps.f1.palette import STATUS_RULE, STATUS_TEXT, TYRES, dim, team_colour
from pixelhub.apps.f1.race import Car, RaceMoment, TrackStatus, card_kind, format_gap
from pixelhub.apps.f1.season_screens import SECTOR_COLOURS, draw_circuit
from pixelhub.apps.f1.track import Outline
from pixelhub.providers.f1.recording import CarPositions, Message, Recording
from pixelhub.sdk import RGB, Align, Canvas, Rect, load_font
from pixelhub.sdk.screen import ALERT, BAND, CAUTION, FAINT, GOOD, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, draw_page_dots

BOARD_ROWS = 5
COMPACT_ROWS = 4
PIT: RGB = (90, 170, 255)


def board_pages(cars: int, *, top: bool, compact: bool) -> int:
    per = COMPACT_ROWS if compact else BOARD_ROWS
    return 1 if top else max(1, math.ceil(cars / per))


def board_page(n: int, pages: int) -> int:
    """The ``n``-th leaderboard page shown: the leaders every other time (0, 1, 0, 2 ...)."""
    if pages <= 1:
        return 0
    return 0 if n % 2 == 0 else 1 + (n // 2) % (pages - 1)


def _gap_text(car: Car, *, to_leader: bool, started: bool) -> tuple[str, RGB]:
    if not started:
        return "", LABEL
    if car.in_pit:
        return "PIT", PIT
    if car.position == 1:
        return "LEAD", LABEL
    text = format_gap(car.gap if to_leader else car.interval)
    return (MISSING, FAINT) if text is None else (text, TEXT)


def _arrow(canvas: Canvas, x: int, y: int, change: int) -> None:
    """A 5x3 triangle (green up, red down) and the number of places."""
    if change == 0:
        canvas.hline(x + 1, y + 2, 3, FAINT)
        return
    color = GOOD if change > 0 else ALERT
    rows = ((2, 1), (1, 3), (0, 5)) if change > 0 else ((0, 5), (1, 3), (2, 1))
    for dy, (dx, width) in enumerate(rows):
        canvas.hline(x + dx, y + 1 + dy, width, color)
    canvas.text(x + 7, y, str(min(abs(change), 9)), load_font("4x6"), color)


def draw_board(
    canvas: Canvas,
    body: Rect,
    moment: RaceMoment,
    page: int,
    *,
    to_leader: bool,
    top: bool,
    started: bool,
) -> None:
    """Five rows a page: position, team bar, code, change, gap, tyre and age."""
    font, tiny = load_font("5x8"), load_font("4x6")
    pages = board_pages(len(moment.cars), top=top, compact=False)
    page %= pages
    right = body.right - (4 if pages > 1 else 1)
    for i, car in enumerate(moment.cars[page * BOARD_ROWS : (page + 1) * BOARD_ROWS]):
        y = body.y + i * 9
        if i % 2 == 1:
            canvas.rect(body.x, y, right - body.x + 1, 9, BAND, filled=True)
        canvas.text(body.x + 10, y + 1, str(car.position), font, LABEL, align=Align.RIGHT)
        canvas.rect(body.x + 13, y + 1, 2, 7, team_colour(colour=car.colour), filled=True)
        canvas.text(body.x + 18, y + 1, car.code, font, TEXT)
        if started:
            _arrow(canvas, body.x + 37, y + 2, car.change)
        gap, color = _gap_text(car, to_leader=to_leader, started=started)
        canvas.text(right - 25, y + 1, gap, font, color, align=Align.RIGHT)
        if car.compound in TYRES:
            letter, tyre = TYRES[car.compound]
            canvas.text(right - 20, y + 1, letter, font, tyre)
            age = MISSING if car.tyre_age is None else str(car.tyre_age)
            canvas.text(right, y + 2, age, tiny, LABEL, align=Align.RIGHT)
    if pages > 1:
        draw_page_dots(canvas, body.right - 1, body.y + 1, pages, page)


def draw_compact_board(
    canvas: Canvas, body: Rect, moment: RaceMoment, page: int, *, to_leader: bool, started: bool
) -> None:
    """64x32: four rows of position, bar, code, tyre letter and gap."""
    tiny = load_font("4x6")
    pages = board_pages(len(moment.cars), top=False, compact=True)
    page %= pages
    for i, car in enumerate(moment.cars[page * COMPACT_ROWS : (page + 1) * COMPACT_ROWS]):
        y = body.y + i * 6
        if i % 2 == 1:
            canvas.rect(body.x, y, body.width, 6, BAND, filled=True)
        canvas.text(body.x + 8, y, str(car.position), tiny, LABEL, align=Align.RIGHT)
        canvas.rect(body.x + 10, y, 1, 5, team_colour(colour=car.colour), filled=True)
        canvas.text(body.x + 13, y, car.code, tiny, TEXT)
        if car.compound in TYRES:
            letter, tyre = TYRES[car.compound]
            canvas.text(body.x + 28, y, letter, tiny, tyre)
        gap, color = _gap_text(car, to_leader=to_leader, started=started)
        canvas.text(body.right, y, gap, tiny, color, align=Align.RIGHT)


def draw_race_map(
    canvas: Canvas,
    body: Rect,
    outline: Outline,
    moment: RaceMoment,
    cars: CarPositions | None,
    *,
    compact: bool,
    note: str | None,
) -> None:
    """The circuit (dim sectors), cars as team-colour dots, and the top three."""
    status = moment.status
    lines: list[tuple[str, RGB]] = [
        (STATUS_TEXT[status], STATUS_RULE[status] if status is not TrackStatus.PRE else LABEL),
    ]
    if not compact:
        lines += [(f"{c.position} {c.code}", team_colour(colour=c.colour)) for c in moment.cars[:3]]
    if note:
        lines.append((note, LABEL))
    fit = draw_circuit(
        canvas,
        body,
        outline,
        lines,
        compact=compact,
        colours=tuple(dim(c, 0.55) for c in SECTOR_COLOURS),
    )
    if cars is None:
        return
    where = cars.at(moment.t)
    for car in reversed(moment.cars):  # the leader is drawn last, on top
        xy = where.get(car.number)
        if xy is None:
            continue
        x, y = fit.pixel(outline.transform.apply(*xy))
        color = team_colour(colour=car.colour)
        if car.position == 1:
            canvas.rect(x - 1, y - 1, 3, 3, (255, 255, 255))
        canvas.rect(x, y, 2 if not compact else 1, 2 if not compact else 1, color, filled=True)


def draw_card(
    canvas: Canvas, body: Rect, message: Message, moment: RaceMoment, *, compact: bool
) -> None:
    """A brief full-body card: safety car, red flag or the chequered flag and winner."""
    kind = card_kind(message)
    lap = f"LAP {message.lap}" if message.lap else ""
    if kind == "finish":
        winner = moment.cars[0].code if moment.cars else MISSING
        title, detail, color = f"{winner} WINS", f"CHEQUERED FLAG {lap}".strip(), TEXT
        _chequers(canvas, Rect(body.x, body.y, body.width, 4))
        _chequers(canvas, Rect(body.x, body.bottom - 4, body.width, 4))
    elif kind == "red_flag":
        title, detail, color = "RED FLAG", f"SESSION SUSPENDED {lap}".strip(), ALERT
        canvas.rect(body.x, body.y, body.width, body.height, (40, 6, 6), filled=True)
    else:
        virtual = "VIRTUAL" in message.text.upper()
        title, detail, color = (
            ("VSC" if virtual else "SAFETY CAR"),
            f"DEPLOYED {lap}".strip(),
            CAUTION,
        )
        canvas.rect(body.x, body.y, body.width, body.height, (38, 26, 0), filled=True)
    big = load_font("9x18B" if not compact else "5x8")
    if big.text_width(title) > body.width - 4:
        big = load_font("7x13B" if not compact else "4x6")
    small = load_font("5x8" if not compact else "4x6")
    height = big.line_height + 2 + small.line_height
    y = body.y + (body.height - height) // 2
    cx = body.x + body.width // 2
    canvas.text(cx, y, title, big, color, align=Align.CENTER)
    canvas.text(
        cx,
        y + big.line_height + 2,
        fit_text(detail, small, body.width),
        small,
        TEXT,
        align=Align.CENTER,
    )


def _chequers(canvas: Canvas, rect: Rect, size: int = 2) -> None:
    for y in range(rect.y, rect.bottom):
        for x in range(rect.x, rect.right):
            if ((x - rect.x) // size + (y - rect.y) // size) % 2 == 0:
                canvas.pixel(x, y, (230, 230, 230))


def draw_chequered_rule(canvas: Canvas, y: int) -> None:
    """The status rule as a black and white pattern: the session has finished."""
    for x in range(canvas.width):
        canvas.pixel(x, y, (230, 230, 230) if (x // 2) % 2 == 0 else (0, 0, 0))


def lap_text(moment: RaceMoment) -> str:
    total = moment.total_laps
    if moment.lap == 0:
        return "GRID"
    return f"L{moment.lap}/{total}" if total else f"L{moment.lap}"


def ticker(moment: RaceMoment, rec: Recording) -> tuple[str, RGB]:
    """The footer: the latest race-control message, coloured by what it is."""
    m = moment.message
    if m is None:
        return f"{rec.session.meeting_name.upper()} {rec.session.year}", LABEL
    text = m.text.upper()
    color = TEXT
    if m.category == "SafetyCar" or m.flag in ("YELLOW", "DOUBLE YELLOW"):
        color = CAUTION
    elif m.flag == "RED" or "PENALTY" in text:
        color = ALERT
    elif m.flag == "GREEN":
        color = GOOD
    lap = f"L{m.lap} " if m.lap else ""
    return f"{lap}{text}", color
