"""Plain-language status lines, compact number formats and accent colours for the
aircraft cards. Pure functions of what the feed reported: nothing is invented, and
the one estimate (time to arrival) is labelled ``EST``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_sky import FEET_PER_M, Sighting, Units, distance_text
from pixelhub.apps.airport_traffic import eta_minutes
from pixelhub.providers.airports import airports_near
from pixelhub.providers.geo import compass_point, distance_km
from pixelhub.sdk.screen import ALERT, CAUTION, LABEL

if TYPE_CHECKING:
    from pixelhub.render import RGB, BitmapFont

CLIMB_FPM = 300
"""Vertical rates beyond this (ft/min) count as climbing or descending."""
CRUISE_FT = 18000
NEAR_AIRPORT_KM = 12.0
NEAR_AIRPORT_BELOW_FT = 10000
NEAR_NAME_CHARS = 10
"""Longer airport names give way to the airport's code (``NEAR JFK``)."""
DEPARTED_FRACTION = 0.2
ARRIVING_FRACTION = 0.5
ARRIVING_WITHIN_KM = 400.0
SEPARATOR = " · "

CIVIL: RGB = (110, 185, 255)
"""Accent for airlines without a colour of their own, and for unknown operators."""

ACCENTS: dict[str, RGB] = {
    # A colour swatch per airline (its livery's dominant hue, brightened so it reads
    # on an LED panel). Plain colour facts keyed by ICAO designator; no logos.
    "AAL": (150, 170, 190),
    "ACA": (235, 40, 40),
    "AFR": (60, 110, 230),
    "ANA": (40, 110, 230),
    "ASA": (40, 160, 160),
    "AUA": (235, 40, 40),
    "BAW": (95, 135, 255),
    "CPA": (40, 170, 150),
    "DAL": (230, 40, 70),
    "DLH": (255, 190, 30),
    "EIN": (40, 190, 110),
    "EJU": (255, 120, 0),
    "ETD": (210, 170, 100),
    "EZS": (255, 120, 0),
    "EZY": (255, 120, 0),
    "FIN": (80, 130, 240),
    "IBE": (230, 40, 40),
    "JAL": (230, 40, 40),
    "JBU": (70, 120, 230),
    "KLM": (50, 170, 240),
    "NAX": (230, 40, 40),
    "QFA": (230, 40, 40),
    "QTR": (170, 40, 110),
    "RYR": (60, 100, 220),
    "SAS": (60, 90, 220),
    "SIA": (255, 170, 40),
    "SWA": (255, 190, 30),
    "SWR": (230, 40, 40),
    "THY": (230, 40, 40),
    "UAE": (230, 40, 40),
    "UAL": (60, 110, 230),
    "VIR": (230, 30, 60),
    "VLG": (255, 200, 0),
    "WZZ": (200, 40, 150),
}
_AIRLINE_PREFIX = re.compile(r"^([A-Z]{3})[0-9]")
_AIRPORT_WORDS = re.compile(r"\b(?:INTERNATIONAL|INTL|AIRPORT|AIRFIELD|AERODROME|AIR BASE)\b")


def accent(s: Sighting, *, by_airline: bool = True) -> RGB:
    """The card's one colour: red in an emergency, amber for military, grey on the
    ground, else the airline's swatch (``by_airline``) or the civil blue."""
    a = s.aircraft
    if a.emergency:
        return ALERT
    if a.military:
        return CAUTION
    if a.on_ground:
        return LABEL
    match = _AIRLINE_PREFIX.match(a.callsign or "") if by_airline else None
    return ACCENTS.get(match.group(1), CIVIL) if match else CIVIL


# -- numbers -------------------------------------------------------------------------------


def altitude_words(feet: int, units: Units) -> str:
    """``4,100 FT`` or ``1,250 M``."""
    if units == "imperial":
        return f"{round(feet, -2):,} FT"
    return f"{round(feet / FEET_PER_M, -1):,.0f} M"


def compact_altitude(feet: int | None, units: Units) -> str | None:
    """``9.9KFT``, ``850FT``, ``3020M``."""
    if feet is None:
        return None
    if units == "metric":
        return f"{round(feet / FEET_PER_M / 10) * 10}M"
    return f"{feet / 1000:.1f}KFT" if feet >= 1000 else f"{feet}FT"  # noqa: PLR2004


def compact_rate(fpm: int | None, units: Units) -> str | None:
    """``+1.2KFPM``, ``-400FPM``, ``+6.1M/S``; ``0`` when level."""
    if fpm is None:
        return None
    if abs(fpm) < 100:  # noqa: PLR2004
        return "0"
    sign = "+" if fpm > 0 else "-"
    if units == "metric":
        return f"{sign}{abs(fpm) / FEET_PER_M / 60:.1f}M/S"
    return f"{sign}{abs(fpm) / 1000:.1f}KFPM" if abs(fpm) >= 1000 else f"{sign}{abs(fpm)}FPM"  # noqa: PLR2004


