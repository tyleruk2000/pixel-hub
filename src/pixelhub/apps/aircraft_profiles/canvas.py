"""The drawing surface for profile art: metres in, a supersampled RGBA sprite out.

Colour draws at 4x and box-filters down; paper draws 1-bit directly (ink or
paper, alpha 0 or 255) so nothing needs thresholding. With no image (``dry``)
the canvas only records the bounds of what would be drawn, which is how a
drawing's extent is measured.
"""

from __future__ import annotations

import itertools
import math
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw

from pixelhub.sdk.vector import Pattern, mix, pattern_mask

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.render import RGB

Pt = tuple[float, float]
Box = tuple[float, float, float, float]
SUPERSAMPLE = 4
INK: RGB = (0, 0, 0)
PAPER: RGB = (255, 255, 255)
FULL_WEIGHT = 420
"""Fuselage length (px) from which hairlines are a full pixel wide."""
MIN_WEIGHT = 0.6


def gradient(stops: Sequence[tuple[float, RGB]], t: float) -> RGB:
    if t <= stops[0][0]:
        return stops[0][1]
    for (p0, c0), (p1, c1) in itertools.pairwise(stops):
        if t <= p1:
            return mix(c0, c1, 0.0 if p1 == p0 else (t - p0) / (p1 - p0))
    return stops[-1][1]


