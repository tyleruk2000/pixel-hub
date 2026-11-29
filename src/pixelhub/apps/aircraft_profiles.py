"""PixelHub's own side-profile aircraft illustrations for high-resolution screens.

Generic shapes by type family (narrowbody, widebody, regional jet, turboprop,
business jet, helicopter, light single), built from a few parameters, facing
right. Colour: a neutral white fuselage with the tail fin and engine cowls in the
airline's accent swatch; no logos, no livery patterns. Paper: line art with
hatched fin and cowls. Sprites are RGBA and cached per size, family and tint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from PIL import Image, ImageChops, ImageDraw, ImageOps

from pixelhub.sdk.vector import Pattern, mix, pattern_mask

if TYPE_CHECKING:
    from pixelhub.providers.adsb import Aircraft
    from pixelhub.render import RGB

SUPERSAMPLE = 4
FUSELAGE: RGB = (236, 238, 242)
BELLY: RGB = (196, 201, 210)
WINDOW: RGB = (52, 60, 74)
METAL: RGB = (150, 156, 166)
INK: RGB = (0, 0, 0)
PAPER: RGB = (255, 255, 255)
ASPECT = 0.42
"""Sprite height as a fraction of its width."""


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
        r"^(A3[3-5]\d|A38\d|B7[4-8]\w|B78X|MD11|DC10|IL96|C17|A400|K35R|BLCF|A3ST|E3TF)$",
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
class Build:
    """Proportions of one family, as fractions of the sprite width (W) or fuselage depth (D)."""

    depth: float
    """Fuselage depth / W."""
    nose: float
    """Nose length / W."""
    tail: float
    """Tail cone length / W."""
    fin: float
    """Fin height / D."""
    engines: Literal["wing", "rear", "prop", "nose", "none"]
    wing: Literal["low", "high"] = "low"
    t_tail: bool = False
    windows: int = 24
    pods: int = 1
    """Engines visible on the near side."""


BUILDS: dict[Family, Build] = {
    Family.NARROWBODY: Build(0.115, 0.09, 0.2, 1.45, "wing", windows=24),
    Family.WIDEBODY: Build(0.135, 0.085, 0.18, 1.5, "wing", windows=34, pods=2),
    Family.REGIONAL: Build(0.11, 0.09, 0.2, 1.6, "rear", t_tail=True, windows=14),
    Family.TURBOPROP: Build(0.115, 0.08, 0.22, 1.45, "prop", wing="high", windows=14),
    Family.BIZJET: Build(0.105, 0.13, 0.24, 1.55, "rear", t_tail=True, windows=6),
    Family.HELICOPTER: Build(0.2, 0.0, 0.0, 0.0, "none", windows=0),
    Family.LIGHT: Build(0.15, 0.12, 0.38, 1.15, "nose", wing="high", windows=2),
}


class _Sprite:
    """Draws in sprite units (0-1 across, 0-ASPECT down) on a supersampled RGBA image."""

    def __init__(self, width: int, ss: int) -> None:
        self.w = width * ss
        self.image = Image.new("RGBA", (self.w, round(self.w * ASPECT)), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.ss = ss

    def pt(self, u: float, v: float) -> tuple[float, float]:
        return u * self.w, v * self.w

    def poly(
        self,
        points: list[tuple[float, float]],
        fill: RGB,
        outline: RGB | None = None,
        width: float = 1.5,
    ) -> None:
        pts = [self.pt(u, v) for u, v in points]
        self.draw.polygon(pts, fill=(*fill, 255))
        if outline is not None:
            self.draw.line(
                [*pts, pts[0]],
                fill=(*outline, 255),
                width=max(1, round(width * self.ss)),
                joint="curve",
            )

    def ellipse(
        self,
        box: tuple[float, float, float, float],
        fill: RGB | None,
        outline: RGB | None = None,
        width: float = 1.5,
    ) -> None:
        x0, y0 = self.pt(box[0], box[1])
        x1, y1 = self.pt(box[2], box[3])
        self.draw.ellipse(
            (x0, y0, x1, y1),
            fill=None if fill is None else (*fill, 255),
            outline=None if outline is None else (*outline, 255),
            width=max(1, round(width * self.ss)),
        )

    def line(self, points: list[tuple[float, float]], color: RGB, width: float) -> None:
        self.draw.line(
            [self.pt(u, v) for u, v in points],
            fill=(*color, 255),
            width=max(1, round(width * self.ss)),
            joint="curve",
        )

    def hatch(self, points: list[tuple[float, float]], pattern: Pattern) -> None:
        """Paper: ink ``pattern`` inside the polygon (sprites are drawn at 1x on paper)."""
        mask = Image.new("L", self.image.size)
        ImageDraw.Draw(mask).polygon([self.pt(u, v) for u, v in points], fill=255)
        tiles = pattern_mask(pattern, *self.image.size, (0, 0))
        self.image.paste((*INK, 255), (0, 0), ImageChops.multiply(mask, tiles))


@dataclass(frozen=True, slots=True)
class _Look:
    paper: bool
    accent: RGB

    @property
    def skin(self) -> RGB:
        return PAPER if self.paper else FUSELAGE

    @property
    def edge(self) -> RGB | None:
        return INK if self.paper else None


def _fuselage(build: Build, cy: float) -> list[tuple[float, float]]:
    d = build.depth
    top, bottom = cy - d / 2, cy + d / 2
    x0, x1 = 0.04, 0.97
    tail_x = x0 + build.tail
    nose_x = x1 - build.nose
    pts = [(x0, top - d * 0.05), (tail_x, top), (nose_x, top)]
    for k in range(1, 9):  # the nose: a quarter ellipse down to the chin
        t = k / 8
        pts.append(
            (nose_x + build.nose * (1 - (1 - t) ** 2.2) ** 0.5 * 1.0, top + d * 0.62 * t**1.4)
        )
    pts += [
        (x1 - build.nose * 0.2, bottom - d * 0.12),
        (nose_x, bottom),
        (tail_x + build.tail * 0.4, bottom),
        (tail_x - build.tail * 0.2, bottom - d * 0.2),
        (x0 + build.tail * 0.1, top + d * 0.35),
        (x0, top + d * 0.2),
    ]
    return pts


def _jet(s: _Sprite, build: Build, look: _Look) -> None:
    cy = ASPECT * 0.6
    d = build.depth
    top = cy - d / 2
    x0 = 0.04
    fin_h = d * build.fin
    # the far wing and stabiliser first (behind the fuselage)
    fin = [
        (x0 + build.tail * 0.55, top + d * 0.05),
        (x0 + build.tail * 0.12, top - fin_h),
        (x0 + build.tail * 0.02 - 0.01, top - fin_h),
        (x0, top + d * 0.1),
    ]
    if look.paper:
        s.poly(fin, PAPER, INK, 2)
        s.hatch(fin, Pattern.DIAGONAL)
        s.line([*fin, fin[0]], INK, 2)
    else:
        s.poly(fin, look.accent)
    stab_y = top - fin_h + d * 0.08 if build.t_tail else cy - d * 0.05
    stab = [
        (x0 + 0.01, stab_y),
        (x0 + build.tail * 0.75, stab_y + d * 0.02),
        (x0 + build.tail * 0.8, stab_y + d * 0.12),
        (x0 + 0.02, stab_y + d * 0.13),
    ]
    body = _fuselage(build, cy)
    s.poly(body, look.skin, look.edge, 2)
    if not look.paper:  # belly shade
        belly = [(p[0], max(p[1], cy + d * 0.18)) for p in body]
        s.poly(belly, BELLY)
        s.poly(stab, mix(look.accent, (0, 0, 0), 0.15))
    else:
        s.poly(stab, PAPER, INK, 2)
    # wing: a thin swept sliver from mid-fuselage backwards, low or high
    wing_root = 0.5
    wy = cy + d * 0.28 if build.wing == "low" else top + d * 0.05
    if build.wing == "high":  # a slab on the cabin roof, seen edge-on
        wy = top - d * 0.02
        span = (0.42, 0.66) if build.engines == "nose" else (0.4, 0.62)
        wing = [
            (span[0], wy - d * 0.16),
            (span[1], wy - d * 0.2),
            (span[1] + 0.01, wy - d * 0.06),
            (span[0], wy),
        ]
        s.poly(wing, look.skin if not look.paper else PAPER, look.edge or METAL, 2)
        if build.engines == "nose":  # strut
            s.line([(0.55, wy - d * 0.05), (0.62, cy + d * 0.3)], INK if look.paper else METAL, 1.5)
    else:
        wing = [
            (wing_root + 0.12, wy - d * 0.06),
            (wing_root - 0.16, wy + d * 0.2),
            (wing_root - 0.2, wy + d * 0.22),
            (wing_root - 0.02, wy + d * 0.04),
        ]
        s.poly(wing, METAL if not look.paper else PAPER, look.edge, 2)
    # windows and cockpit
    _windows(s, build, cy, look)
    _engines(s, build, look, cy, wy)


def _engines(s: _Sprite, build: Build, look: _Look, cy: float, wy: float) -> None:
    """Under-wing pods, rear pods, a turboprop nacelle with its disc, or a nose propeller."""
    d = build.depth
    top = cy - d / 2
    x0, wing_root = 0.04, 0.5
    if build.engines == "wing":
        for i in reversed(range(build.pods)):
            ex = wing_root + 0.06 - i * 0.14
            lift = i * d * 0.16
            pod = (ex - 0.02, wy + d * 0.06 - lift, ex + 0.15, wy + d * 0.5 - lift)
            _pod(s, pod, look)
    elif build.engines == "rear":
        ex = x0 + build.tail + 0.02
        pod = (ex, top - d * 0.05, ex + 0.17, top + d * 0.42)
        _pod(s, pod, look)
    elif build.engines == "prop":
        ex = 0.5
        pod = (ex - 0.02, top - d * 0.12, ex + 0.12, top + d * 0.3)
        _pod(s, pod, look)
        _prop(s, ex + 0.125, (pod[1] + pod[3]) / 2, d * 1.1, look)
    elif build.engines == "nose":
        _prop(s, 0.975, cy, d * 1.1, look)


def _windows(s: _Sprite, build: Build, cy: float, look: _Look) -> None:
    d = build.depth
    start, end = (
        0.04 + build.tail + (0.22 if build.engines == "rear" else 0.02),
        0.97 - build.nose - 0.01,
    )
    wy = cy - d * 0.12
    r = d * 0.07
    ink = INK if look.paper else WINDOW
    if build.windows > 0:
        step = (end - start) / build.windows
        for i in range(build.windows):
            u = start + (i + 0.5) * step
            s.ellipse((u - r * 0.6, wy - r, u + r * 0.6, wy + r), ink)
    # cockpit: a dark band near the nose
    nose_x = 0.97 - build.nose
    shield = [
        (nose_x + build.nose * 0.15, wy - d * 0.12),
        (nose_x + build.nose * 0.62, wy - d * 0.02),
        (nose_x + build.nose * 0.6, wy + d * 0.1),
        (nose_x + build.nose * 0.12, wy + d * 0.1),
    ]
    s.poly(shield, ink)


def _pod(s: _Sprite, box: tuple[float, float, float, float], look: _Look) -> None:
    x0, y0, x1, y1 = box
    h = y1 - y0
    shape = [
        (x0, y0 + h * 0.22),
        (x0 + (x1 - x0) * 0.25, y0),
        (x1, y0),
        (x1, y1),
        (x0 + (x1 - x0) * 0.25, y1),
        (x0, y1 - h * 0.22),
    ]
    if look.paper:
        s.poly(shape, PAPER, INK, 2)
        s.hatch(shape, Pattern.DIAGONAL)
        s.line([*shape, shape[0]], INK, 2)
        s.line([(x1 - (x1 - x0) * 0.12, y0), (x1 - (x1 - x0) * 0.12, y1)], INK, 2)
    else:
        s.poly(shape, look.accent)
        s.poly(
            [(x1 - (x1 - x0) * 0.14, y0), (x1, y0), (x1, y1), (x1 - (x1 - x0) * 0.14, y1)], METAL
        )


def _prop(s: _Sprite, cx: float, cy: float, h: float, look: _Look) -> None:
    ink = INK if look.paper else METAL
    s.ellipse((cx - h * 0.06, cy - h / 2, cx + h * 0.06, cy + h / 2), None, ink, 1.5)
    s.ellipse((cx - h * 0.08, cy - h * 0.08, cx + h * 0.12, cy + h * 0.08), ink)


def _helicopter(s: _Sprite, look: _Look) -> None:
    cy = ASPECT * 0.58
    skin, edge = look.skin, look.edge
    boom = [(0.08, cy - 0.04), (0.5, cy - 0.025), (0.5, cy + 0.03), (0.08, cy - 0.015)]
    s.poly(boom, skin, edge, 2)
    fin = [(0.06, cy - 0.1), (0.12, cy - 0.1), (0.12, cy - 0.01), (0.07, cy - 0.01)]
    if look.paper:
        s.poly(fin, PAPER, INK, 2)
        s.hatch(fin, Pattern.DIAGONAL)
    else:
        s.poly(fin, look.accent)
    s.ellipse(
        (0.03, cy - 0.11, 0.13, cy - 0.01), None, INK if look.paper else METAL, 1.5
    )  # tail rotor disc
    cabin = (0.42, cy - 0.12, 0.92, cy + 0.1)
    s.ellipse(cabin, skin, edge, 2)
    if not look.paper:
        s.ellipse((0.44, cy - 0.02, 0.9, cy + 0.1), BELLY)
        s.poly(
            [(0.55, cy - 0.11), (0.75, cy - 0.12), (0.75, cy - 0.07), (0.55, cy - 0.05)],
            look.accent,
        )
    s.ellipse((0.74, cy - 0.09, 0.9, cy + 0.02), INK if look.paper else WINDOW)  # canopy
    s.line([(0.66, cy - 0.12), (0.66, cy - 0.17)], INK if look.paper else METAL, 2.5)  # mast
    s.line([(0.2, cy - 0.175), (1.0, cy - 0.165)], INK if look.paper else METAL, 2.5)  # blades
    for u in (0.55, 0.82):
        s.line([(u, cy + 0.1), (u - 0.02, cy + 0.15)], INK if look.paper else METAL, 1.5)
    s.line([(0.45, cy + 0.15), (0.95, cy + 0.15)], INK if look.paper else METAL, 2.5)  # skid


@lru_cache(maxsize=64)
def sprite(
    family: Family, width: int, accent: RGB, *, paper: bool, facing_right: bool = True
) -> Image.Image:
    """The ``family`` illustration ``width`` pixels wide (RGBA, ``ASPECT`` tall)."""
    ss = 1 if paper else SUPERSAMPLE
    s = _Sprite(width, ss)
    look = _Look(paper, accent)
    if family is Family.HELICOPTER:
        _helicopter(s, look)
    else:
        _jet(s, BUILDS[family], look)
    image = s.image
    if ss > 1:
        image = image.convert("RGBa").reduce(ss).convert("RGBA")
    return image if facing_right else ImageOps.mirror(image)
