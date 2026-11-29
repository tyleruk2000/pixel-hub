"""Season screens: next-session countdown, weekend timetable, standings, last result
and the next circuit. Each draws into the body of the shared frame."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from pixelhub.apps.f1.flags import flag
from pixelhub.apps.f1.palette import team_colour
from pixelhub.apps.f1.track import Fit, Outline, draw_outline
from pixelhub.providers.f1.jolpica import Race, RaceResult, Season, SessionTime
from pixelhub.sdk import RGB, Align, Canvas, Preferences, Rect, load_font
from pixelhub.sdk.screen import ACCENT, BAND, CAUTION, FAINT, GOOD, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, draw_page_dots

ROWS_PER_PAGE = 5
SECTOR_COLOURS: tuple[RGB, RGB, RGB] = ((230, 60, 60), (60, 140, 235), (240, 200, 30))
"""Sector 1, 2, 3 on circuit maps."""
SESSION_MINUTES = {
    "FP1": 60,
    "FP2": 60,
    "FP3": 60,
    "SQ": 45,
    "SPRINT": 60,
    "QUALI": 60,
    "RACE": 120,
}
"""Typical lengths, only used to say a session is "under way" (Jolpica has start times only)."""


def short_name(name: str) -> str:
    """``Las Vegas Grand Prix`` -> ``LAS VEGAS GP``."""
    return name.upper().replace("GRAND PRIX", "GP").strip()


@dataclass(frozen=True, slots=True)
class NextSession:
    race: Race
    session: SessionTime
    under_way: bool


def next_session(season: Season, now: datetime) -> NextSession | None:
    """The session on now, else the next one to start, across the season."""
    for race in season.races:
        for s in race.sessions:
            if s.start is None:
                continue
            end = s.start + timedelta(minutes=SESSION_MINUTES.get(s.name, 60))
            if s.start <= now < end:
                return NextSession(race, s, under_way=True)
            if s.start > now:
                return NextSession(race, s, under_way=False)
    return None


def local_day_time(at: datetime, prefs: Preferences) -> tuple[str, str]:
    """(``SUN``, ``19:00``) or (``SUN``, ``7:00P``) in the owner's zone and clock format."""
    local = prefs.localize(at)
    day = local.strftime("%a").upper()
    if prefs.hour_format == 12:  # noqa: PLR2004
        hour = local.hour % 12 or 12
        return day, f"{hour}:{local.minute:02d}{'A' if local.hour < 12 else 'P'}"  # noqa: PLR2004
    return day, local.strftime("%H:%M")


def zone_name(at: datetime, prefs: Preferences) -> str:
    return prefs.localize(at).strftime("%Z").upper()


# -- countdown -----------------------------------------------------------------------------


