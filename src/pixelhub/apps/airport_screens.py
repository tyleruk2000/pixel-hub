"""Rows, columns and remarks for the airport board's tables (live and scheduled).

Pure formatting: the app picks the page and draws the frame; these turn movements
and scheduled flights into ``draw_table`` rows that read like an airport FIDS:
aligned columns, banded rows, colour only where it means something.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from pixelhub.apps.airport_traffic import Movement, Phase
from pixelhub.providers.aerodatabox import ScheduledFlight
from pixelhub.providers.geo import KM_PER_NM
from pixelhub.sdk import RGB, Align, Cell, Column
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD, LABEL, TEXT

Units = Literal["metric", "imperial"]
Kind = Literal["arrivals", "departures"]
LATE = timedelta(minutes=5)
"""Shown as delayed from this much behind schedule (most FIDS use 5 minutes)."""
FEET_PER_M = 3.28084
PHASE_COLORS: dict[Phase, RGB] = {
    Phase.FINAL: GOOD,
    Phase.APPROACH: TEXT,
    Phase.INBOUND: LABEL,
    Phase.CLIMBING: TEXT,
}
SHORT_PHASE = {Phase.FINAL: "FINAL", Phase.APPROACH: "APPR", Phase.INBOUND: "INBD"}

Row = list[str | Cell | None]


def airline_short(name: str | None) -> str | None:
    """``British Airways`` -> ``BRITISH``: the first word reads best in a narrow column."""
    if not name:
        return None
    return name.split()[0].upper()


def place(name: str | None, code: str | None) -> str | None:
    return (name or code or "").upper() or None


def distance_text(km: float, units: Units) -> str:
    value, unit = (km / KM_PER_NM, "NM") if units == "imperial" else (km, "KM")
    return f"{value:.0f}{unit}"


def eta_text(minutes: float | None) -> str | None:
    return None if minutes is None else f"{max(1, round(minutes))}M"


def height_text(feet: int, units: Units) -> str:
    if units == "imperial":
        return f"{round(feet, -2):.0f}FT"
    return f"{round(feet / FEET_PER_M, -1):.0f}M"


# -- live ----------------------------------------------------------------------------------


def live_columns(kind: Kind, *, routes: bool, compact: bool) -> list[Column]:
    if compact and kind == "arrivals":
        return [Column(28), Column(8, Align.RIGHT), Column(0, Align.RIGHT)]
    if compact:
        return [Column(28), Column(0, Align.RIGHT)]
    columns = [Column(28)]
    if routes:
        columns.append(Column(12))
    columns.append(Column(0))
    if kind == "arrivals":
        return [*columns, Column(14, Align.RIGHT), Column(32, Align.RIGHT)]
    return [*columns, Column(20, Align.RIGHT), Column(24, Align.RIGHT)]


def live_row(m: Movement, kind: Kind, units: Units, *, routes: bool, compact: bool) -> Row:
    if kind == "arrivals":
        status = Cell(SHORT_PHASE[m.phase] if compact else m.phase.value, PHASE_COLORS[m.phase])
        eta = eta_text(m.eta_min)
        if compact:  # the header says EST MIN: digits only
            return [m.label, eta[:-1] if eta else None, status]
        row: Row = [m.label]
        if routes:
            row.append(m.route.origin.code if m.route else None)
        return [*row, airline_short(m.airline), eta, status]
    distance = distance_text(m.distance_km, units)
    if compact:
        return [m.label, Cell(distance, TEXT)]
    row = [m.label]
    if routes:
        row.append(m.route.destination.code if m.route else None)
    return [*row, airline_short(m.airline), distance, height_text(m.height_ft, units)]


# -- scheduled -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Remark:
    text: str
    short: str
    color: RGB


def _hhmm(at: datetime | None) -> str:
    return "--:--" if at is None else at.strftime("%H:%M")


def remark(f: ScheduledFlight, hint: Phase | None = None) -> Remark:  # noqa: PLR0911
    """The status column: what a passenger needs to know, colour-coded."""
    status = f.status
    late = f.revised is not None and f.revised - f.scheduled >= LATE
    if status in {"Canceled", "CanceledUncertain"}:
        uncertain = status == "CanceledUncertain"
        return Remark("CANX?" if uncertain else "CANCELLED", "CANX", ALERT)
    if status == "Diverted":
        return Remark("DIVERTED", "DIVRT", ALERT)
    if status == "Departed":
        return Remark(f"DEP {_hhmm(f.runway_time or f.revised)}", "DEP", LABEL)
    if status == "Arrived":
        return Remark(f"LND {_hhmm(f.revised or f.runway_time)}", "LAND", GOOD)
    if hint in {Phase.FINAL, Phase.APPROACH}:
        return Remark(hint.value, SHORT_PHASE[hint], GOOD if hint is Phase.FINAL else TEXT)
    if status == "Approaching":
        return Remark("APPROACH", "APPR", TEXT)
    if status == "Boarding":
        return Remark("BOARDING", "BOARD", GOOD)
    if status == "GateClosed":
        return Remark("GATE CLSD", "CLSD", CAUTION)
    if late:
        return Remark(f"DLY {_hhmm(f.revised)}", _hhmm(f.revised), CAUTION)
    if status == "Delayed":
        return Remark("DELAYED", "DELAY", CAUTION)
    if f.gate and not f.arriving:
        return Remark(f"GATE {f.gate}", f.gate, TEXT)
    if f.revised is not None:
        return Remark("ON TIME", "OK", GOOD)
    return Remark("SCHEDULED", "SCHED", LABEL)


def schedule_columns(*, compact: bool) -> list[Column]:
    if compact:
        return [Column(20), Column(12), Column(0, Align.RIGHT)]
    return [Column(20), Column(24), Column(0), Column(36, Align.RIGHT)]


def schedule_row(f: ScheduledFlight, hint: Phase | None, *, compact: bool) -> Row:
    r = remark(f, hint)
    time = _hhmm(f.scheduled)
    if compact:
        return [time, f.other_code, Cell(r.short, r.color)]
    return [time, f.number, place(f.other_name, f.other_code), Cell(r.text, r.color)]


def upcoming(
    flights: Sequence[ScheduledFlight], now: datetime, keep: timedelta
) -> list[ScheduledFlight]:
    """Flights still worth listing: not yet gone (or landed) more than ``keep`` ago."""
    out = []
    for f in flights:
        done = f.status in {"Departed", "Arrived", "Canceled", "Diverted"}
        last = f.runway_time or f.revised or f.scheduled
        if not done or last >= now - keep:
            out.append(f)
    return out
