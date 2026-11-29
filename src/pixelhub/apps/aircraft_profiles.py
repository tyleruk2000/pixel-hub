"""PixelHub's own side-elevation aircraft drawings for high-resolution screens.

Generic profiles by type family, in the manner of fleet charts and technical
profile art: level side elevations with restrained proportions taken from
published dimensions (plain facts: fuselage fineness, nose and tail-cone shape,
fin height and sweep, wing and engine placement), drawn from smooth curves.
Fuselage length follows the ICAO type where the type is known, so an A321 is
longer than an A319.

Colour: a white-to-light-grey fuselage with soft shading, a hairline edge, a
thin window line, and the airline accent used sparingly (fin and a thin
cheatline, at reduced saturation; neutral grey-blue for unknown operators).
Paper: a clean hairline drawing with light hatching on the fin and nacelles.
No logos, no livery patterns. Images are RGBA and cached.

Coordinates: x runs 0 (tail) to 1 (nose) along the fuselage; y is in fuselage
lengths, down positive, with the fuselage centre line at 0.
"""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from PIL import Image, ImageChops, ImageDraw, ImageOps

from pixelhub.sdk.vector import Pattern, mix, pattern_mask

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.providers.adsb import Aircraft
    from pixelhub.render import RGB

Pt = tuple[float, float]
SUPERSAMPLE = 4
MARGIN = 0.03
"""Room around the drawing, in fuselage lengths."""
NEUTRAL_FIN: RGB = (104, 118, 140)
SKIN_TOP: RGB = (250, 251, 252)
SKIN_MID: RGB = (236, 238, 242)
SKIN_LOW: RGB = (196, 201, 209)
EDGE: RGB = (138, 145, 156)
GLASS: RGB = (40, 48, 60)
WINDOWS: RGB = (88, 98, 114)
METAL: RGB = (188, 193, 201)
METAL_DARK: RGB = (122, 128, 138)
INK: RGB = (0, 0, 0)
PAPER: RGB = (255, 255, 255)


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
    "C172": 8.3,
    "C152": 7.3,
    "C182": 8.8,
    "PA28": 7.3,
    "SR22": 8.0,
    "DA40": 8.0,
}
FAMILY_LENGTH: dict[Family, float] = {
    Family.NARROWBODY: 38.0,
    Family.WIDEBODY: 64.0,
    Family.REGIONAL: 33.0,
    Family.TURBOPROP: 27.0,
    Family.BIZJET: 24.0,
    Family.HELICOPTER: 12.0,
    Family.LIGHT: 8.3,
}
FOUR_ENGINES = re.compile(r"^(A34\w|A38\w|B74\w|BLCF|E3TF|K35R)$")
REAR_ENGINES = re.compile(r"^(CRJ\w|E1[34]\d|E135|E145|F70|F100|RJ\d\d)$")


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
    """Proportions of one drawing, in fuselage lengths (``d`` is the fuselage depth)."""

    family: Family
    length_m: float
    d: float
    nose: float
    """Length of the nose taper."""
    tail: float
    """Length of the tail cone."""
    fin: float
    """Fin height above the crown, in fuselage depths."""
    fin_chord: float
    engines: Literal["wing", "rear", "turboprop", "nose", "none"]
    wing: Literal["low", "high"] = "low"
    t_tail: bool = False
    pods: int = 1
    """Engines visible on the near side."""
    window_pitch_m: float = 0.53
    window_h: float = 0.09
    """Window height in fuselage depths."""
    winglet: bool = True
    nacelle: float = 0.29
    """Nacelle radius in fuselage depths."""


