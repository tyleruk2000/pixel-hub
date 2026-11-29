"""Vector drawing for high-resolution layouts: anti-aliased on colour, crisp on paper.

``Pen`` draws shapes in canvas coordinates (floats allowed) inside one rectangle of
the canvas. On colour screens it works on a 4x supersampled copy of that region
and box-filters it back when the ``with`` block ends, so lines, arcs and polygons
are smooth; on e-paper it draws 1-bit directly, so nothing turns grey.

E-paper has no grey: fills that would be a tint elsewhere use a ``Pattern``
(dots, hatching, a checker), aligned to the canvas so neighbouring fills tile.
Keep strokes at least 1.5 px wide on paper for illustrations; thresholding is
not involved (Pen never draws grey there), but 1 px diagonals look thin.
"""

from __future__ import annotations

import itertools
import math
from enum import StrEnum
from functools import cache
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw

from pixelhub.sdk.screen import Rect

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from types import TracebackType

    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.hires import Style

Point = tuple[float, float]
SUPERSAMPLE = 4


class Pattern(StrEnum):
    """1-bit fills for paper, darkest last. Tested to survive the MONO1 encoder unchanged."""

    DOTS = "dots"
    """1 in 16: a light tint (sky, water)."""
    HATCH = "hatch"
    """Sparse 45-degree hatching, 1 in 6: technical drawings (fins, nacelles)."""
    DIAGONAL = "diagonal"
    """Hatching at 45 degrees, 1 in 4: a medium tint (land, shadows)."""
    GRID = "grid"
    """Dots on every other pixel of every other row (1 in 4), even: neutral fills."""
    CROSS = "cross"
    """Cross-hatching: a dark tint (cloud bases, night)."""
    CHECKER = "checker"
    """50 %: a strong tint (bars, emphasis)."""
    SOLID = "solid"


_TILES: dict[Pattern, tuple[str, ...]] = {
    Pattern.DOTS: ("#...", "....", "..#.", "...."),
    Pattern.HATCH: ("#.....", ".#....", "..#...", "...#..", "....#.", ".....#"),
    Pattern.DIAGONAL: ("#...", ".#..", "..#.", "...#"),
    Pattern.GRID: ("#.", ".."),
    Pattern.CROSS: ("#..#", ".##.", ".##.", "#..#"),
    Pattern.CHECKER: ("#.", ".#"),
    Pattern.SOLID: ("#",),
}


@cache
def _tile(pattern: Pattern) -> Image.Image:
    rows = _TILES[pattern]
    tile = Image.new("L", (len(rows[0]), len(rows)))
    tile.putdata([255 if ch == "#" else 0 for row in rows for ch in row])
    return tile


def pattern_mask(pattern: Pattern, width: int, height: int, origin: tuple[int, int]) -> Image.Image:
    """``pattern`` tiled over ``width`` x ``height``, phased so it lines up with the canvas
    grid when pasted at ``origin``."""
    tile = _tile(pattern)
    tw, th = tile.size
    ox, oy = origin[0] % tw, origin[1] % th
    big = Image.new("L", (width + tw, height + th))
    for y in range(0, big.height, th):
        for x in range(0, big.width, tw):
            big.paste(tile, (x, y))
    return big.crop((ox, oy, ox + width, oy + height))