class Canvas:
    """Draws geometry given in metres (x from the tail, y down from the centre line)."""

    def __init__(self, ppm: float, box: Box | None, *, paper: bool) -> None:
        self.ppm = ppm
        """Output pixels per metre: what level-of-detail decisions are made from."""
        self.paper = paper
        self.dry = box is None
        self.ss = 1 if paper else SUPERSAMPLE
        self.k = ppm * self.ss
        self.bounds: list[float] = [math.inf, math.inf, -math.inf, -math.inf]
        x0, y0, x1, y1 = box or (0.0, 0.0, 1.0, 1.0)
        self.ox, self.oy = -x0 * self.k, -y0 * self.k
        self.size = (
            max(1, math.ceil((x1 - x0) * ppm)) * self.ss,
            max(1, math.ceil((y1 - y0) * ppm)) * self.ss,
        )
        self.image = Image.new("RGBA", (1, 1) if self.dry else self.size, (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        weight = max(MIN_WEIGHT, min(1.0, (x1 - x0) * ppm / FULL_WEIGHT))
        self.hair = 1.0 if paper else weight * self.ss

    # -- coordinates -----------------------------------------------------------------------------

    def px(self, metres: float) -> float:
        """A length in output pixels."""
        return metres * self.ppm

    def xy(self, pts: Sequence[Pt]) -> list[Pt]:
        b = self.bounds
        for x, y in pts:
            b[0], b[1], b[2], b[3] = min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y)
        if self.paper:  # whole pixels: hairlines stay one pixel wide
            return [(round(self.ox + x * self.k), round(self.oy + y * self.k)) for x, y in pts]
        return [(self.ox + x * self.k, self.oy + y * self.k) for x, y in pts]

    def _w(self, width: float) -> int:
        return max(1, round(self.hair * width))

    def _region(self, xy: Sequence[Pt], pad: int = 0) -> tuple[int, int, int, int] | None:
        xs, ys = [p[0] for p in xy], [p[1] for p in xy]
        x0, y0 = max(0, math.floor(min(xs)) - pad), max(0, math.floor(min(ys)) - pad)
        x1 = min(self.size[0], math.ceil(max(xs)) + 1 + pad)
        y1 = min(self.size[1], math.ceil(max(ys)) + 1 + pad)
        return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None

    def _mask(self, xy: Sequence[Pt], region: tuple[int, int, int, int], value: int) -> Image.Image:
        x0, y0, x1, y1 = region
        mask = Image.new("L", (x1 - x0, y1 - y0))
        ImageDraw.Draw(mask).polygon([(x - x0, y - y0) for x, y in xy], fill=value)
        return mask

    # -- shapes ----------------------------------------------------------------------------------

    def fill(self, pts: Sequence[Pt], colour: RGB) -> None:
        xy = self.xy(pts)
        if not self.dry:
            self.draw.polygon(xy, fill=(*colour, 255))

    def shade(
        self,
        pts: Sequence[Pt],
        stops: Sequence[tuple[float, RGB]],
        span: tuple[float, float] | None = None,
    ) -> None:
        """Fill with a vertical gradient over the shape's own height (or ``span``, metres)."""
        xy = self.xy(pts)
        region = None if self.dry else self._region(xy)
        if region is None:
            return
        x0, y0, x1, y1 = region
        if span is None:
            top, bottom = min(p[1] for p in xy), max(p[1] for p in xy)
        else:
            top, bottom = self.oy + span[0] * self.k, self.oy + span[1] * self.k
        height = max(1.0, bottom - top)
        column = Image.new("RGB", (1, y1 - y0))
        column.putdata([gradient(stops, (y + 0.5 - top) / height) for y in range(y0, y1)])
        band = column.resize((x1 - x0, y1 - y0))
        self.image.paste(band, (x0, y0), self._mask(xy, region, 255))

    def tint(self, pts: Sequence[Pt], colour: RGB, alpha: int) -> None:
        """A translucent fill, composited over what is there (colour only)."""
        xy = self.xy(pts)
        region = None if self.dry or self.paper else self._region(xy)
        if region is None:
            return
        layer = Image.new("RGBA", (region[2] - region[0], region[3] - region[1]), (*colour, 0))
        layer.putalpha(self._mask(xy, region, alpha))
        self.image.alpha_composite(layer, region[:2])

    def hatch(self, pts: Sequence[Pt], pattern: Pattern = Pattern.HATCH) -> None:
        """A 1-bit pattern inside the shape (paper)."""
        xy = self.xy(pts)
        region = None if self.dry else self._region(xy)
        if region is None:
            return
        x0, y0, x1, y1 = region
        tiles = pattern_mask(pattern, x1 - x0, y1 - y0, (x0, y0))
        self.image.paste((*INK, 255), (x0, y0), ImageChops.multiply(self._mask(xy, region, 255), tiles))

    def stroke(
        self, pts: Sequence[Pt], colour: RGB, width: float = 1.0, *, closed: bool = False
    ) -> None:
        """A hairline (``width`` in hairlines) along ``pts``."""
        xy = self.xy(pts)
        if self.dry:
            return
        if closed:
            xy = [*xy, xy[0]]
        w = self._w(width)
        self.draw.line(xy, fill=(*colour, 255), width=w, joint="curve" if w > 1 else None)

    def ellipse(  # noqa: PLR0913 - a drawing primitive
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        colour: RGB,
        *,
        alpha: int = 255,
        outline: float | None = None,
    ) -> None:
        """A filled ellipse (translucent with ``alpha``), or an outline ``outline`` hairlines wide."""
        (x0, y0), (x1, y1) = self.xy([(cx - rx, cy - ry), (cx + rx, cy + ry)])
        if self.dry:
            return
        x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
        if outline is not None:
            self.draw.ellipse((x0, y0, x1, y1), outline=(*colour, 255), width=self._w(outline))
        elif alpha >= 255:  # noqa: PLR2004
            self.draw.ellipse((x0, y0, x1, y1), fill=(*colour, 255))
        elif not self.paper:
            region = self._region([(x0, y0), (x1, y1)])
            if region is None:
                return
            rx0, ry0 = region[:2]
            mask = Image.new("L", (region[2] - rx0, region[3] - ry0))
            ImageDraw.Draw(mask).ellipse((x0 - rx0, y0 - ry0, x1 - rx0, y1 - ry0), fill=alpha)
            layer = Image.new("RGBA", mask.size, (*colour, 0))
            layer.putalpha(mask)
            self.image.alpha_composite(layer, (rx0, ry0))

    def box(self, x0: float, y0: float, x1: float, y1: float, colour: RGB) -> None:
        """A filled rectangle; on paper it is snapped to whole pixels, at least one each way."""
        (ax, ay), (bx, by) = self.xy([(x0, y0), (x1, y1)])
        if self.dry:
            return
        if self.paper:
            bx, by = max(bx - 1, ax), max(by - 1, ay)
        self.draw.rectangle((ax, ay, bx, by), fill=(*colour, 255))

    def done(self) -> Image.Image:
        if self.ss == 1:
            return self.image
        return self.image.convert("RGBa").reduce(self.ss).convert("RGBA")