def draw_countdown(
    canvas: Canvas,
    body: Rect,
    nxt: NextSession,
    now: datetime,
    prefs: Preferences,
    *,
    compact: bool,
) -> None:
    tiny, small = load_font("4x6"), load_font("5x8")
    art = flag(nxt.race.country)
    x = body.x + 1
    if art is not None:
        art.draw(canvas, x, body.y + 1)
        x += art.width + 3
    start = nxt.session.start
    assert start is not None  # next_session only returns timed sessions  # noqa: S101
    day, clock = local_day_time(start, prefs)
    if not compact:
        canvas.text(x, body.y + 1, nxt.race.locality.upper(), small, TEXT)
    canvas.text(body.right - 1, body.y + 2, f"{day} {clock}", tiny, LABEL, align=Align.RIGHT)
    if nxt.under_way:
        elapsed = int((now - start).total_seconds() // 60)
        big = load_font("7x13B" if not compact else "5x8")
        y = body.y + (14 if not compact else 11)
        canvas.text(
            body.x + body.width // 2, y, f"{nxt.session.name} ON NOW", big, GOOD, align=Align.CENTER
        )
        if not compact:
            canvas.text(
                body.x + body.width // 2,
                y + 17,
                f"STARTED {elapsed} MIN AGO",
                tiny,
                LABEL,
                align=Align.CENTER,
            )
        return
    left = max(0, int((start - now).total_seconds()))
    days, rest = divmod(left, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    if compact:
        text = (
            f"{days}D {hours:02d}H {minutes:02d}M"
            if days
            else f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        )
        big = load_font("7x13B") if not days else small
        y = body.y + 12 if not days else body.y + 14
        canvas.text(body.x + body.width // 2, y, text, big, TEXT, align=Align.CENTER)
        return
    _hero(canvas, body, [(days, "DAYS"), (hours, "HRS"), (minutes, "MIN"), (seconds, "SEC")])


def _hero(canvas: Canvas, body: Rect, groups: list[tuple[int, str]]) -> None:
    """``DD HH MM SS`` in large digits, small dim labels beneath, centred."""
    digits, tiny = load_font("10x20"), load_font("4x6")
    texts = [f"{value:02d}" for value, _ in groups]
    gap = 7
    widths = [digits.text_width(t) for t in texts]
    total = sum(widths) + gap * (len(texts) - 1)
    x = body.x + (body.width - total) // 2
    y = body.y + 13
    for i, ((_, label), text, width) in enumerate(zip(groups, texts, widths, strict=True)):
        canvas.text(x, y, text, digits, TEXT if i < 3 else ACCENT)  # noqa: PLR2004
        canvas.text(x + width // 2, y + 22, label, tiny, LABEL, align=Align.CENTER)
        if i < len(texts) - 1:
            canvas.rect(x + width + 3, y + 5, 1, 2, FAINT, filled=True)
            canvas.rect(x + width + 3, y + 12, 1, 2, FAINT, filled=True)
        x += width + gap


# -- timetable -----------------------------------------------------------------------------


def draw_timetable(
    canvas: Canvas, body: Rect, race: Race, now: datetime, prefs: Preferences, *, compact: bool
) -> None:
    font = load_font("5x8" if not compact else "4x6")
    tiny = load_font("4x6")
    row_h = 9 if not compact else 6
    sessions = list(race.sessions)
    upcoming = [s for s in sessions if s.start is None or s.start > now]
    nxt = upcoming[0] if upcoming else None
    capacity = max(1, body.height // row_h)
    first = 0
    if nxt is not None and len(sessions) > capacity:
        # One finished session for context, then the next ones; never past the end.
        first = max(0, min(sessions.index(nxt) - 1, len(sessions) - capacity))
    for i, s in enumerate(sessions[first : first + capacity]):
        y = body.y + i * row_h
        done = s.start is not None and s.start <= now
        is_next = s is nxt
        if is_next:
            canvas.rect(body.x, y, body.width, row_h, BAND, filled=True)
            canvas.rect(body.x, y, 1, row_h, ACCENT, filled=True)
        elif i % 2 == 1 and not compact:
            canvas.rect(body.x, y, body.width, row_h, (10, 10, 12), filled=True)
        ink = FAINT if done else TEXT
        inset = 1 if not compact else 0
        canvas.text(body.x + 3, y + inset, s.name, font, ACCENT if is_next else ink)
        if s.start is not None:
            day, clock = local_day_time(s.start, prefs)
        else:
            day, clock = s.day.strftime("%a").upper(), MISSING
        if compact:
            canvas.text(body.x + 25, y, day, tiny, FAINT if done else LABEL)
            canvas.text(body.right, y, clock, tiny, ink, align=Align.RIGHT)
            continue
        canvas.text(body.x + 42, y + inset, day, font, FAINT if done else LABEL)
        canvas.text(body.x + 62, y + inset, clock, font, ink)
        status, color = _status(s, now, done=done, is_next=is_next)
        canvas.text(body.right - 1, y + 2, status, tiny, color, align=Align.RIGHT)


def _status(s: SessionTime, now: datetime, *, done: bool, is_next: bool) -> tuple[str, RGB]:
    if done:
        end = (s.start or now) + timedelta(minutes=SESSION_MINUTES.get(s.name, 60))
        return ("ON NOW", GOOD) if now < end else ("DONE", FAINT)
    if not is_next or s.start is None:
        return "", LABEL
    left = s.start - now
    if left >= timedelta(days=1):
        return f"IN {left.days}D", CAUTION
    hours, rest = divmod(int(left.total_seconds()), 3600)
    return (f"IN {hours}H" if hours else f"IN {rest // 60}M"), CAUTION


# -- standings and results -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TableRow:
    position: str
    colour: RGB
    name: str
    """Code or team name."""
    value: str
    """Right-aligned main value: points, a time."""
    value_color: RGB
    note: str
    """Far-right dim note: gap to the leader, points scored."""


def table_pages(count: int) -> int:
    return max(1, math.ceil(count / ROWS_PER_PAGE))


def draw_ranked(
    canvas: Canvas, body: Rect, rows: list[TableRow], page: int, *, compact: bool
) -> None:
    """Paged rows: position, team-colour bar, name, detail, value, note."""
    font, tiny = load_font("5x8" if not compact else "4x6"), load_font("4x6")
    row_h = 9 if not compact else 6
    per_page = ROWS_PER_PAGE if not compact else max(1, body.height // row_h)
    pages = max(1, math.ceil(len(rows) / per_page))
    page %= pages
    right = body.right - (4 if pages > 1 else 1)
    for i, row in enumerate(rows[page * per_page : (page + 1) * per_page]):
        y = body.y + i * row_h
        if i % 2 == 1:
            canvas.rect(body.x, y, right - body.x + 1, row_h, BAND, filled=True)
        inset = 1 if not compact else 0
        if compact:
            canvas.text(body.x + 8, y, row.position, tiny, LABEL, align=Align.RIGHT)
            canvas.rect(body.x + 10, y, 1, row_h - 1, row.colour, filled=True)
            value = row.value.split(".")[0] if ":" in row.value else row.value
            width = canvas.text(right, y, value, tiny, row.value_color, align=Align.RIGHT)
            room = right - width - 1 - (body.x + 12)
            canvas.text(body.x + 12, y, fit_text(row.name, tiny, room), tiny, TEXT)
            continue
        canvas.text(body.x + 10, y + inset, row.position, font, LABEL, align=Align.RIGHT)
        canvas.rect(body.x + 13, y + 1, 2, row_h - 2, row.colour, filled=True)
        canvas.text(body.x + 18, y + inset, fit_text(row.name, font, 62), font, TEXT)
        value_right = right - 22
        canvas.text(value_right, y + inset, row.value, font, row.value_color, align=Align.RIGHT)
        canvas.text(right, y + 2, row.note, tiny, LABEL, align=Align.RIGHT)
    if pages > 1:
        draw_page_dots(canvas, body.right - 1, body.y + 1, pages, page)


def _points(value: float) -> str:
    return f"{value:g}"


def driver_rows(season: Season, limit: int) -> list[TableRow]:
    leader = season.drivers[0].points if season.drivers else 0.0
    return [
        TableRow(
            position=str(d.position) if d.position else MISSING,
            colour=team_colour(d.constructor_id),
            name=d.code,
            value=_points(d.points),
            value_color=TEXT,
            note="" if i == 0 else f"-{_points(leader - d.points)}",
        )
        for i, d in enumerate(season.drivers[:limit])
    ]


def constructor_rows(season: Season, limit: int) -> list[TableRow]:
    leader = season.constructors[0].points if season.constructors else 0.0
    return [
        TableRow(
            position=str(c.position) if c.position else MISSING,
            colour=team_colour(c.constructor_id),
            name=c.name.upper().replace(" F1 TEAM", ""),
            value=_points(c.points),
            value_color=TEXT,
            note="" if i == 0 else f"-{_points(leader - c.points)}",
        )
        for i, c in enumerate(season.constructors[:limit])
    ]


RESULT_ROWS = 10


def result_rows(result: RaceResult) -> list[TableRow]:
    rows = []
    for e in result.entries[:RESULT_ROWS]:
        classified = e.position_text.isdigit()
        if e.time:
            value, color = e.time, TEXT
        elif classified:
            value, color = e.status.upper().replace("LAPPED", "+1 LAP"), LABEL
        else:
            value, color = "DNF", (200, 70, 70)
        rows.append(
            TableRow(
                position=e.position_text if classified else MISSING,
                colour=team_colour(e.constructor_id),
                name=e.code,
                value=value,
                value_color=color,
                note=f"+{_points(e.points)}" if e.points else "",
            )
        )
    return rows


# -- the next circuit ----------------------------------------------------------------------


def draw_circuit(
    canvas: Canvas,
    body: Rect,
    outline: Outline,
    lines: list[tuple[str, RGB]],
    *,
    compact: bool,
    colours: tuple[RGB, ...] = SECTOR_COLOURS,
) -> Fit:
    """Outline on the left, ``lines`` of text on the right; returns the map's fit.

    Compact: the outline alone, centred (the frame's header carries the context).
    """
    tiny = load_font("4x6")
    map_w = body.width * 3 // 5 if not compact else body.width
    area = Rect(body.x, body.y, map_w, body.height)
    fit = Fit.into(outline, area.inset(1, 1))
    draw_outline(canvas, outline, fit, colours)
    x = area.right + 3
    y = body.y + 1
    for text, color in lines if not compact else ():
        if y + tiny.line_height > body.bottom:
            break
        canvas.text(x, y, fit_text(text, tiny, body.right - x), tiny, color)
        y += tiny.line_height + 2
    return fit
