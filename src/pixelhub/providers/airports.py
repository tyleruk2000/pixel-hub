"""A compact airport table: large and medium airports with an ICAO code, from OurAirports.

OurAirports releases its data into the public domain. ``scripts/build_airports.py``
keeps ICAO, IATA, name, municipality, position, elevation and the true heading of
each open hard runway of 3 000 ft or more (about 5 000 airports, 170 kB gzipped).
Loaded once, on first use.
"""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass
from functools import cache
from importlib import resources

from pixelhub.providers.geo import distance_km

AIRPORT_CODE = re.compile(r"^(?:[A-Z]{4}|[A-Z]{3})$")
"""ICAO (four letters) or IATA (three)."""
SOURCE = "OurAirports (public domain)"


@dataclass(frozen=True, slots=True)
class Runway:
    ends: tuple[str, str]
    """Designators of the two ends, low first: ``("09L", "27R")``."""
    heading: float
    """True heading from the low end (``ends[0]``), degrees."""

    def end_for(self, track: float) -> tuple[str, float]:
        """The end an aircraft flying ``track`` lines up with, and how far off (0-90 deg)."""
        off = abs((track - self.heading + 180.0) % 360.0 - 180.0)
        return (self.ends[0], off) if off <= 90 else (self.ends[1], 180.0 - off)  # noqa: PLR2004


@dataclass(frozen=True, slots=True)
class AirportInfo:
    icao: str
    iata: str | None
    name: str
    city: str | None
    latitude: float
    longitude: float
    elevation_ft: int | None
    runways: tuple[Runway, ...]

    @property
    def code(self) -> str:
        """IATA when there is one (what passengers know), else ICAO."""
        return self.iata or self.icao


def _runway(text: str) -> Runway:
    ends, heading = text.split("@")
    low, high = ends.split("/")
    return Runway((low, high), float(heading))


def _parse(line: str) -> AirportInfo:
    icao, iata, name, city, lat, lon, elevation, strips = line.split("\t")
    return AirportInfo(
        icao=icao,
        iata=iata or None,
        name=name,
        city=city or None,
        latitude=float(lat),
        longitude=float(lon),
        elevation_ft=int(float(elevation)) if elevation else None,
        runways=tuple(_runway(s) for s in strips.split()),
    )


@cache
def _table() -> tuple[tuple[AirportInfo, ...], dict[str, AirportInfo]]:
    raw = resources.files("pixelhub.providers").joinpath("data/airports.tsv.gz").read_bytes()
    rows = [line for line in gzip.decompress(raw).decode().splitlines() if line[:1] != "#"]
    airports = tuple(_parse(line) for line in rows if line)
    index: dict[str, AirportInfo] = {}
    for a in airports:
        index.setdefault(a.icao, a)
    for a in airports:
        if a.iata:
            index.setdefault(a.iata, a)
    return airports, index


def find_airport(code: str) -> AirportInfo | None:
    """The airport with this ICAO (``EGLL``) or IATA (``LHR``) code, or None."""
    return _table()[1].get(code.strip().upper())


def airports_near(latitude: float, longitude: float, km: float) -> tuple[AirportInfo, ...]:
    """Airports within ``km`` of a point, nearest first."""
    found = [
        (distance_km(latitude, longitude, a.latitude, a.longitude), a)
        for a in _table()[0]
        if abs(a.latitude - latitude) < km / 100.0 + 0.1
    ]
    return tuple(a for d, a in sorted(found, key=lambda pair: pair[0]) if d <= km)
