"""World maps for high-resolution pages: an equirectangular projection and a land layer.

PixelHub has no vector coastlines; ``land_mask`` upscales a coarse 1-bit land
bitmap smoothly (bicubic, then a threshold), which gives rounded, honest-looking
continents at any size without pretending to more detail than the source has.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageFilter

from pixelhub.sdk.vector import Pattern, pattern_mask

if TYPE_CHECKING:
    from pixelhub.render import RGB, Bitmap, Canvas
    from pixelhub.sdk.screen import Rect
    from pixelhub.sdk.vector import Point


@dataclass(frozen=True, slots=True)
class Equirect:
    """Longitude -180..180 across ``rect``, latitude ``top``..``bottom`` down it."""

    rect: Rect
    top: float
    bottom: float

    def xy(self, latitude: float, longitude: float) -> Point:
        lon = (longitude + 180.0) % 360.0 - 180.0
        x = self.rect.x + (lon + 180.0) / 360.0 * self.rect.width
        y = self.rect.y + (self.top - latitude) / (self.top - self.bottom) * self.rect.height
        return x, y

    @classmethod
    def fit(cls, rect: Rect, centre_latitude: float = 5.0) -> Equirect:
        """Square degrees: the latitude span follows from the width (centred as given)."""
        half = 180.0 * rect.height / rect.width
        return cls(rect, centre_latitude + half, centre_latitude - half)


@lru_cache(maxsize=8)
def land_mask(land: Bitmap, width: int, height: int) -> Image.Image:
    """``land`` (white = land) smoothly scaled to ``width`` x ``height``, 1-bit (L 0/255)."""
    source = land.mask(1).convert("L")
    soft = source.resize((width, height), Image.Resampling.BICUBIC)
    soft = soft.filter(ImageFilter.GaussianBlur(max(0.5, width / source.width / 3)))
    return soft.point(lambda v: 255 if v >= 128 else 0)  # noqa: PLR2004


def draw_land(
    canvas: Canvas, rect: Rect, land: Bitmap, colour: RGB, *, pattern: Pattern | None = None
) -> None:
    """Paint the land of ``land`` (covering ``rect``) in ``colour``; paper uses ``pattern``."""
    mask = land_mask(land, rect.width, rect.height)
    if pattern is not None:
        mask = ImageChops.multiply(
            mask, pattern_mask(pattern, rect.width, rect.height, (rect.x, rect.y))
        )
    canvas.image.paste(colour, (rect.x, rect.y), mask)


def land_outline(land: Bitmap, width: int, height: int) -> Image.Image:
    """The coastline of the scaled land as a 1-px mask (for paper's outlined continents)."""
    mask = land_mask(land, width, height)
    return mask.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 0 else 0)


def land_region(
    land: Bitmap,
    world: tuple[float, float],
    view: tuple[float, float, float, float],
    size: tuple[int, int],
) -> Image.Image:
    """The land between longitudes ``view[0]``..``view[1]`` and latitudes ``view[2]`` (north)
    ..``view[3]`` (south), smoothly scaled to ``size`` (1-bit L mask). ``world`` is the
    (top, bottom) latitude the bitmap spans, longitudes -180..180 across it."""
    source = land.mask(1).convert("L")
    top, bottom = world
    west, east, north, south = view

    def sx(lon: float) -> float:
        return (lon + 180.0) / 360.0 * source.width

    def sy(lat: float) -> float:
        return (top - lat) / (top - bottom) * source.height

    box = (sx(west), sy(north), sx(east), sy(south))
    soft = source.transform(size, Image.Transform.EXTENT, box, Image.Resampling.BICUBIC)
    blur = max(0.8, size[0] / max(1.0, box[2] - box[0]) / 3)
    soft = soft.filter(ImageFilter.GaussianBlur(blur))
    return soft.point(lambda v: 255 if v >= 128 else 0)  # noqa: PLR2004