class Pen:
    """Shapes inside ``rect`` of ``canvas`` (default: all of it); use as a context manager.

    Coordinates are canvas pixels; (x, y) is the centre of pixel (x, y). Widths are in
    canvas pixels. Draw text with ``draw_text`` after the block, not inside it.
    """

    def __init__(self, canvas: Canvas, style: Style, rect: Rect | None = None) -> None:
        self.canvas = canvas
        self.style = style
        area = rect or Rect(0, 0, canvas.width, canvas.height)
        x0, y0 = max(0, area.x), max(0, area.y)
        x1, y1 = min(canvas.width, area.right), min(canvas.height, area.bottom)
        self.area = Rect(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
        self.ss = 1 if style.crisp else SUPERSAMPLE
        region = canvas.image.crop((x0, y0, x0 + self.area.width, y0 + self.area.height))
        if self.ss > 1:
            size = (self.area.width * self.ss, self.area.height * self.ss)
            region = region.resize(size, Image.Resampling.NEAREST)
        self.image = region
        self.draw = ImageDraw.Draw(region)

    def __enter__(self) -> Pen:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if kind is None:
            self.commit()

    def commit(self) -> None:
        image = self.image.reduce(self.ss) if self.ss > 1 else self.image
        self.canvas.image.paste(image, (self.area.x, self.area.y))

    # -- coordinates ---------------------------------------------------------------------

    def xy(self, x: float, y: float) -> tuple[float, float]:
        s = self.ss
        return ((x - self.area.x + 0.5) * s - 0.5, (y - self.area.y + 0.5) * s - 0.5)

    def _pts(self, points: Sequence[Point]) -> list[tuple[float, float]]:
        return [self.xy(x, y) for x, y in points]

    def _w(self, width: float) -> int:
        return max(1, round(width * self.ss))

    # -- shapes --------------------------------------------------------------------------

    def line(self, points: Sequence[Point], color: RGB, width: float = 1.0) -> None:
        """A polyline; joints are rounded."""
        if len(points) >= 2:  # noqa: PLR2004
            self.draw.line(self._pts(points), fill=color, width=self._w(width), joint="curve")
            if width * self.ss > 2:  # noqa: PLR2004 - round caps
                for p in (points[0], points[-1]):
                    self.dot(p[0], p[1], width / 2, color)

    def dashed(
        self, a: Point, b: Point, color: RGB, *, width: float = 1.0, dash: float = 4, gap: float = 4
    ) -> None:
        length = math.dist(a, b)
        if length <= 0:
            return
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        t = 0.0
        while t < length:
            end = min(length, t + dash)
            self.line(
                [(a[0] + ux * t, a[1] + uy * t), (a[0] + ux * end, a[1] + uy * end)], color, width
            )
            t += dash + gap

    def polygon(
        self,
        points: Sequence[Point],
        *,
        fill: RGB | None = None,
        outline: RGB | None = None,
        width: float = 1.0,
        pattern: Pattern | None = None,
    ) -> None:
        """A filled and/or outlined polygon; ``pattern`` fills with a 1-bit pattern of ``fill``."""
        pts = self._pts(points)
        if fill is not None:
            if pattern is None or pattern is Pattern.SOLID:
                self.draw.polygon(pts, fill=fill)
            else:
                self._patterned(lambda d: d.polygon(pts, fill=255), fill, pattern)
        if outline is not None:
            self.draw.line([*pts, pts[0]], fill=outline, width=self._w(width), joint="curve")

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        *,
        fill: RGB | None = None,
        outline: RGB | None = None,
        width: float = 1.0,
        pattern: Pattern | None = None,
    ) -> None:
        x, y = self.xy(cx, cy)
        rr = r * self.ss
        box = (x - rr, y - rr, x + rr, y + rr)
        if fill is not None:
            if pattern is None or pattern is Pattern.SOLID:
                self.draw.ellipse(box, fill=fill)
            else:
                self._patterned(lambda d: d.ellipse(box, fill=255), fill, pattern)
        if outline is not None and rr > 0:
            self.draw.ellipse(box, outline=outline, width=self._w(width))

    def dot(self, cx: float, cy: float, r: float, color: RGB) -> None:
        self.circle(cx, cy, r, fill=color)

    def arc(
        self,
        cx: float,
        cy: float,
        r: float,
        start: float,
        end: float,
        *,
        color: RGB,
        width: float = 1.0,
    ) -> None:
        """An arc from ``start`` to ``end`` degrees, clockwise from north (compass angles)."""
        x, y = self.xy(cx, cy)
        rr = r * self.ss
        if rr <= 0 or end <= start:
            return
        # Pillow measures clockwise from east.
        self.draw.arc(
            (x - rr, y - rr, x + rr, y + rr), start - 90, end - 90, fill=color, width=self._w(width)
        )

    def rect(
        self,
        rect: Rect,
        *,
        fill: RGB | None = None,
        outline: RGB | None = None,
        width: float = 1.0,
        radius: float = 0.0,
        pattern: Pattern | None = None,
    ) -> None:
        """A rectangle covering the pixels of ``rect`` (optionally rounded)."""
        x0, y0 = self.xy(rect.x - 0.5 + 0.5 / self.ss, rect.y - 0.5 + 0.5 / self.ss)
        x1, y1 = self.xy(rect.right - 0.5 - 0.5 / self.ss, rect.bottom - 0.5 - 0.5 / self.ss)
        box = (x0, y0, max(x0, x1), max(y0, y1))
        rad = radius * self.ss
        if fill is not None:
            if pattern is None or pattern is Pattern.SOLID:
                self.draw.rounded_rectangle(box, rad, fill=fill)
            else:
                self._patterned(lambda d: d.rounded_rectangle(box, rad, fill=255), fill, pattern)
        if outline is not None:
            self.draw.rounded_rectangle(box, rad, outline=outline, width=self._w(width))

    def shaded(self, points: Sequence[Point], top: RGB, bottom: RGB) -> None:
        """A polygon filled with a vertical gradient (colour screens: chart areas, skies)."""
        pts = self._pts(points)
        mask = Image.new("L", self.image.size)
        ImageDraw.Draw(mask).polygon(pts, fill=255)
        ys = [p[1] for p in pts]
        y0, y1 = max(0, int(min(ys))), min(self.image.height, int(max(ys)) + 1)
        if y1 <= y0:
            return
        column = Image.new("RGB", (1, y1 - y0))
        column.putdata([mix(top, bottom, i / max(1, y1 - y0 - 1)) for i in range(y1 - y0)])
        band = column.resize((self.image.width, y1 - y0))
        self.image.paste(band, (0, y0), mask.crop((0, y0, self.image.width, y1)))

    def _patterned(
        self, shape: Callable[[ImageDraw.ImageDraw], None], color: RGB, pattern: Pattern
    ) -> None:
        mask = Image.new("L", self.image.size)
        shape(ImageDraw.Draw(mask))
        tiles = pattern_mask(pattern, self.area.width, self.area.height, (self.area.x, self.area.y))
        if self.ss > 1:
            tiles = tiles.resize(self.image.size, Image.Resampling.NEAREST)
        self.image.paste(color, (0, 0), ImageChops.multiply(mask, tiles))


