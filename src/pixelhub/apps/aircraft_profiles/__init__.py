"""PixelHub's own side-elevation aircraft drawings for high-resolution screens.

Generic profiles in the manner of fleet charts and technical profile art: level
side elevations built from published dimensions (plain facts: fuselage depth and
fineness, span and sweep, chords, fin height, nacelle size), drawn from smooth
curves. Types that share a fuselage section, wing and tail form a ``Series``;
the fuselage length follows the ICAO type, so an A321 is longer and slimmer than
an A319 on the same wing. Nothing is traced or copied, and there are no logos or
livery patterns.

Colour: a white fuselage with soft cylindrical shading and a hairline edge,
wing and tailplane a tone darker, the airline accent only on the fin (muted,
with a soft gradient) and a hairline cheatline. Paper: a crisp 1-bit line
drawing with light hatching on the fin and nacelles only. Detail is tied to
scale and drops out cleanly at small sizes. Images are RGBA and cached.

Coordinates inside the package are metres: x from the tail to the nose, y down
from the fuselage centre line.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import ImageOps

from pixelhub.apps.aircraft_profiles import airframe, small
from pixelhub.apps.aircraft_profiles.canvas import Canvas
from pixelhub.apps.aircraft_profiles.catalog import (
    BASE,
    FAMILY_LENGTH,
    LENGTH_M,
    Family,
    Profile,
    Series,
    family_for,
    profile_for,
)
from pixelhub.sdk.vector import mix

if TYPE_CHECKING:
    from PIL import Image

    from pixelhub.render import RGB

__all__ = [
    "BASE",
    "FAMILY_LENGTH",
    "LENGTH_M",
    "Family",
    "Profile",
    "Series",
    "aspect",
    "extent",
    "family_for",
    "fit_length",
    "muted",
    "profile_for",
    "render",
]

MARGIN_PX = 2
"""Clear pixels around the drawing."""
NEUTRAL_FIN: RGB = (104, 118, 140)
MEASURE_PPM = 40.0
"""The scale a drawing is measured at: every detail is present."""


def muted(accent: RGB | None) -> RGB:
    """The fin colour: the airline swatch at reduced saturation, or a neutral grey-blue."""
    if accent is None:
        return NEUTRAL_FIN
    grey = round(0.3 * accent[0] + 0.59 * accent[1] + 0.11 * accent[2])
    return mix(mix(accent, (grey, grey, grey), 0.3), (40, 44, 52), 0.12)


def _draw(c: Canvas, p: Profile, accent: RGB) -> None:
    if p.family is Family.HELICOPTER:
        small.helicopter(c, p, accent)
    elif p.family is Family.LIGHT:
        small.light(c, p, accent)
    else:
        airframe.draw(c, p, accent)


@lru_cache(maxsize=128)
def extent(p: Profile) -> tuple[float, float, float, float]:
    """Bounding box of the drawing (x0, y0, x1, y1) in metres: x from the tail, y down
    from the centre line."""
    c = Canvas(MEASURE_PPM, None, paper=False)
    _draw(c, p, NEUTRAL_FIN)
    x0, y0, x1, y1 = c.bounds
    return (x0, y0, x1, y1)


def aspect(p: Profile) -> float:
    """Height over width of the drawing."""
    x0, y0, x1, y1 = extent(p)
    return (y1 - y0) / (x1 - x0)


def fit_length(p: Profile, width: int, height: int) -> int:
    """The fuselage length in pixels at which the drawing fits ``width`` x ``height``."""
    x0, y0, x1, y1 = extent(p)
    pad = 2 * MARGIN_PX + 1
    ppm = min((width - pad) / (x1 - x0), (height - pad) / (y1 - y0))
    return max(8, int(ppm * p.length_m))


@lru_cache(maxsize=96)
def render(
    p: Profile, length_px: int, accent: RGB | None, *, paper: bool, facing_right: bool = True
) -> Image.Image:
    """``p`` drawn with a fuselage ``length_px`` long (RGBA), nose right unless flipped."""
    ppm = length_px / p.length_m
    x0, y0, x1, y1 = extent(p)
    pad = MARGIN_PX / ppm
    c = Canvas(ppm, (x0 - pad, y0 - pad, x1 + pad, y1 + pad), paper=paper)
    _draw(c, p, muted(accent))
    image = c.done()
    return image if facing_right else ImageOps.mirror(image)
