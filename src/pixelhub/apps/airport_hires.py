"""The airport board's native layouts for e-paper and colour screens (``view``).

* **board**: a departures-hall board, arrivals and departures side by side (or
  stacked on tall screens): scheduled flights when a schedule is configured, else
  the live movements.
* **runway**: the runway in use as a strip, with the aircraft on final along the
  extended centre line by distance and departures climbing out beyond it, and its
  state in words (``Landing 27L``, ``Departing 27R``, ``Clear``); lists of what is on
  final, departing and on the ground. Runway use is inferred from live positions and
  is labelled an estimate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_hires import plane_glyph
from pixelhub.apps.aircraft_sky import FEET_PER_M
from pixelhub.apps.airport_screens import remark
from pixelhub.apps.airport_traffic import FINAL_NM, Board, Movement, Phase
from pixelhub.providers.geo import KM_PER_NM
from pixelhub.render import Align
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text
from pixelhub.sdk.page import section_label
from pixelhub.sdk.panels import HCell, HCol, panel, stack, table
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD, LABEL, Rect
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from pixelhub.apps.airport_screens import Kind, Units
    from pixelhub.providers.aerodatabox import ScheduledFlight
    from pixelhub.providers.airports import AirportInfo, Runway
    from pixelhub.render import Canvas
    from pixelhub.sdk.panels import Cell, Emphasis

LADDER_NM = 12.0
"""How far out the approach ladder reaches."""
CLIMB_NM = 8.0
PHASE_WORDS = {
    Phase.FINAL: "Final",
    Phase.APPROACH: "Approach",
    Phase.INBOUND: "Inbound",
    Phase.CLIMBING: "Climbing",
}
REMARK_EMPHASIS: dict[tuple[int, int, int], Emphasis] = {
    ALERT: "inverse",
    CAUTION: "caution",
    GOOD: "good",
    LABEL: "muted",
}


@dataclass(frozen=True, slots=True)
class Field:
    """What the layouts need from the app."""

    airport: AirportInfo
    units: Units
    board: Board | None
    arrivals: list[ScheduledFlight]
    departures: list[ScheduledFlight]
    scheduled: bool
    hints: dict[str, Phase]


def height(feet: int, units: Units) -> str:
    if units == "imperial":
        return f"{round(feet, -2):,} ft"
    return f"{round(feet / FEET_PER_M, -1):,.0f} m"


def miles(km: float, units: Units) -> str:
    return f"{km / KM_PER_NM:.0f} nm" if units == "imperial" else f"{km:.0f} km"


def sentence(text: str) -> str:
    """``GATE C28`` -> ``Gate C28``: lower case except words with digits (gates, times)."""
    if not text.isupper():
        return text
    words = [w if any(ch.isdigit() for ch in w) else w.lower() for w in text.split(" ")]
    out = " ".join(words)
    return out[:1].upper() + out[1:]


# -- board -----------------------------------------------------------------------------------


def schedule_rows(flights: list[ScheduledFlight], hints: dict[str, Phase]) -> list[list[Cell]]:
    rows: list[list[Cell]] = []
    for f in flights:
        r = remark(f, hints.get(f.callsign or ""))
        emphasis = REMARK_EMPHASIS.get(r.color, "normal")
        place = sentence(f.other_name or f.other_code or "")
        rows.append(
            [
                HCell(f"{f.scheduled:%H:%M}", "strong"),
                f.number,
                place,
                HCell(sentence(r.text), emphasis),
            ]
        )
    return rows


def live_rows(movements: tuple[Movement, ...], kind: Kind, units: Units) -> list[list[Cell]]:
    rows: list[list[Cell]] = []
    for mv in movements:
        if kind == "arrivals":
            where = mv.route.origin.code if mv.route else (mv.airline or "")
            eta = f"~{max(1, round(mv.eta_min))} min" if mv.eta_min is not None else None
            phase: Emphasis = "good" if mv.phase is Phase.FINAL else "normal"
            rows.append(
                [HCell(mv.label, "strong"), where, HCell(PHASE_WORDS[mv.phase], phase), eta]
            )
        else:
            where = mv.route.destination.code if mv.route else (mv.airline or "")
            rows.append(
                [
                    HCell(mv.label, "strong"),
                    where,
                    miles(mv.distance_km, units),
                    height(mv.height_ft, units),
                ]
            )
    return rows


def draw_board(canvas: Canvas, style: Style, body: Rect, f: Field, kinds: list[Kind]) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    parts = stack(body, [1.0] * len(kinds), gap=m.gap * 2, vertical=m.tall or m.width < m.em * 36)
    size = m.label_for(style) if style.eink else round(m.em * 0.85)
    size = max(m.label_for(style), min(size, int(parts[0].width * 0.62 / 12.7)))  # room for places
    for kind, rect in zip(kinds, parts, strict=True):
        title = "Arrivals" if kind == "arrivals" else "Departures"
        inner = (
            panel(canvas, style, rect, title=title)
            if not style.eink
            else _section(canvas, style, rect, title)
        )
        if f.scheduled:
            flights = f.arrivals if kind == "arrivals" else f.departures
            rows = schedule_rows(flights, f.hints if kind == "arrivals" else {})
            columns = [
                HCol(round(size * 3.1), title="Time"),
                HCol(round(size * 4.2), title="Flight"),
                HCol(1.0, title="From" if kind == "arrivals" else "To"),
                HCol(round(size * 5.4), Align.RIGHT, "Status"),
            ]
        else:
            moves = (
                (f.board.arrivals if kind == "arrivals" else f.board.departures) if f.board else ()
            )
            rows = live_rows(moves, kind, f.units)
            last = ("Phase", "Est") if kind == "arrivals" else ("Dist", "Height")
            columns = [
                HCol(round(size * 5.2), title="Flight"),
                HCol(1.0, title="From" if kind == "arrivals" else "To"),
                HCol(round(size * 4.6), Align.RIGHT, last[0]),
                HCol(round(size * 4.6), Align.RIGHT, last[1]),
            ]
        if not rows:
            draw_text(
                canvas,
                style,
                inner.x,
                inner.y + cap(m.em) + m.gap,
                "None just now",
                size=m.em,
                color=style.muted,
            )
            continue
        table(canvas, style, inner, columns, rows, size=size)


def _section(canvas: Canvas, style: Style, rect: Rect, title: str) -> Rect:
    y = section_label(canvas, style, rect.x, rect.y, title, width=rect.width)
    return Rect(rect.x, y, rect.width, rect.bottom - y)


# -- runway ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RunwayState:
    words: str
    """``Landing 27L``, ``Departing 27R`` or ``Clear``."""
    landing: str | None
    departing: str | None


def runway_state(board: Board | None) -> RunwayState:
    if board is None:
        return RunwayState("No data", None, None)
    finals = [mv for mv in board.arrivals if mv.phase is Phase.FINAL]
    landing = board.landing_runway if finals else None
    out = [mv for mv in board.departures if mv.runway and mv.distance_km / KM_PER_NM <= CLIMB_NM]
    departing = board.departure_runway if out else None
    if landing:
        return RunwayState(f"Landing {landing}", landing, departing)
    if departing:
        return RunwayState(f"Departing {departing}", None, departing)
    return RunwayState("Clear", None, None)


def runway_for(airport: AirportInfo, end: str | None) -> tuple[Runway | None, str, str]:
    """The runway with ``end`` (else the first) and its ends in the order of use."""
    for rw in airport.runways:  # an exact end, or just the number when parallels share it
        for i, e in enumerate(rw.ends):
            if end is not None and (e == end or e.rstrip("LRC") == end):
                return rw, e, rw.ends[1 - i]
    if airport.runways:
        rw = airport.runways[0]
        return rw, rw.ends[0], rw.ends[1]
    return None, "", ""


def draw_runway(canvas: Canvas, style: Style, body: Rect, f: Field) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    state = runway_state(f.board)
    if m.tall:
        graphic, lists = stack(body, [0.42, 0.58], gap=m.gap * 2)
    else:
        graphic, lists = stack(body, [0.58, 0.42], gap=m.gap * 2, vertical=False)
    inner = panel(canvas, style, graphic) if not style.eink else graphic
    _strip(canvas, style, inner, f, state)
    _lists(canvas, style, lists, f)


def _strip(canvas: Canvas, style: Style, rect: Rect, f: Field, state: RunwayState) -> None:
    """The approach ladder, the runway and the climb-out, left to right in the direction of use."""
    m = Metrics.of(canvas.width, canvas.height)
    big = round(m.em * 1.5)
    label = m.label_for(style) if style.eink else m.small
    y = rect.y + cap(big)
    tone = {"Clear": style.good, "No data": style.muted}.get(state.words, style.caution)
    draw_text(
        canvas,
        style,
        rect.x,
        y,
        state.words,
        size=big,
        color=tone if not style.eink else style.text,
        weight="semibold",
    )
    rw, first, second = runway_for(f.airport, state.landing or state.departing)
    if rw is not None:
        heading = round(rw.heading if first == rw.ends[0] else (rw.heading + 180) % 360)
        info = f"Runway {first}/{second} · heading {heading:03d}°"
        draw_fitted(
            canvas,
            style,
            rect.x,
            y + m.gap + cap(label),
            info,
            width=rect.width,
            size=label,
            color=style.muted,
        )
    if state.landing or state.departing:
        draw_text(
            canvas, style, rect.right, y, "est.", size=label, color=style.muted, align=Align.RIGHT
        )
    top = y + m.gap * 2 + cap(label) + m.gap
    lane = Rect(rect.x, top, rect.width, rect.bottom - top)
    cy = lane.y + lane.height * 0.62
    # Not to scale: the ladder takes half the width, the runway a quarter, the climb-out the rest.
    unit = lane.width * 0.5 / LADDER_NM
    x_threshold = lane.x + lane.width * 0.5
    x_end = lane.x + lane.width * 0.76
    thick = max(8.0, lane.height * 0.16)
    with Pen(canvas, style, lane) as pen:
        for tick in range(2, int(LADDER_NM) + 1, 2):  # the extended centre line, mile ticks
            x = x_threshold - tick * unit
            pen.line([(x, cy - 3), (x, cy + 3)], style.muted if not style.eink else style.text, 1)
        pen.dashed(
            (lane.x, cy),
            (x_threshold, cy),
            style.muted if not style.eink else style.text,
            width=1,
            dash=3,
            gap=5,
        )
        strip = Rect(
            round(x_threshold), round(cy - thick / 2), round(x_end - x_threshold), round(thick)
        )
        if style.eink:
            pen.rect(strip, fill=style.text)
        else:
            pen.rect(strip, fill=(58, 62, 66), outline=style.border, radius=2)
        dash = (x_end - x_threshold) / 9
        for i in range(1, 8, 2):
            x = x_threshold + i * dash
            pen.line(
                [(x, cy), (x + dash, cy)],
                style.background if style.eink else (230, 230, 220),
                max(1.0, thick / 10),
            )
        for k in range(4):  # threshold bars at both ends
            yy = cy - thick / 2 + thick * (k + 0.5) / 4
            for x in (x_threshold + 2, x_end - 6):
                pen.line(
                    [(x, yy), (x + 4, yy)],
                    style.background if style.eink else (230, 230, 220),
                    max(1.0, thick / 12),
                )
        _traffic(pen, f, Lane(lane, cy, x_threshold, x_end, unit), m.em)
    if rw is not None:
        draw_text(
            canvas,
            style,
            round(x_threshold),
            round(cy + thick / 2 + m.gap + cap(label)),
            first,
            size=label,
            weight="semibold",
        )
        draw_text(
            canvas,
            style,
            round(x_end),
            round(cy + thick / 2 + m.gap + cap(label)),
            second,
            size=label,
            weight="semibold",
            align=Align.RIGHT,
        )
    unit_word = "nm"
    draw_text(
        canvas,
        style,
        lane.x,
        round(cy + thick / 2 + m.gap + cap(label)),
        f"{LADDER_NM:.0f} {unit_word}",
        size=label,
        color=style.muted,
    )


def final_rows(finals: list[Movement]) -> list[list[Cell]]:
    return [
        [
            HCell(mv.label, "strong"),
            PHASE_WORDS[mv.phase],
            f"~{max(1, round(mv.eta_min))} min" if mv.eta_min is not None else None,
        ]
        for mv in finals
    ]


def departing_rows(departing: list[Movement], units: Units) -> list[list[Cell]]:
    return [
        [
            HCell(mv.label, "strong"),
            mv.route.destination.code if mv.route else (mv.airline or ""),
            height(mv.height_ft, units),
        ]
        for mv in departing
    ]


@dataclass(frozen=True, slots=True)
class Lane:
    """Where the strip graphic is: the lane, the centre line and the runway ends (x)."""

    rect: Rect
    cy: float
    threshold: float
    end: float
    unit: float
    """Pixels per nautical mile on the approach ladder."""


def _traffic(pen: Pen, f: Field, lane_at: Lane, em: int) -> None:
    """Aircraft on final above the ladder (higher further out), departures climbing out."""
    style = pen.style
    lane, cy, x_threshold, x_end, unit = (
        lane_at.rect,
        lane_at.cy,
        lane_at.threshold,
        lane_at.end,
        lane_at.unit,
    )
    finals = [mv for mv in (f.board.arrivals if f.board else ()) if mv.phase is Phase.FINAL]
    for mv in finals[:4]:
        nm = min(LADDER_NM, mv.distance_km / KM_PER_NM)
        px = x_threshold - nm * unit
        yy = cy - max(4.0, nm / FINAL_NM * lane.height * 0.5)
        pen.dashed(
            (px, yy),
            (x_threshold, cy),
            style.muted if not style.eink else style.text,
            width=1,
            dash=2,
            gap=3,
        )
        plane_glyph(pen, px, yy, em * 0.7, 100.0, color=style.text)
    climbs = [
        mv
        for mv in (f.board.departures if f.board else ())
        if mv.distance_km / KM_PER_NM <= CLIMB_NM
    ]
    for mv in climbs[:3]:
        nm = mv.distance_km / KM_PER_NM
        px = min(lane.right - em, x_end + nm * (lane.right - x_end) / CLIMB_NM)
        yy = cy - max(6.0, min(lane.height * 0.55, mv.height_ft / 6000 * lane.height * 0.55))
        plane_glyph(pen, px, yy, em * 0.7, 75.0, color=style.text)


def _lists(canvas: Canvas, style: Style, rect: Rect, f: Field) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    board = f.board
    size = m.label_for(style) if style.eink else round(m.em * 0.85)
    finals = (
        [mv for mv in board.arrivals if mv.phase in {Phase.FINAL, Phase.APPROACH}] if board else []
    )
    departing = list(board.departures) if board else []
    ground = list(board.on_ground) if board else []
    sections = [("On final", final_rows(finals)), ("Departing", departing_rows(departing, f.units))]
    parts = stack(rect, [1.0, 1.0, int(cap(size) * 3 + m.gap * 3)], gap=m.gap)
    for (title, rows), part in zip(sections, parts, strict=False):
        inner = _section(canvas, style, part, f"{title} · {len(rows)}")
        if rows:
            table(
                canvas,
                style,
                inner,
                [HCol(1.0), HCol(1.0), HCol(1.0, Align.RIGHT)],
                rows,
                size=size,
                header=False,
            )
        else:
            draw_text(
                canvas,
                style,
                inner.x,
                inner.y + cap(size) + m.gap // 2,
                "None",
                size=size,
                color=style.muted,
            )
    inner = _section(canvas, style, parts[2], f"On the ground · {len(ground)}")
    names = ", ".join(a.callsign or a.registration or a.hex.upper() for a in ground[:12])
    if names:
        draw_fitted(
            canvas,
            style,
            inner.x,
            inner.y + cap(size) + m.gap // 2,
            names,
            width=inner.width,
            size=size,
        )


def page_title(airport: AirportInfo) -> str:
    """``John F Kennedy`` from ``John F Kennedy International Airport``."""
    words = [
        w for w in airport.name.split() if w.lower() not in {"international", "airport", "intl"}
    ]
    name = " ".join(words) or airport.code
    return name if len(name) <= 24 else airport.code  # noqa: PLR2004


def page_context(airport: AirportInfo) -> str:
    city = airport.city or airport.name
    return f"{city} · {airport.code}" if city else airport.code
