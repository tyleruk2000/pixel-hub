"""PixelHub's own aircraft silhouettes (15x15, nose up) and a 7x7 direction arrow.

Each is drawn pointing north; ``rotated`` turns it to one of eight octants. Right
angles are exact (transposes); diagonals are a nearest-neighbour 45-degree turn of
an 8x enlargement, sampled back down, which keeps the shapes solid.
"""

from __future__ import annotations

from enum import StrEnum
from functools import cache

from PIL import Image

from pixelhub.render import Bitmap

SIZE = 15
_SUPERSAMPLE = 8


class Silhouette(StrEnum):
    AIRLINER = "airliner"
    LIGHT = "light"
    HELICOPTER = "helicopter"
    MILITARY = "military"


_ART: dict[Silhouette, tuple[str, ...]] = {
    Silhouette.AIRLINER: (
        ".......#.......",
        "......###......",
        "......###......",
        "......###......",
        "......###......",
        ".....#####.....",
        "...#########...",
        ".#############.",
        "###...###...###",
        "......###......",
        "......###......",
        "......###......",
        ".......#.......",
        ".....#####.....",
        "....##...##....",
    ),
    Silhouette.LIGHT: (
        "...............",
        "...............",
        "......###......",
        ".......#.......",
        "......###......",
        "###############",
        "###############",
        "......###......",
        ".......#.......",
        ".......#.......",
        ".......#.......",
        ".......#.......",
        ".....#####.....",
        ".....#####.....",
        "...............",
    ),
    Silhouette.HELICOPTER: (
        "##...........##",
        ".##.........##.",
        "..##.......##..",
        "...##.###.##...",
        "....#######....",
        ".....#####.....",
        "....#######....",
        "...##.###.##...",
        "..##...#...##..",
        ".##....#....##.",
        "##.....#.....##",
        ".......#.......",
        ".......#.......",
        "......###......",
        ".......#.......",
    ),
    Silhouette.MILITARY: (
        ".......#.......",
        ".......#.......",
        "......###......",
        "......###......",
        ".....#####.....",
        ".....#####.....",
        "....#######....",
        "...#########...",
        "..###########..",
        ".#############.",
        "######.#.######",
        "......###......",
        ".....#####.....",
        "....###.###....",
        "...............",
    ),
}

ARROW: tuple[str, ...] = (
    "...#...",
    "..###..",
    ".#####.",
    "#######",
    "..###..",
    "..###..",
    "..###..",
)


def _rotate90(rows: tuple[str, ...]) -> tuple[str, ...]:
    """A quarter turn clockwise."""
    n = len(rows)
    return tuple("".join(rows[n - 1 - j][i] for j in range(n)) for i in range(len(rows[0])))


def _rotate45(rows: tuple[str, ...]) -> tuple[str, ...]:
    size = len(rows)
    mask = Image.new("L", (size, size), 0)
    mask.putdata([255 if c == "#" else 0 for row in rows for c in row])
    big = mask.resize((size * _SUPERSAMPLE,) * 2, Image.Resampling.NEAREST)
    turned = big.rotate(-45, resample=Image.Resampling.NEAREST)
    small = turned.resize((size, size), Image.Resampling.BOX)
    return tuple(
        "".join("#" if small.getpixel((x, y)) >= 110 else "." for x in range(size))  # noqa: PLR2004
        for y in range(size)
    )


def rotated(rows: tuple[str, ...], octant: int) -> tuple[str, ...]:
    """``rows`` (pointing north) turned to octant 0 (N) ... 7 (NW)."""
    octant %= 8
    out = _rotate45(rows) if octant % 2 else rows
    for _ in range(octant // 2):
        out = _rotate90(out)
    return out


def _bitmap(rows: tuple[str, ...]) -> Bitmap:
    mask = Image.new("1", (len(rows[0]), len(rows)), 0)
    mask.putdata([1 if c == "#" else 0 for row in rows for c in row])
    return Bitmap(mask)


@cache
def silhouette(kind: Silhouette, octant: int) -> Bitmap:
    return _bitmap(rotated(_ART[kind], octant))


@cache
def arrow(octant: int) -> Bitmap:
    return _bitmap(rotated(ARROW, octant))