def polar(cx: float, cy: float, r: float, bearing: float) -> Point:
    """The point ``r`` from (cx, cy) at compass ``bearing`` (degrees clockwise from north)."""
    rad = math.radians(bearing)
    return cx + r * math.sin(rad), cy - r * math.cos(rad)


def vertical_gradient(canvas: Canvas, rect: Rect, stops: Sequence[tuple[float, RGB]]) -> None:
    """Fill ``rect`` with a top-to-bottom gradient through ``stops`` (position 0-1, colour).
    For colour screens; on paper use a ``Pattern``."""
    if rect.width <= 0 or rect.height <= 0:
        return
    column = Image.new("RGB", (1, rect.height))
    span = max(1, rect.height - 1)
    data = []
    for y in range(rect.height):
        t = y / span
        data.append(_blend_stops(stops, t))
    column.putdata(data)
    canvas.image.paste(column.resize((rect.width, rect.height)), (rect.x, rect.y))


def _blend_stops(stops: Sequence[tuple[float, RGB]], t: float) -> RGB:
    if t <= stops[0][0]:
        return stops[0][1]
    for (p0, c0), (p1, c1) in itertools.pairwise(stops):
        if t <= p1:
            f = 0.0 if p1 == p0 else (t - p0) / (p1 - p0)
            return mix(c0, c1, f)
    return stops[-1][1]


def mix(a: RGB, b: RGB, f: float) -> RGB:
    """``a`` blended towards ``b`` by ``f`` (0-1)."""
    f = max(0.0, min(1.0, f))
    return (
        round(a[0] + (b[0] - a[0]) * f),
        round(a[1] + (b[1] - a[1]) * f),
        round(a[2] + (b[2] - a[2]) * f),
    )