BASE: dict[Family, Profile] = {
    Family.NARROWBODY: Profile(Family.NARROWBODY, 38.0, 0.105, 0.085, 0.21, 1.18, 0.16, "wing"),
    Family.WIDEBODY: Profile(
        Family.WIDEBODY, 64.0, 0.088, 0.075, 0.2, 1.25, 0.14, "wing", nacelle=0.33
    ),
    Family.REGIONAL: Profile(
        Family.REGIONAL,
        33.0,
        0.082,
        0.085,
        0.24,
        1.5,
        0.15,
        "rear",
        t_tail=True,
        nacelle=0.25,
        window_pitch_m=0.51,
        winglet=True,
    ),
    Family.TURBOPROP: Profile(
        Family.TURBOPROP,
        27.0,
        0.105,
        0.075,
        0.24,
        1.35,
        0.16,
        "turboprop",
        wing="high",
        t_tail=True,
        window_pitch_m=0.76,
        nacelle=0.2,
        winglet=False,
    ),
    Family.BIZJET: Profile(
        Family.BIZJET,
        24.0,
        0.09,
        0.13,
        0.27,
        1.45,
        0.17,
        "rear",
        t_tail=True,
        nacelle=0.27,
        window_pitch_m=1.05,
        window_h=0.22,
    ),
    Family.HELICOPTER: Profile(Family.HELICOPTER, 12.0, 0.2, 0.0, 0.0, 0.0, 0.0, "none"),
    Family.LIGHT: Profile(
        Family.LIGHT,
        8.3,
        0.14,
        0.12,
        0.42,
        1.0,
        0.16,
        "nose",
        wing="high",
        winglet=False,
        window_pitch_m=0.9,
        window_h=0.35,
    ),
}


def profile_for(aircraft: Aircraft) -> Profile:
    """The drawing for an aircraft: its family, scaled to its type's length when known."""
    family = family_for(aircraft)
    base = BASE[family]
    code = (aircraft.type_code or "").upper()
    length = LENGTH_M.get(code, FAMILY_LENGTH[family])
    changes: dict[str, object] = {"length_m": length}
    if family in {Family.NARROWBODY, Family.WIDEBODY, Family.REGIONAL, Family.BIZJET}:
        # Fuselage diameter is roughly fixed within a family: longer variants are slimmer.
        changes["d"] = base.d * FAMILY_LENGTH[family] / length
    if code.startswith("A38"):
        changes["d"] = 0.105  # the full-length upper deck
    if FOUR_ENGINES.match(code):
        changes["pods"] = 2
    if family is Family.REGIONAL and not REAR_ENGINES.match(code):
        changes.update(engines="wing", t_tail=False, fin=1.3, nacelle=0.3)
    return replace(base, **changes)  # type: ignore[arg-type]


# -- geometry ------------------------------------------------------------------------------------


def bezier(p0: Pt, p1: Pt, p2: Pt, p3: Pt, n: int = 18) -> list[Pt]:
    """A cubic Bezier curve sampled at ``n`` + 1 points."""
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append(
            (
                u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1],
            )
        )
    return out


def fuselage(p: Profile) -> list[Pt]:
    """The fuselage outline: crown, nose, belly and the upswept tail cone."""
    d, n, t = p.d, p.nose, p.tail
    top, bottom = -d / 2, d / 2
    tip_y = d * 0.06 if p.family is not Family.LIGHT else -d * 0.05
    pts: list[Pt] = [(0.0, -d * 0.3)]
    pts += bezier((0.0, -d * 0.3), (t * 0.35, -d * 0.42), (t * 0.65, top), (t, top))[1:]
    pts += [(1 - n, top)]
    pts += bezier((1 - n, top), (1 - n * 0.45, top), (1 - n * 0.06, -d * 0.3), (1, tip_y))[1:]
    pts += bezier(
        (1, tip_y), (1 - n * 0.03, d * 0.36), (1 - n * 0.5, bottom), (1 - n * 1.15, bottom)
    )[1:]
    pts += [(t * 1.15, bottom)]
    pts += bezier((t * 1.15, bottom), (t * 0.6, bottom), (t * 0.25, d * 0.02), (0.0, -d * 0.16))[1:]
    return pts