# -- the status sentence -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Status:
    """Phrases for one aircraft; ``line`` picks the most informative set that fits."""

    phase: str | None
    """``CLIMBING THROUGH 4,100 FT``."""
    phase_short: str | None
    """``CLIMBING``."""
    route: str | None
    """``TO NEW YORK``, ``OUT OF LONDON``, ``ARRIVING EDINBURGH ~25 MIN EST``."""
    where: str
    """``4.1KM NE``."""
    near: str | None = None
    """``NEAR HEATHROW``."""
    route_plain: bool = False
    """``route`` only names the destination (nothing a big route line does not show)."""

    def candidates(self, *, route_shown: bool = False) -> list[str]:
        """Every combination, most informative first: what it is doing (the full phase
        carries the altitude, which the friendly card shows nowhere else), where it is
        going, the airport it is near, then distance and direction. With
        ``route_shown`` a plain ``TO <CITY>`` is left out (the card shows the route)."""
        phases = [(self.phase, 7), (self.phase_short, 3), (None, 0)]
        route = None if route_shown and self.route_plain else self.route
        routes = [(route, 5), (None, 0)]
        nears = [(self.near, 2), (None, 0)]
        wheres = [(self.where, 1), (None, 0)]
        scored: dict[str, int] = {}
        for phase, p in phases:
            for route, r in routes:
                for near, n in nears:
                    for where, w in wheres:
                        text = SEPARATOR.join(x for x in (phase, route, near, where) if x)
                        if text:
                            scored[text] = max(scored.get(text, 0), p + r + n + w)
        return sorted(scored, key=lambda t: (-scored[t], len(t)))

    def line(self, font: BitmapFont, width: int, *, route_shown: bool = False) -> str:
        """The most informative combination that fits ``width`` pixels."""
        options = self.candidates(route_shown=route_shown)
        return next((t for t in options if font.text_width(t) <= width), options[-1])


def _place(name: str | None, code: str) -> str:
    return (name or code).upper()


def near_airport(s: Sighting) -> str | None:
    """``NEAR HEATHROW`` for a low aircraft within 12 km of a bundled airport."""
    a = s.aircraft
    if a.on_ground or a.altitude_ft is None or a.altitude_ft >= NEAR_AIRPORT_BELOW_FT:
        return None
    nearby = airports_near(a.latitude, a.longitude, NEAR_AIRPORT_KM)
    if not nearby:
        return None
    field = nearby[0]
    name = " ".join(_AIRPORT_WORDS.sub("", field.name.upper()).replace("-", " ").split())
    return f"NEAR {name if len(name) <= NEAR_NAME_CHARS else field.code}"


def status(s: Sighting, units: Units) -> Status:
    a = s.aircraft
    rate = a.vertical_rate_fpm or 0
    phase = short = None
    if a.on_ground:
        phase = short = "ON THE GROUND"
    elif a.altitude_ft is not None:
        height = altitude_words(a.altitude_ft, units)
        if rate >= CLIMB_FPM:
            phase, short = f"CLIMBING THROUGH {height}", "CLIMBING"
        elif rate <= -CLIMB_FPM:
            phase, short = f"DESCENDING THROUGH {height}", "DESCENDING"
        elif a.altitude_ft >= CRUISE_FT:
            phase, short = f"CRUISING AT {height}", height
        else:
            phase, short = f"LEVEL AT {height}", height
    route_text = None
    plain = False
    if s.route is not None and s.progress is not None:
        dest, origin = s.route.destination, s.route.origin
        to_go = distance_km(a.latitude, a.longitude, dest.latitude, dest.longitude)
        eta = eta_minutes(to_go, a.ground_speed_kt)
        if (
            rate <= -CLIMB_FPM
            and s.progress >= ARRIVING_FRACTION
            and to_go <= ARRIVING_WITHIN_KM
            and eta is not None
        ):
            route_text = f"ARRIVING {_place(dest.city, dest.code)} ~{max(1, round(eta))} MIN EST"
        elif rate >= CLIMB_FPM and s.progress <= DEPARTED_FRACTION:
            route_text = f"OUT OF {_place(origin.city, origin.code)}"
        else:
            route_text, plain = f"TO {_place(dest.city, dest.code)}", True
    where = f"{distance_text(s.distance_km, units)} {compass_point(s.bearing)}"
    return Status(phase, short, route_text, where, near_airport(s), plain)
