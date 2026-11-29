"""The sky over the location: which aircraft are in range, how far, which way.

Pure functions of a ``Traffic`` value and the settings, shared by ``render``,
``update`` and ``state`` of the aircraft app.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pixelhub.apps.aircraft_art import Silhouette
from pixelhub.providers.adsb import Aircraft, Traffic
from pixelhub.providers.adsb_routes import Route
from pixelhub.providers.airlines import airline_for
from pixelhub.providers.geo import KM_PER_NM, bearing_deg, distance_km

Units = Literal["metric", "imperial"]
FEET_PER_M = 3.28084
ROUTE_SLACK = 1.25
"""A route fits when going via the aircraft is at most this much longer than direct..."""
ROUTE_SLACK_KM = 60.0
"""...plus this, for departures and arrivals that start off-line."""
MIN_ROUTE_KM = 50.0


@dataclass(frozen=True, slots=True)
class Filters:
    radius_km: float
    min_altitude_ft: int | None = None
    max_altitude_ft: int | None = None
    hide_ground: bool = True
    max_seen_s: float | None = None
    """Drop aircraft whose position was older than this when the source answered."""

    def admits(self, aircraft: Aircraft) -> bool:
        seen = aircraft.seen_s
        if self.max_seen_s is not None and seen is not None and seen > self.max_seen_s:
            return False
        if aircraft.on_ground:
            return not self.hide_ground
        alt = aircraft.altitude_ft
        if self.min_altitude_ft is not None and (alt is None or alt < self.min_altitude_ft):
            return False
        return self.max_altitude_ft is None or alt is None or alt <= self.max_altitude_ft


@dataclass(frozen=True, slots=True)
class Sighting:
    """One aircraft as seen from the location."""

    aircraft: Aircraft
    distance_km: float
    bearing: float
    airline: str | None
    route: Route | None
    progress: float | None
    """Fraction of the route flown, when the route fits the aircraft's position."""

    @property
    def label(self) -> str:
        a = self.aircraft
        return a.callsign or a.registration or a.hex.upper()


@dataclass(frozen=True, slots=True)
class Sky:
    in_range: tuple[Sighting, ...]
    """Nearest first."""
    beyond: tuple[Sighting, ...]
    """Admitted by the filters but outside the radius (nearest first)."""


def route_progress(route: Route, latitude: float, longitude: float) -> float | None:
    """How far along ``route`` the aircraft is, or None if the route does not fit."""
    o, d = route.origin, route.destination
    direct = distance_km(o.latitude, o.longitude, d.latitude, d.longitude)
    flown = distance_km(o.latitude, o.longitude, latitude, longitude)
    to_go = distance_km(latitude, longitude, d.latitude, d.longitude)
    if direct < MIN_ROUTE_KM or flown + to_go > direct * ROUTE_SLACK + ROUTE_SLACK_KM:
        return None
    return flown / (flown + to_go)


def sky(traffic: Traffic, latitude: float, longitude: float, filters: Filters) -> Sky:
    sightings = []
    for a in traffic.aircraft:
        if not filters.admits(a):
            continue
        route = traffic.route(a.callsign)
        progress = route_progress(route, a.latitude, a.longitude) if route else None
        sightings.append(
            Sighting(
                aircraft=a,
                distance_km=distance_km(latitude, longitude, a.latitude, a.longitude),
                bearing=bearing_deg(latitude, longitude, a.latitude, a.longitude),
                airline=airline_for(a.callsign) or (route.airline if route else None),
                route=route if progress is not None else None,
                progress=progress,
            )
        )
    sightings.sort(key=lambda s: (s.distance_km, s.aircraft.hex))
    near = tuple(s for s in sightings if s.distance_km <= filters.radius_km)
    return Sky(near, tuple(s for s in sightings if s.distance_km > filters.radius_km))


def silhouette_for(aircraft: Aircraft) -> Silhouette:
    category = aircraft.category or ""
    if category == "A7":
        return Silhouette.HELICOPTER
    if aircraft.military:
        return Silhouette.MILITARY
    if category in {"A1", "B1", "B4", "B6"}:
        return Silhouette.LIGHT
    return Silhouette.AIRLINER


# -- units ---------------------------------------------------------------------------------


def to_km(value: float, units: Units) -> float:
    """A distance setting (km, or nautical miles with imperial units) in km."""
    return value * KM_PER_NM if units == "imperial" else value


def to_feet(value: int | None, units: Units) -> int | None:
    """An altitude setting (m, or ft with imperial units) in feet."""
    if value is None:
        return None
    return value if units == "imperial" else round(value * FEET_PER_M)


def distance_text(km: float, units: Units) -> str:
    value, unit = (km / KM_PER_NM, "NM") if units == "imperial" else (km, "KM")
    return f"{value:.1f}{unit}" if round(value, 1) < 10 else f"{value:.0f}{unit}"  # noqa: PLR2004


def altitude_text(feet: int | None, units: Units, *, unit: bool = True) -> str | None:
    if feet is None:
        return None
    if units == "imperial":
        return f"{feet}FT" if unit else str(feet)
    metres = round(feet / FEET_PER_M / 10) * 10
    return f"{metres}M" if unit else str(metres)


def radius_text(radius: float, units: Units, *, spaced: bool = False) -> str:
    """``25KM`` for LED screens; ``spaced``: ``25 km`` for high-resolution pages."""
    unit = "NM" if units == "imperial" else "KM"
    return f"{radius:g} {unit.lower()}" if spaced else f"{radius:g}{unit}"