def fuselage_y(p: Profile, x: float, *, top: bool) -> float:
    """The outline's y at ``x`` (top or bottom edge), from the sampled outline."""
    pts = fuselage(p)
    best = min((pt for pt in pts if (pt[1] < 0) == top), key=lambda pt: abs(pt[0] - x))
    return best[1]


def fin(p: Profile) -> list[Pt]:
    d = p.d
    crown = -d / 2
    h = d * p.fin
    root_le = 0.02 + p.fin_chord
    sweep = h * (0.85 if p.t_tail else 0.8)
    tip_le = root_le - sweep
    tip_te = tip_le - p.fin_chord * (0.62 if p.t_tail else 0.5)
    pts: list[Pt] = [(0.015, crown + d * 0.06), (tip_te, crown - h), (tip_le, crown - h)]
    # leading edge, ending in a dorsal fillet that blends into the crown
    pts += bezier(
        (tip_le, crown - h),
        (root_le - sweep * 0.25, crown - h * 0.25),
        (root_le + 0.01, crown - h * 0.04),
        (root_le + p.fin_chord * 0.5, crown + d * 0.01),
        12,
    )[1:]
    return pts


def tailplane(p: Profile) -> list[Pt]:
    d = p.d
    if p.t_tail:
        y = -d / 2 - d * p.fin
        tip_le = 0.02 + p.fin_chord - d * p.fin * 0.85
        return [
            (tip_le + 0.02, y + d * 0.02),
            (tip_le - 0.075, y - d * 0.06),
            (tip_le - 0.09, y - d * 0.04),
            (tip_le - 0.035, y + d * 0.07),
        ]
    return [(0.135, -d * 0.02), (0.035, -d * 0.16), (0.006, -d * 0.13), (0.1, d * 0.05)]


def wing(p: Profile) -> tuple[list[Pt], list[Pt] | None]:
    """The near wing seen edge-on, and its winglet (if any)."""
    d = p.d
    if p.wing == "high":
        x0 = 0.5 if p.family is not Family.LIGHT else 0.48
        chord = 0.12 if p.family is not Family.LIGHT else 0.19
        y = -d / 2
        return [
            (x0 + chord * 0.5, y - d * 0.05),
            (x0 + chord * 0.45, y - d * 0.2),
            (x0 - chord * 0.5, y - d * 0.15),
            (x0 - chord * 0.5, y - d * 0.02),
        ], None
    le = 0.6 if p.engines != "rear" else 0.57
    chord = 0.19 if p.family is not Family.BIZJET else 0.2
    sweep = 0.11 if p.family is not Family.REGIONAL else 0.09
    root_y, tip_y = d * 0.36, d * 0.08
    shape = [
        (le, root_y - d * 0.05),
        (le - sweep, tip_y),
        (le - sweep - chord * 0.32, tip_y + d * 0.03),
        (le - chord, root_y + d * 0.04),
    ]
    if not p.winglet:
        return shape, None
    tx = le - sweep - chord * 0.18
    let = [
        (tx + 0.008, tip_y + d * 0.02),
        (tx - 0.006, tip_y - d * 0.3),
        (tx - 0.018, tip_y - d * 0.28),
        (tx - 0.014, tip_y + d * 0.04),
    ]
    return shape, let


def nacelle(cx0: float, cx1: float, cy: float, r: float) -> list[Pt]:
    """A turbofan nacelle from exhaust (cx0) to intake (cx1): round lip, tapering aft."""
    lip = (cx1 - cx0) * 0.12
    pts = bezier(
        (cx1 - lip, cy - r),
        (cx1, cy - r * 0.98),
        (cx1 + lip * 0.25, cy - r * 0.6),
        (cx1 + lip * 0.25, cy),
        8,
    )
    pts += bezier(
        (cx1 + lip * 0.25, cy),
        (cx1 + lip * 0.25, cy + r * 0.6),
        (cx1, cy + r * 0.98),
        (cx1 - lip, cy + r),
        8,
    )[1:]
    pts += [
        (cx0 + (cx1 - cx0) * 0.2, cy + r * 0.8),
        (cx0, cy + r * 0.62),
        (cx0, cy - r * 0.62),
        (cx0 + (cx1 - cx0) * 0.2, cy - r * 0.8),
    ]
    return pts


