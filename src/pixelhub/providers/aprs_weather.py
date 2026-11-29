"""APRS weather data (APRS 1.0.1 chapter 12), converted to metric.

Weather data is a run of one-letter fields with fixed-width values: ``c`` wind
direction, ``s`` sustained wind (mph), ``g`` gust (mph), ``t`` temperature (F),
``r``/``p``/``P`` rain in the last hour / 24 hours / since midnight (hundredths
of an inch), ``h`` humidity (%, ``00`` = 100 %), ``b`` pressure (tenths of hPa),
``L``/``l`` luminosity (W/m², below / from 1000) and ``#`` a raw rain counter.
Dots or spaces mean "no reading". In a positioned report the ``ddd/sss`` data
extension replaces ``c`` and ``s``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

MPH_MS = 0.44704
KMH_MS = 1 / 3.6
HUNDREDTH_INCH_MM = 0.254

_FIELDS = {
    "c": 3,
    "s": 3,
    "g": 3,
    "t": 3,
    "r": 3,
    "p": 3,
    "P": 3,
    "h": 2,
    "b": 5,
    "L": 3,
    "l": 3,
    "#": 3,
}
_WIND_EXT = re.compile(r"^([0-9. ]{3})/([0-9. ]{3})")


@dataclass(frozen=True, slots=True)
class Weather:
    wind_direction: int | None = None
    wind_speed_ms: float | None = None
    gust_ms: float | None = None
    temperature_c: float | None = None
    humidity: int | None = None
    pressure_hpa: float | None = None
    rain_1h_mm: float | None = None
    rain_24h_mm: float | None = None
    rain_midnight_mm: float | None = None
    luminosity: int | None = None

    def with_wind(self, direction: int | None, speed_kmh: float | None) -> Weather:
        """Wind from a compressed position's course/speed bytes."""
        return replace(
            self,
            wind_direction=direction,
            wind_speed_ms=None if speed_kmh is None else speed_kmh * KMH_MS,
        )

    @property
    def empty(self) -> bool:
        return self == Weather()


def _number(text: str) -> int | None:
    stripped = text.strip()
    if not stripped or set(stripped) <= {"."}:
        return None
    try:
        return int(stripped)
    except ValueError:
        return None


def parse_weather(
    text: str, *, positionless: bool, compressed: bool = False
) -> tuple[Weather, str]:
    """Weather fields at the start of ``text``; returns the reading and what follows."""
    values: dict[str, int | None] = {}
    rest = text
    if not positionless and not compressed and (m := _WIND_EXT.match(rest)):
        values["c"], values["s"] = _number(m.group(1)), _number(m.group(2))
        rest = rest[7:]
    while rest and rest[0] in _FIELDS:
        letter = rest[0]
        width = _FIELDS[letter]
        if letter == "t" and rest[1:2] == "-":
            chunk = rest[1 : width + 1]
        else:
            chunk = rest[1 : width + 1]
        if len(chunk) < width or not re.fullmatch(r"-?[0-9]*[0-9. ]*", chunk):
            break
        if letter in values and letter not in ("s",):
            break  # a repeated letter ends the data (e.g. "s" snow after wind)
        values[letter] = _number(chunk)
        rest = rest[width + 1 :]
    return _build(values), rest


def _build(v: dict[str, int | None]) -> Weather:
    def scaled(key: str, factor: float) -> float | None:
        raw = v.get(key)
        return None if raw is None else raw * factor

    temp_f = v.get("t")
    humidity = v.get("h")
    if humidity == 0:
        humidity = 100
    lum = v.get("L")
    if lum is None and v.get("l") is not None:
        lum = (v["l"] or 0) + 1000
    pressure = v.get("b")
    direction = v.get("c")
    return Weather(
        wind_direction=direction if direction is not None and 0 <= direction <= 360 else None,  # noqa: PLR2004
        wind_speed_ms=scaled("s", MPH_MS),
        gust_ms=scaled("g", MPH_MS),
        temperature_c=None if temp_f is None else (temp_f - 32) * 5 / 9,
        humidity=humidity if humidity is None or 0 < humidity <= 100 else None,  # noqa: PLR2004
        pressure_hpa=None if not pressure else pressure / 10,
        rain_1h_mm=scaled("r", HUNDREDTH_INCH_MM),
        rain_24h_mm=scaled("p", HUNDREDTH_INCH_MM),
        rain_midnight_mm=scaled("P", HUNDREDTH_INCH_MM),
        luminosity=lum,
    )
