"""Which drawing an aircraft gets: its family, its series and its published dimensions.

A ``Series`` holds the proportions of a group of types that share a fuselage
section, wing and tail (the plain published facts: fuselage depth, span, sweep,
chords, fin height, nacelle size), all in metres. The overall length comes from
the ICAO type, so stretched variants keep the same wing, tail and section on a
longer or shorter tube.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from pixelhub.providers.adsb import Aircraft


class Family(StrEnum):
    NARROWBODY = "narrowbody"
    WIDEBODY = "widebody"
    REGIONAL = "regional"
    TURBOPROP = "turboprop"
    BIZJET = "bizjet"
    HELICOPTER = "helicopter"
    LIGHT = "light"


_FAMILY_CODES: tuple[tuple[Family, str], ...] = (
    (
        Family.WIDEBODY,
        r"^(A3[3-5]\w|A38\w|B7[4-8]\w|B78X|MD11|DC10|IL96|C17|A400|K35R|BLCF|A3ST|E3TF)$",
    ),
    (
        Family.REGIONAL,
        r"^(CRJ\w|E1[3-9]\d|E[2-9]\dE?\d?|E75[LS]|E17\d|E19\d|E290|E295|RJ\d\d|BCS[13]|F70|F100|SU95)$",
    ),
    (
        Family.TURBOPROP,
        r"^(AT[4-7]\w|DH8\w|SF34|JS\d\d|B190|D328|SW4|C130|C30J|P180|BE20|BE30|PC12|C208|DHC6|L410)$",
    ),
    (
        Family.BIZJET,
        r"^(C25\w|C5\d\w|C6\d\w|C68A|C700|GLF\w|GL5T|GL6T|GL7T|GLEX|F2TH|F900|FA[5-8]X|LJ\d\d|CL30|CL35|CL60|E50P|E55P|H25B|PRM1|HDJT|PC24)$",
    ),
    (
        Family.HELICOPTER,
        r"^(EC\d\d|H1[3-9]\d|H160|AS\d\d|A1[0-9]\d|AW\d+|B06|B407|B429|B412|R22|R44|R66|S76|S92|H60|H47|NH90|EH10)$",
    ),
    (
        Family.LIGHT,
        r"^(C1[5-9]\d|C2[0-1]\d|PA\d\d\w?|SR2\d|DA[24]\d|P28\w|BE3\d|M20\w|TB\d\d|DR40|RV\d+)$",
    ),
)
_COMPILED = tuple((family, re.compile(pattern)) for family, pattern in _FAMILY_CODES)

LENGTH_M: dict[str, float] = {
    # Published overall lengths in metres (plain facts), for the fuselage scale.
    "A318": 31.4,
    "A319": 33.8,
    "A19N": 33.8,
    "A320": 37.6,
    "A20N": 37.6,
    "A321": 44.5,
    "A21N": 44.5,
    "B736": 31.2,
    "B737": 33.6,
    "B738": 39.5,
    "B739": 42.1,
    "B37M": 35.6,
    "B38M": 39.5,
    "B39M": 42.2,
    "B752": 47.3,
    "B753": 54.4,
    "BCS1": 35.0,
    "BCS3": 38.7,
    "A332": 58.8,
    "A333": 63.7,
    "A338": 58.8,
    "A339": 63.7,
    "A343": 63.6,
    "A346": 75.3,
    "A359": 66.8,
    "A35K": 73.8,
    "A388": 72.7,
    "B744": 70.7,
    "B748": 76.3,
    "B762": 48.5,
    "B763": 54.9,
    "B764": 61.4,
    "B772": 63.7,
    "B77L": 63.7,
    "B773": 73.9,
    "B77W": 73.9,
    "B788": 56.7,
    "B789": 62.8,
    "B78X": 68.3,
    "MD11": 61.6,
    "DC10": 55.35,
    "C17": 53.0,
    "A400": 45.1,
    "C130": 29.8,
    "C30J": 29.8,
    "CRJ2": 26.8,
    "CRJ7": 32.5,
    "CRJ9": 36.2,
    "CRJX": 39.1,
    "E135": 26.3,
    "E145": 29.9,
    "E170": 29.9,
    "E75L": 31.7,
    "E75S": 31.7,
    "E175": 31.7,
    "E190": 36.2,
    "E195": 38.7,
    "E290": 36.2,
    "E295": 41.5,
    "AT43": 22.7,
    "AT45": 22.7,
    "AT72": 27.2,
    "AT75": 27.2,
    "AT76": 27.2,
    "DH8A": 22.3,
    "DH8C": 25.7,
    "DH8D": 32.8,
    "SF34": 19.7,
    "B190": 17.6,
    "C208": 11.5,
    "PC12": 14.4,
    "C25A": 14.4,
    "C25B": 16.3,
    "C560": 16.9,
    "C56X": 15.8,
    "C68A": 19.4,
    "C700": 22.3,
    "GLF4": 26.9,
    "GLF5": 29.4,
    "GLF6": 30.4,
    "GL5T": 29.5,
    "GL7T": 33.8,
    "GLEX": 30.3,
    "F2TH": 20.2,
    "FA7X": 23.4,
    "FA8X": 24.5,
    "CL35": 20.9,
    "CL60": 20.9,
    "E55P": 15.6,
    "PC24": 16.9,
    "LJ45": 17.7,
    "H25B": 15.6,
    "EC35": 10.2,
    "EC45": 10.2,
    "H135": 10.2,
    "H145": 11.7,
    "R44": 9.0,
    "B06": 9.5,
    "S76": 13.4,
    "S92": 17.1,
    "C172": 8.3,
    "C152": 7.3,
    "C182": 8.8,
    "PA28": 7.3,
    "SR22": 8.0,
    "DA40": 8.0,
}

Nose = Literal["round", "pointed", "smooth", "sharp"]
Winglet = Literal["none", "blended", "raked", "fence"]
Engines = Literal["wing", "rear", "turboprop", "nose", "none"]


@dataclass(frozen=True, slots=True)
class Series:
    """Proportions shared by a group of types, in metres (degrees for angles)."""

    codes: str
    """Regular expression over ICAO type designators."""
    length: float
    """The length drawn when the type is not in ``LENGTH_M``."""
    height: float
    """Fuselage depth."""
    span: float
    sweep: float
    """Leading-edge sweep."""
    root: float
    """Wing chord at the fuselage side."""
    tip: float
    fin: float
    """Fin height above the crown."""
    fin_root: float
    engines: Engines = "wing"
    pods: int = 1
    """Engines visible on the near side."""
    engine_d: float = 2.3
    engine_len: float = 4.4
    engine_lead: float = 0.8
    """Share of the nacelle ahead of the wing's leading edge."""
    fin_sweep: float = 40.0
    fin_taper: float = 0.34
    wing_at: float = 0.31
    """Root leading edge, as a share of the length back from the nose."""
    dihedral: float = 6.0
    nose: float = 1.3
    """Nose taper, in fuselage depths."""
    tail: float = 2.5
    """Tail cone, in fuselage depths."""
    nose_style: Nose = "round"
    winglet: Winglet = "blended"
    winglet_h: float = 2.2
    wing: Literal["low", "high"] = "low"
    t_tail: bool = False
    window_pitch: float = 0.53
    window: tuple[float, float] = (0.24, 0.34)
    """Cabin window width and height."""
    decks: int = 1
    hump: float = 0.0
    """Length of a raised forward upper deck, as a share of the length (0: none)."""
    doors: int = 2
    """Passenger doors on the near side."""
    prop: float = 0.0
    """Propeller diameter."""
    centre_engine: bool = False
    """A straight-through third turbofan mounted in the vertical fin."""
    ramp: bool = False
    """Upswept rear loading ramp, utility doors and no passenger window rows."""
    gear_pod: bool = False
    """A main-gear fairing under the belly (high-wing types)."""