@dataclass(frozen=True, slots=True)
class Engine:
    body: list[Pt]
    lip: tuple[float, float, float]
    """Intake: x, centre y, radius."""
    exhaust: list[Pt]
    pylon: list[Pt] | None


def engines(p: Profile) -> list[Engine]:
    d = p.d
    r = d * p.nacelle
    out: list[Engine] = []
    if p.engines == "wing":
        for i in reversed(range(p.pods)):
            back = i * 0.075
            x1 = (0.655 if p.family is Family.WIDEBODY else 0.645) - back
            length = r * 4.4
            cy = d * 0.58 - i * d * 0.12
            x0 = x1 - length
            body = nacelle(x0, x1, cy, r)
            exhaust = [(x0, cy - r * 0.45), (x0 - r * 0.8, cy), (x0, cy + r * 0.45)]
            pylon = [
                (x1 - length * 0.15, cy - r * 0.9),
                (x0 - length * 0.15, d * 0.3),
                (x0 - length * 0.45, d * 0.36),
                (x0 + length * 0.3, cy - r * 0.9),
            ]
            out.append(Engine(body, (x1 - (x1 - x0) * 0.04, cy, r), exhaust, pylon))
    elif p.engines == "rear":
        length = r * 5.0
        x1 = p.tail + length * 0.62
        x0 = x1 - length
        cy = -d * 0.3
        body = nacelle(x0, x1, cy, r)
        exhaust = [(x0, cy - r * 0.45), (x0 - r * 0.7, cy), (x0, cy + r * 0.45)]
        pylon = [
            (x0 + length * 0.35, cy + r * 0.85),
            (x0 + length * 0.75, cy + r * 0.85),
            (x0 + length * 0.7, -d * 0.02),
            (x0 + length * 0.4, -d * 0.02),
        ]
        out.append(Engine(body, (x1 - (x1 - x0) * 0.04, cy, r), exhaust, pylon))
    elif p.engines == "turboprop":
        x1, x0, cy = 0.64, 0.42, -d * 0.4
        body = bezier(
            (x1, cy - r * 0.55), (x1 - 0.02, cy - r), (x1 - 0.06, cy - r), (x1 - 0.09, cy - r), 8
        )
        body += [(x0, cy - r * 0.5), (x0, cy + r * 0.4)]
        body += bezier(
            (x1 - 0.09, cy + r), (x1 - 0.06, cy + r), (x1 - 0.02, cy + r), (x1, cy + r * 0.55), 8
        )
        out.append(Engine(body, (x1, cy, r * 0.55), [], None))
    return out


def extent(p: Profile) -> tuple[float, float, float, float]:
    """Bounding box of the drawing (x0, y0, x1, y1) in fuselage lengths, with margins."""
    if p.family is Family.HELICOPTER:
        return (-0.02, -0.16, 1.04, 0.16)
    d = p.d
    top = -d / 2 - d * p.fin - (d * 0.08 if p.t_tail else 0)
    bottom = d * 0.58 + d * p.nacelle if p.engines == "wing" else d * 0.62
    if p.engines == "turboprop":
        bottom = max(bottom, -d * 0.4 + d * 0.75)
        top = min(top, -d * 0.4 - d * 0.75)
    if p.engines == "nose":
        top, bottom = min(top, -d * 0.72), max(bottom, d * 0.9)
    return (
        -0.025 - MARGIN,
        top - MARGIN,
        1.0 + (0.03 if p.engines == "nose" else 0) + MARGIN,
        bottom + MARGIN,
    )


def aspect(p: Profile) -> float:
    x0, y0, x1, y1 = extent(p)
    return (y1 - y0) / (x1 - x0)


