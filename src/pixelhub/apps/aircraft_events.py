"""Landing and take-off events near the owner's location.

Derived with the airport board's classifier (``airport_traffic.classify``), which
infers movements from position, height, speed and track around each airport's
runways. Only the unambiguous phases raise events: an arrival on FINAL (within
10 nm, below 3 500 ft above the field, lined up with a runway or the field) is
``aircraft.landing``; a departure still climbing within 8 nm of the field and below
3 000 ft above it is ``aircraft.takeoff``. Each fires once per aircraft and airport.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_status import altitude_words
from pixelhub.apps.airport_traffic import Phase, classify
from pixelhub.providers.airports import AirportInfo, airports_near
from pixelhub.providers.geo import KM_PER_NM

if TYPE_CHECKING:
    from pixelhub.apps.aircraft_sky import Units
    from pixelhub.providers.adsb import Traffic

FIELD_RADIUS_KM = 25.0
"""Around each airport, how far out movements are classified."""
GATE_FT = 10000
TAKEOFF_NM = 8.0
TAKEOFF_BELOW_FT = 3000
MAX_FIELDS = 3


@dataclass(frozen=True, slots=True)
class MovementEvent:
    kind: str
    """``aircraft.landing`` or ``aircraft.takeoff``."""
    key: str
    title: str
    detail: str


def fields_near(latitude: float, longitude: float, radius_km: float) -> tuple[AirportInfo, ...]:
    """The airports (with runways) whose traffic can pass through the watched area."""
    near = airports_near(latitude, longitude, radius_km + FIELD_RADIUS_KM)
    return tuple(a for a in near if a.runways)[:MAX_FIELDS]


def movements(
    traffic: Traffic, fields: tuple[AirportInfo, ...], units: Units
) -> list[MovementEvent]:
    events: list[MovementEvent] = []
    for field in fields:
        board = classify(traffic, field, FIELD_RADIUS_KM, GATE_FT, fields)
        for m in board.arrivals:
            if m.phase is not Phase.FINAL:
                continue
            runway = f" RWY {m.runway}" if m.runway else ""
            eta = f" ~{max(1, round(m.eta_min))} MIN EST" if m.eta_min is not None else ""
            events.append(
                MovementEvent(
                    "aircraft.landing",
                    f"aircraft:landing:{m.aircraft.hex}:{field.icao}",
                    f"{m.label} LANDING {field.code}",
                    " ".join(t for t in (m.airline, f"{field.code}{runway}{eta}") if t),
                )
            )
        for m in board.departures:
            if m.distance_km / KM_PER_NM > TAKEOFF_NM or m.height_ft > TAKEOFF_BELOW_FT:
                continue
            runway = f" RWY {m.runway}" if m.runway else ""
            climbing = f"CLIMBING THROUGH {altitude_words(m.aircraft.altitude_ft or 0, units)}"
            events.append(
                MovementEvent(
                    "aircraft.takeoff",
                    f"aircraft:takeoff:{m.aircraft.hex}:{field.icao}",
                    f"{m.label} DEPARTED {field.code}",
                    " ".join(t for t in (m.airline, f"{field.code}{runway}", climbing) if t),
                )
            )
    return events