_NARROW = Series("", 38.0, 4.1, 35.8, 27.0, 6.1, 1.6, 6.0, 5.8)
_SERIES: tuple[Series, ...] = (
    # Straight-through tail jets. The shorter DC-10 has no wingtip fence.
    Series(
        r"^DC10$",
        55.35,
        6.05,
        50.39,
        35,
        10.6,
        2.6,
        9.4,
        10.6,
        centre_engine=True,
        engine_d=2.8,
        engine_len=5.1,
        winglet="none",
        wing_at=0.335,
        doors=4,
        nose=1.24,
        fin_sweep=36,
    ),
    Series(
        r"^MD11$",
        61.6,
        6.05,
        51.97,
        35,
        10.6,
        2.5,
        9.4,
        10.6,
        centre_engine=True,
        engine_d=2.9,
        engine_len=5.3,
        winglet="fence",
        winglet_h=3.1,
        wing_at=0.35,
        doors=4,
        nose=1.24,
        fin_sweep=36,
    ),
    # Airlifters. All have a high wing and long undercarriage fairings.
    Series(
        r"^C17$",
        53.0,
        6.8,
        51.75,
        27.5,
        10.4,
        2.5,
        9.2,
        10.5,
        pods=2,
        engine_d=2.7,
        engine_len=5.4,
        engine_lead=0.97,
        wing="high",
        winglet_h=2.4,
        wing_at=0.35,
        dihedral=-2.5,
        fin_sweep=34,
        fin_taper=0.46,
        nose=1.05,
        tail=2.35,
        gear_pod=True,
        ramp=True,
        t_tail=True,
        doors=0,
    ),
    Series(
        r"^A400$",
        45.1,
        5.65,
        42.4,
        18.5,
        7.6,
        2.45,
        8.65,
        9.2,
        engines="turboprop",
        pods=2,
        prop=5.3,
        engine_d=1.95,
        engine_len=6.3,
        engine_lead=0.65,
        wing="high",
        winglet="none",
        wing_at=0.34,
        dihedral=-1.7,
        fin_sweep=34,
        fin_taper=0.49,
        nose=1.25,
        tail=2.45,
        gear_pod=True,
        ramp=True,
        t_tail=True,
        doors=0,
    ),
    Series(
        r"^(C130|C30J)$",
        29.8,
        4.25,
        40.4,
        5.0,
        5.0,
        2.3,
        6.4,
        5.8,
        engines="turboprop",
        pods=2,
        prop=4.1,
        engine_d=1.52,
        engine_len=4.8,
        engine_lead=0.64,
        wing="high",
        winglet="none",
        wing_at=0.36,
        dihedral=1.0,
        fin_sweep=30,
        fin_taper=0.49,
        nose=1.35,
        tail=2.2,
        gear_pod=True,
        ramp=True,
        doors=0,
    ),
    # single-aisle twins
    Series(r"^A(31[89]|32[01]|19N|20N|21N)$", 37.6, 4.14, 35.8, 27.0, 6.1, 1.6, 5.9, 5.8),
    Series(
        r"^B(73\w|3[789]M)$",
        39.5,
        4.01,
        35.8,
        27.5,
        6.0,
        1.3,
        6.9,
        6.6,
        engine_d=2.1,
        engine_len=3.9,
        engine_lead=0.92,
        fin_sweep=38.0,
        nose=1.3,
        nose_style="pointed",
        winglet_h=2.5,
        wing_at=0.32,
    ),
    Series(
        r"^B75\w$",
        47.3,
        4.01,
        38.0,
        28.0,
        6.6,
        1.7,
        7.2,
        7.0,
        engine_d=2.8,
        engine_len=5.0,
        nose=1.5,
        nose_style="pointed",
        wing_at=0.36,
        doors=3,
    ),
    Series(
        r"^BCS[13]$",
        38.7,
        3.7,
        35.1,
        27.0,
        5.6,
        1.4,
        5.9,
        5.6,
        engine_d=2.5,
        engine_len=4.0,
        nose_style="smooth",
        winglet_h=1.8,
        nose=1.5,
    ),
    # regional jets
    Series(
        r"^E(17\d|75[LS]|19\d|290|295)$",
        31.7,
        3.35,
        28.7,
        26.0,
        4.9,
        1.3,
        5.0,
        4.9,
        engine_d=1.95,
        engine_len=3.5,
        nose=1.45,
        nose_style="pointed",
        winglet_h=1.7,
        wing_at=0.33,
    ),
    Series(
        r"^(CRJ\w|E1[34]\d|F70|F100|RJ\d\d)$",
        33.0,
        2.69,
        24.9,
        27.0,
        4.6,
        1.2,
        3.9,
        4.6,
        engines="rear",
        engine_d=1.55,
        engine_len=4.2,
        fin_sweep=44.0,
        fin_taper=0.72,
        nose=1.6,
        tail=2.6,
        nose_style="sharp",
        winglet_h=1.3,
        wing_at=0.43,
        t_tail=True,
        window_pitch=0.79,
        dihedral=3.0,
    ),
    # widebodies
    Series(
        r"^A33\w$",
        63.7,
        5.64,
        60.3,
        30.0,
        10.0,
        2.4,
        8.9,
        8.6,
        engine_d=3.1,
        engine_len=5.8,
        winglet_h=2.4,
        wing_at=0.36,
        doors=4,
        fin_sweep=42.0,
    ),
    Series(
        r"^A34\w$",
        63.6,
        5.64,
        60.3,
        30.0,
        10.0,
        2.4,
        8.9,
        8.6,
        pods=2,
        engine_d=2.4,
        engine_len=4.6,
        winglet_h=2.4,
        wing_at=0.36,
        doors=4,
        fin_sweep=42.0,
    ),
    Series(
        r"^A35\w$",
        66.8,
        6.09,
        64.75,
        32.0,
        10.8,
        2.2,
        8.6,
        8.8,
        engine_d=3.6,
        engine_len=6.0,
        nose=1.45,
        nose_style="smooth",
        winglet="raked",
        winglet_h=2.4,
        wing_at=0.36,
        doors=4,
        fin_sweep=42.0,
        dihedral=7.5,
    ),
    Series(
        r"^A38\w$",
        72.7,
        8.4,
        79.75,
        34.0,
        15.5,
        3.6,
        13.0,
        12.5,
        pods=2,
        engine_d=3.6,
        engine_len=5.4,
        nose=1.05,
        tail=2.0,
        nose_style="smooth",
        winglet="fence",
        winglet_h=2.3,
        wing_at=0.34,
        doors=5,
        decks=2,
        fin_sweep=40.0,
        dihedral=5.5,
    ),
    Series(
        r"^(B74\w|BLCF)$",
        70.7,
        6.9,
        64.4,
        39.0,
        13.0,
        3.4,
        10.0,
        11.0,
        pods=2,
        engine_d=3.0,
        engine_len=4.9,
        nose=1.4,
        tail=2.5,
        nose_style="round",
        winglet="raked",
        winglet_h=1.6,
        wing_at=0.31,
        doors=5,
        hump=0.36,
        fin_sweep=45.0,
        dihedral=6.5,
    ),
    Series(
        r"^B76\w$",
        54.9,
        5.41,
        47.6,
        31.5,
        8.6,
        2.2,
        8.2,
        8.2,
        engine_d=2.8,
        engine_len=5.0,
        nose=1.4,
        nose_style="pointed",
        winglet="none",
        wing_at=0.34,
        doors=3,
        fin_sweep=42.0,
    ),
    Series(
        r"^B77\w$",
        73.9,
        6.2,
        64.8,
        31.6,
        11.5,
        2.4,
        9.4,
        9.8,
        engine_d=3.9,
        engine_len=7.3,
        engine_lead=0.84,
        nose=1.45,
        nose_style="pointed",
        winglet="raked",
        winglet_h=2.0,
        wing_at=0.35,
        doors=4,
        fin_sweep=42.0,
    ),
    Series(
        r"^B78\w$",
        62.8,
        5.94,
        60.1,
        32.2,
        10.6,
        1.9,
        8.6,
        8.8,
        engine_d=3.5,
        engine_len=5.3,
        nose=1.55,
        nose_style="smooth",
        winglet="raked",
        winglet_h=2.6,
        wing_at=0.35,
        doors=4,
        fin_sweep=44.0,
        dihedral=8.5,
    ),
    # turboprops
    Series(
        r"^AT[4-7]\w$",
        27.2,
        2.77,
        27.05,
        3.0,
        2.6,
        1.6,
        4.0,
        4.4,
        engines="turboprop",
        engine_d=1.0,
        engine_len=4.6,
        engine_lead=0.62,
        fin_sweep=36.0,
        fin_taper=0.6,
        nose=1.55,
        tail=3.0,
        nose_style="pointed",
        winglet="none",
        wing="high",
        wing_at=0.4,
        dihedral=0.8,
        t_tail=True,
        window_pitch=0.79,
        prop=3.93,
        gear_pod=True,
    ),
    Series(
        r"^DH8\w$",
        32.8,
        2.69,
        28.4,
        4.0,
        3.3,
        1.4,
        4.4,
        4.6,
        engines="turboprop",
        engine_d=1.5,
        engine_len=7.4,
        engine_lead=0.45,
        fin_sweep=38.0,
        fin_taper=0.62,
        nose=1.6,
        tail=3.2,
        nose_style="pointed",
        winglet="none",
        wing="high",
        wing_at=0.4,
        dihedral=0.8,
        t_tail=True,
        window_pitch=0.79,
        prop=4.11,
    ),
    # business jets: large-cabin first, the rest fall through to the family default
    Series(
        r"^(GLF\w|GL[5-7]T|GLEX|FA[78]X|C700)$",
        29.4,
        2.5,
        28.5,
        30.0,
        5.6,
        1.3,
        4.3,
        4.4,
        engines="rear",
        engine_d=1.5,
        engine_len=4.8,
        fin_sweep=42.0,
        fin_taper=0.7,
        nose=1.9,
        tail=2.8,
        nose_style="sharp",
        winglet_h=1.5,
        wing_at=0.42,
        dihedral=3.5,
        t_tail=True,
        window_pitch=1.7,
        window=(0.66, 0.5),
        doors=1,
    ),
    # light aircraft with the wing under the cabin (the family default has it on top)
    Series(
        r"^(PA\d\d\w?|P28\w|SR2\d|DA[24]\d|M20\w|BE3\d|TB\d\d|DR40|RV\d+)$",
        8.0,
        1.3,
        11.0,
        0.0,
        1.6,
        1.3,
        1.3,
        1.4,
        engines="nose",
        winglet="none",
        wing="low",
        prop=1.9,
        doors=0,
    ),
)
_COMPILED_SERIES = tuple((re.compile(s.codes), s) for s in _SERIES)