def fit_length(p: Profile, width: int, height: int) -> int:
    """The fuselage length in pixels at which the drawing fits ``width`` x ``height``."""
    x0, y0, x1, y1 = extent(p)
    return max(8, int(min(width / (x1 - x0), height / (y1 - y0))))


# -- drawing -------------------------------------------------------------------------------------


class _Canvas:
    """Draws profile geometry on a (supersampled) RGBA image."""

    def __init__(self, p: Profile, length_px: int, *, paper: bool) -> None:
        self.p = p
        self.paper = paper
        self.ss = 1 if paper else SUPERSAMPLE
        x0, y0, x1, y1 = extent(p)
        self.scale = length_px * self.ss
        self.ox, self.oy = -x0 * self.scale, -y0 * self.scale
        size = (
            math.ceil((x1 - x0) * length_px) * self.ss,
            math.ceil((y1 - y0) * length_px) * self.ss,
        )
        self.image = Image.new("RGBA", size, (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.hair = max(1, self.ss)

    def xy(self, pts: Sequence[Pt]) -> list[Pt]:
        return [(self.ox + x * self.scale, self.oy + y * self.scale) for x, y in pts]

    def mask(self, pts: Sequence[Pt]) -> Image.Image:
        m = Image.new("L", self.image.size)
        ImageDraw.Draw(m).polygon(self.xy(pts), fill=255)
        return m

    def fill(self, pts: Sequence[Pt], colour: RGB, alpha: int = 255) -> None:
        self.draw.polygon(self.xy(pts), fill=(*colour, alpha))

    def shade(self, pts: Sequence[Pt], stops: Sequence[tuple[float, RGB]]) -> None:
        """Fill with a vertical gradient spanning the shape's own height."""
        xy = self.xy(pts)
        ys = [y for _, y in xy]
        y0, y1 = int(min(ys)), int(max(ys)) + 1
        column = Image.new("RGB", (1, max(1, y1 - y0)))
        column.putdata([_stop(stops, i / max(1, y1 - y0 - 1)) for i in range(y1 - y0)])
        band = Image.new("RGBA", self.image.size, (0, 0, 0, 0))
        band.paste(column.resize((self.image.width, y1 - y0)), (0, y0))
        self.image.paste(band, (0, 0), self.mask(pts))

    def hatch(self, pts: Sequence[Pt], pattern: Pattern) -> None:
        m = ImageChops.multiply(self.mask(pts), pattern_mask(pattern, *self.image.size, (0, 0)))
        self.image.paste((*INK, 255), (0, 0), m)

    def edge(
        self, pts: Sequence[Pt], colour: RGB, *, closed: bool = True, width: float = 1.0
    ) -> None:
        xy = self.xy(pts)
        if closed:
            xy = [*xy, xy[0]]
        self.draw.line(
            xy, fill=(*colour, 255), width=max(1, round(self.hair * width)), joint="curve"
        )

    def line(self, a: Pt, b: Pt, colour: RGB, width: float = 1.0, alpha: int = 255) -> None:
        self.draw.line(
            self.xy([a, b]), fill=(*colour, alpha), width=max(1, round(self.hair * width))
        )

    def ellipse(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        *,
        colour: RGB,
        alpha: int = 255,
        outline: bool = False,
    ) -> None:
        (x0, y0), (x1, y1) = self.xy([(cx - rx, cy - ry), (cx + rx, cy + ry)])
        if outline:
            self.draw.ellipse((x0, y0, x1, y1), outline=(*colour, alpha), width=self.hair)
        else:
            self.draw.ellipse((x0, y0, x1, y1), fill=(*colour, alpha))

    def done(self) -> Image.Image:
        if self.ss == 1:
            return self.image
        return self.image.convert("RGBa").reduce(self.ss).convert("RGBA")


def _stop(stops: Sequence[tuple[float, RGB]], t: float) -> RGB:
    for (p0, c0), (p1, c1) in itertools.pairwise(stops):
        if t <= p1:
            return mix(c0, c1, 0 if p1 == p0 else (t - p0) / (p1 - p0))
    return stops[-1][1]


def muted(accent: RGB | None) -> RGB:
    """The fin colour: the airline swatch at reduced saturation, or a neutral grey-blue."""
    if accent is None:
        return NEUTRAL_FIN
    grey = round(0.3 * accent[0] + 0.59 * accent[1] + 0.11 * accent[2])
    return mix(mix(accent, (grey, grey, grey), 0.3), (40, 44, 52), 0.12)


def _jet(c: _Canvas, fin_colour: RGB) -> None:
    p, d, paper = c.p, c.p.d, c.paper
    body = fuselage(p)
    tail_fin = fin(p)
    stab = tailplane(p)
    near_wing, winglet = wing(p)
    edge = INK if paper else EDGE
    # behind the fuselage: the fin and a low tailplane
    if paper:
        c.fill(tail_fin, PAPER)
        c.hatch(tail_fin, Pattern.HATCH)
        c.edge(tail_fin, INK)
    else:
        c.shade(
            tail_fin,
            [
                (0.0, mix(fin_colour, (255, 255, 255), 0.12)),
                (1.0, mix(fin_colour, (0, 0, 0), 0.18)),
            ],
        )
    (root_te, _), (tip_te, tip_y), (tip_le, _) = tail_fin[0], tail_fin[1], tail_fin[2]
    hinge = 0.28
    c.line(
        (root_te + p.fin_chord * hinge, -d / 2 + d * 0.04),
        (tip_te + (tip_le - tip_te) * hinge, tip_y + d * 0.04),
        INK if paper else mix(fin_colour, (0, 0, 0), 0.3),
        0.8,
        255 if paper else 110,
    )
    if not p.t_tail:
        _surface(c, stab)
    # the fuselage
    if paper:
        c.fill(body, PAPER)
    else:
        c.shade(
            body,
            [
                (0.0, SKIN_TOP),
                (0.45, SKIN_MID),
                (0.8, mix(SKIN_MID, SKIN_LOW, 0.6)),
                (1.0, SKIN_LOW),
            ],
        )
    _windows(c, fin_colour)
    if p.t_tail:
        _surface(c, stab)
    if p.wing == "high":
        _surface(c, near_wing)
    for e in engines(p):
        _engine(c, e, fin_colour)
    if p.wing == "low":
        _surface(c, near_wing)
        del winglet  # drawn edge-on it reads as a spike: profile art leaves it out at this size
    c.edge(body, edge)
    # the tail cone's APU exhaust
    c.fill(
        [(0.0, -d * 0.26), (-0.018, -d * 0.24), (-0.018, -d * 0.2), (0.0, -d * 0.18)],
        edge if not paper else INK,
    )
    if p.engines == "nose":
        _propeller(c, 1.012, 0.0, d * 0.62)
    if p.family is Family.LIGHT:  # wing strut and the fixed undercarriage
        c.line((0.5, -d * 0.56), (0.58, d * 0.32), edge if not paper else INK, 1.2)
        for x, r in ((0.6, d * 0.2), (0.88, d * 0.17)):
            c.line((x, d * 0.4), (x - 0.01, d * 0.72), edge if not paper else INK, 1.2)
            c.ellipse(x - 0.01, d * 0.78, r * 0.75, r, colour=(60, 64, 72) if not paper else INK)


def _surface(c: _Canvas, pts: list[Pt]) -> None:
    if c.paper:
        c.fill(pts, PAPER)
        c.edge(pts, INK)
    else:
        c.shade(pts, [(0.0, (200, 205, 212)), (1.0, (156, 162, 172))])
        c.edge(pts, EDGE)


def _windows(c: _Canvas, fin_colour: RGB) -> None:
    p, d, paper = c.p, c.p.d, c.paper
    y = -d * 0.12 if p.family is not Family.LIGHT else -d * 0.18
    start, end = p.tail + 0.02, 1 - p.nose - 0.012
    if p.engines == "rear":
        start = p.tail + d * p.nacelle * 5.0 * 0.62 + 0.03
    pitch = p.window_pitch_m / p.length_m
    h = d * p.window_h
    px_pitch = pitch * c.scale / c.ss
    ink = INK if paper else WINDOWS
    if p.family in {Family.BIZJET, Family.LIGHT} and px_pitch >= 4:  # noqa: PLR2004 - large ovals
        x = end - pitch * 0.6
        while x > start:
            c.ellipse(x, y, h * 0.42, h / 2, colour=ink)
            x -= pitch
    elif px_pitch >= 3.2:  # noqa: PLR2004 - individual windows read at this pitch
        x = end - pitch * 0.5
        while x > start:
            c.ellipse(x, y, max(h * 0.32, 0.6 / c.scale), h / 2, colour=ink)
            x -= pitch
    else:  # too small for windows: the thin dark line of profile art
        c.line((start, y), (end, y), ink, min(1.0, h * c.scale / c.ss), 255 if paper else 150)
    px_per_m = c.scale / c.ss / p.length_m
    if not paper and p.family is not Family.LIGHT and px_per_m >= 7:  # noqa: PLR2004 - a cheatline
        c.line((start - 0.02, y + h * 1.4), (end + 0.004, y + h * 1.4), fin_colour, 0.8, 120)
    # doors as fine outlines (forward, aft), only where they are large enough to read
    door_w, door_h = 0.85 / p.length_m, d * 0.44
    doors = (1 - p.nose - 0.006 - door_w, p.tail + 0.012) if p.family is not Family.LIGHT else ()
    if px_per_m >= 8:  # noqa: PLR2004
        for x in doors:
            box = [
                (x, y - door_h * 0.42),
                (x + door_w, y - door_h * 0.42),
                (x + door_w, y + door_h * 0.58),
                (x, y + door_h * 0.58),
            ]
            if paper:
                c.edge(box, INK, width=0.8)
            else:
                c.draw.line([*c.xy(box), c.xy(box)[0]], fill=(*EDGE, 120), width=c.hair)
    # cockpit glazing, following the nose curve
    if p.family is not Family.LIGHT:
        n = p.nose
        gx0, gx1 = 1 - n * 0.68, 1 - n * 0.26
        top0, top1 = fuselage_y(p, gx0, top=True), fuselage_y(p, gx1, top=True)
        glass = [
            (gx0, top0 + d * 0.13),
            (gx1 - n * 0.06, top1 + d * 0.07),
            (gx1, top1 + d * 0.13),
            (gx0 + n * 0.02, top0 + d * 0.27),
        ]
        c.fill(glass, INK if paper else GLASS)


def _engine(c: _Canvas, e: Engine, fin_colour: RGB) -> None:
    paper = c.paper
    del fin_colour
    if e.pylon is not None:
        _surface(c, e.pylon)
    if e.exhaust:
        c.fill(e.exhaust, METAL_DARK if not paper else PAPER)
        c.edge(e.exhaust, EDGE if not paper else INK)
    if paper:
        c.fill(e.body, PAPER)
        c.hatch(e.body, Pattern.HATCH)
        c.edge(e.body, INK)
    else:
        c.shade(e.body, [(0.0, (232, 235, 239)), (0.55, (206, 210, 217)), (1.0, (150, 156, 166))])
        c.edge(e.body, EDGE)
    x, cy, r = e.lip
    if c.p.engines == "turboprop":
        _propeller(c, x + 0.004, cy, c.p.d * 0.72)
        return
    c.ellipse(x, cy, r * 0.12, r * 0.92, colour=METAL_DARK if not paper else INK, outline=paper)


def _propeller(c: _Canvas, x: float, cy: float, radius: float) -> None:
    """A spinner and a faint disc (the blades turn)."""
    if c.paper:
        c.ellipse(x, cy, radius * 0.06, radius, colour=INK, outline=True)
    else:
        c.ellipse(x, cy, radius * 0.07, radius, colour=(160, 166, 176), alpha=70)
        c.line((x, cy - radius * 0.95), (x, cy + radius * 0.95), (120, 126, 136), 1.0, 120)
    c.ellipse(
        x - radius * 0.02, cy, radius * 0.14, radius * 0.16, colour=INK if c.paper else METAL_DARK
    )


def _helicopter(c: _Canvas, fin_colour: RGB) -> None:
    paper = c.paper
    edge = INK if paper else EDGE
    cabin = bezier((0.5, 0.06), (0.47, -0.04), (0.56, -0.1), (0.7, -0.1), 12)
    cabin += bezier((0.7, -0.1), (0.86, -0.1), (0.99, -0.03), (0.99, 0.03), 12)[1:]
    cabin += bezier((0.99, 0.03), (0.98, 0.09), (0.9, 0.1), (0.78, 0.1), 12)[1:]
    cabin += [(0.56, 0.1)]
    boom = [
        (0.56, -0.055),
        (0.12, -0.03),
        (0.06, -0.035),
        (0.06, -0.005),
        (0.12, 0.0),
        (0.56, 0.035),
    ]
    tail_fin = [(0.03, -0.11), (0.075, -0.11), (0.1, -0.02), (0.06, 0.01), (0.035, 0.0)]
    if paper:
        c.fill(tail_fin, PAPER)
        c.hatch(tail_fin, Pattern.HATCH)
        c.edge(tail_fin, INK)
    else:
        c.shade(tail_fin, [(0.0, fin_colour), (1.0, mix(fin_colour, (0, 0, 0), 0.2))])
    for shape in (boom, cabin):
        if paper:
            c.fill(shape, PAPER)
        else:
            c.shade(shape, [(0.0, SKIN_TOP), (0.5, SKIN_MID), (1.0, SKIN_LOW)])
        c.edge(shape, edge)
    glass = [
        *bezier((0.8, -0.085), (0.9, -0.08), (0.97, -0.03), (0.975, 0.02), 10),
        (0.86, 0.02),
        (0.8, -0.02),
    ]
    c.fill(glass, INK if paper else GLASS)
    c.fill(
        [(0.66, -0.06), (0.76, -0.06), (0.76, 0.02), (0.66, 0.02)],
        INK if paper else WINDOWS,
        255 if paper else 120,
    )
    c.ellipse(0.06, -0.05, 0.012, 0.05, colour=edge, outline=True)
    c.fill([(0.6, -0.1), (0.68, -0.13), (0.72, -0.13), (0.74, -0.1)], METAL if not paper else PAPER)
    c.edge([(0.6, -0.1), (0.68, -0.13), (0.72, -0.13), (0.74, -0.1)], edge)
    c.line((0.69, -0.13), (0.69, -0.15), edge, 1.5)
    c.line((0.14, -0.148), (1.0, -0.152), edge if paper else METAL_DARK, 1.2)
    for x in (0.64, 0.86):
        c.line((x, 0.095), (x - 0.02, 0.14), edge, 1.0)
    c.line((0.56, 0.14), (0.96, 0.14), edge, 1.4)


@lru_cache(maxsize=96)
def render(
    p: Profile, length_px: int, accent: RGB | None, *, paper: bool, facing_right: bool = True
) -> Image.Image:
    """``p`` drawn with a fuselage ``length_px`` long (RGBA), nose right unless flipped."""
    c = _Canvas(p, length_px, paper=paper)
    fin_colour = muted(accent)
    if p.family is Family.HELICOPTER:
        _helicopter(c, fin_colour)
    else:
        _jet(c, fin_colour)
    image = c.done()
    return image if facing_right else ImageOps.mirror(image)
