"""PixelHub's own aircraft silhouettes and direction arrows.

Silhouettes are small polygon drawings (nose up, units of pixels about the centre)
rasterised once per octant at 15x15 with an 8x supersample and a coverage threshold,
so diagonal headings get clean staircases rather than a rotated bitmap's holes.
Arrows are 7x7 pixel art for north and north-east, turned by quarter turns.
"""

from __future__ import annotations

import math
from enum import StrEnum
from functools import cache

from PIL import Image, ImageDraw

from pixelhub.render import Bitmap

SIZE = 15
_SUPERSAMPLE = 8
_COVERAGE = 120
"""Of 255: how much of a pixel a shape must cover to light it."""

Polygon = tuple[tuple[float, float], ...]


class Silhouette(StrEnum):
    AIRLINER = "airliner"
    LIGHT = "light"
    HELICOPTER = "helicopter"
    MILITARY = "military"


def _mirrored(polygons: tuple[Polygon, ...]) -> tuple[Polygon, ...]:
    return polygons + tuple(tuple((-x, y) for x, y in p) for p in polygons)


def _turned(polygon: Polygon, degrees: float, dy: float = 0.0) -> Polygon:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return tuple((x * c - y * s, x * s + y * c + dy) for x, y in polygon)


_BLADE: Polygon = ((-7.6, -0.45), (7.6, -0.45), (7.6, 0.45), (-7.6, 0.45))

_SHAPES: dict[Silhouette, tuple[Polygon, ...]] = {
    Silhouette.AIRLINER: (
        ((-1.4, -6.5), (0, -7.5), (1.4, -6.5), (1.4, 5.5), (0, 7), (-1.4, 5.5)),
        *_mirrored(
            (
                ((-1.2, -1.5), (-7.4, 2.2), (-7.4, 3.4), (-1.2, 1.6)),  # wing
                ((-1.0, 4.4), (-3.6, 6.4), (-3.6, 7.4), (-1.0, 6.4)),  # tailplane
            )
        ),
    ),
    Silhouette.LIGHT: (
        ((-1.3, -5.5), (1.3, -5.5), (1.0, 2.0), (0.6, 6.0), (-0.6, 6.0), (-1.0, 2.0)),
        ((-7.4, -3.2), (7.4, -3.2), (7.4, -1.0), (-7.4, -1.0)),  # straight high wing
        ((-3.2, 4.4), (3.2, 4.4), (3.2, 6.0), (-3.2, 6.0)),
        ((-0.6, -7.0), (0.6, -7.0), (0.6, -5.0), (-0.6, -5.0)),  # spinner
    ),
    Silhouette.HELICOPTER: (
        ((-2.0, -5.0), (2.0, -5.0), (2.6, -2), (1.4, 1.0), (-1.4, 1.0), (-2.6, -2)),
        ((-0.6, 1.0), (0.6, 1.0), (0.6, 6.5), (-0.6, 6.5)),  # tail boom
        ((-2.0, 5.6), (2.0, 5.6), (2.0, 6.6), (-2.0, 6.6)),
        _turned(_BLADE, 45, -1.6),
        _turned(_BLADE, 135, -1.6),
    ),
    Silhouette.MILITARY: (
        ((-1.1, -5.5), (0, -7.6), (1.1, -5.5), (1.1, 6.0), (-1.1, 6.0)),
        *_mirrored(
            (
                ((-1.0, -2.6), (-6.6, 3.2), (-6.6, 4.4), (-1.0, 3.0)),  # swept wing
                ((-1.0, 4.6), (-3.4, 6.6), (-3.4, 7.4), (-1.0, 6.6)),
            )
        ),
    ),
}

_ARROW_N = (
    "...#...",
    "..###..",
    ".#.#.#.",
    "...#...",
    "...#...",
    "...#...",
    "...#...",
)
_ARROW_NE = (
    "...####",
    ".....##",
    "....#.#",
    "...#..#",
    "..#....",
    ".#.....",
    "#......",
)


def _bitmap_of(mask: Image.Image) -> Bitmap:
    return Bitmap(mask.convert("1"))


@cache
def silhouette(kind: Silhouette, octant: int) -> Bitmap:
    """``kind`` pointing to octant 0 (north) ... 7 (north-west), 15x15."""
    big = Image.new("L", (SIZE * _SUPERSAMPLE,) * 2, 0)
    draw = ImageDraw.Draw(big)
    for polygon in _SHAPES[kind]:
        turned = _turned(polygon, (octant % 8) * 45.0)
        draw.polygon(
            [((x + SIZE / 2) * _SUPERSAMPLE, (y + SIZE / 2) * _SUPERSAMPLE) for x, y in turned],
            fill=255,
        )
    small = big.resize((SIZE, SIZE), Image.Resampling.BOX)
    return _bitmap_of(small.point(lambda v: 255 if v >= _COVERAGE else 0))


@cache
def arrow(octant: int) -> Bitmap:
    """A thin 7x7 arrow pointing to octant 0 (north) ... 7 (north-west)."""
    octant %= 8
    rows = _ARROW_NE if octant % 2 else _ARROW_N
    mask = Image.new("L", (7, 7), 0)
    mask.putdata([255 if c == "#" else 0 for row in rows for c in row])
    return _bitmap_of(mask.rotate(-90 * (octant // 2)))


def outline(kind: Silhouette) -> tuple[Polygon, ...]:
    """The polygons of ``kind`` (nose up, about 15 units across) for vector drawing."""
    return _SHAPES[kind]