DEFAULT: dict[Family, Series] = {
    Family.NARROWBODY: _NARROW,
    Family.WIDEBODY: Series(
        "",
        64.0,
        5.8,
        60.5,
        31.0,
        10.2,
        2.3,
        8.9,
        8.7,
        engine_d=3.2,
        engine_len=5.6,
        nose=1.4,
        winglet_h=2.4,
        wing_at=0.36,
        doors=4,
        fin_sweep=42.0,
    ),
    Family.REGIONAL: next(s for s in _SERIES if "CRJ" in s.codes),
    Family.TURBOPROP: Series(
        "",
        27.0,
        2.7,
        27.0,
        3.0,
        2.6,
        1.5,
        4.0,
        4.4,
        engines="turboprop",
        engine_d=1.0,
        engine_len=4.8,
        engine_lead=0.6,
        fin_sweep=36.0,
        fin_taper=0.6,
        nose=1.6,
        tail=3.0,
        nose_style="pointed",
        winglet="none",
        wing="high",
        wing_at=0.4,
        dihedral=0.8,
        t_tail=True,
        window_pitch=0.79,
        prop=3.9,
        gear_pod=True,
    ),
    Family.BIZJET: Series(
        "",
        20.0,
        2.2,
        20.0,
        26.0,
        4.0,
        1.1,
        3.2,
        3.4,
        engines="rear",
        engine_d=1.25,
        engine_len=3.6,
        fin_sweep=44.0,
        fin_taper=0.7,
        nose=1.8,
        tail=2.6,
        nose_style="sharp",
        winglet_h=1.2,
        wing_at=0.42,
        dihedral=3.5,
        t_tail=True,
        window_pitch=1.35,
        window=(0.5, 0.42),
        doors=1,
    ),
    Family.HELICOPTER: Series("", 12.0, 2.2, 10.4, 0.0, 0.0, 0.0, 0.0, 0.0, engines="none"),
    Family.LIGHT: Series(
        "",
        8.3,
        1.3,
        11.0,
        0.0,
        1.63,
        1.1,
        1.5,
        1.4,
        engines="nose",
        winglet="none",
        wing="high",
        prop=1.9,
        doors=0,
    ),
}
FAMILY_LENGTH: dict[Family, float] = {family: s.length for family, s in DEFAULT.items()}


def family_for(aircraft: Aircraft) -> Family:
    """The family from the ICAO type designator, else from the ADS-B category."""
    code = (aircraft.type_code or "").upper()
    for family, pattern in _COMPILED:
        if pattern.match(code):
            return family
    category = aircraft.category or ""
    if category == "A7":
        return Family.HELICOPTER
    if category in {"A1", "B1", "B4"}:
        return Family.LIGHT
    if category == "A2":
        return Family.BIZJET
    if category == "A5":
        return Family.WIDEBODY
    return Family.NARROWBODY


@dataclass(frozen=True, slots=True)
class Profile:
    """One drawing: a series drawn at a type's length. Hashable (the sprite cache key)."""

    family: Family
    length_m: float
    series: Series

    @property
    def d(self) -> float:
        """Fuselage depth, in fuselage lengths."""
        return self.series.height / self.length_m

    @property
    def pods(self) -> int:
        return self.series.pods

    @property
    def engines(self) -> Engines:
        return self.series.engines

    @property
    def t_tail(self) -> bool:
        return self.series.t_tail


BASE: dict[Family, Profile] = {
    family: Profile(family, series.length, series) for family, series in DEFAULT.items()
}


def series_for(code: str, family: Family) -> Series:
    for pattern, series in _COMPILED_SERIES:
        if pattern.match(code):
            return series
    if family is Family.REGIONAL:  # unknown regional jets carry their engines under the wing
        return next(s for s in _SERIES if "E(17" in s.codes)
    return DEFAULT[family]


def profile_for(aircraft: Aircraft) -> Profile:
    """The drawing for an aircraft: its series, at its type's published length when known."""
    family = family_for(aircraft)
    code = (aircraft.type_code or "").upper()
    series = series_for(code, family) if code else DEFAULT[family]
    return Profile(family, LENGTH_M.get(code, series.length), series)
