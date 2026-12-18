"""The bundled scalable typeface (IBM Plex Sans) for high-resolution render profiles.

Matrix layouts stay on bitmap fonts (ADR-3). E-paper and colour layouts need
type that scales with the display, so ``Canvas.scaled_text`` draws this family
with FreeType: crisp 1-bit glyphs for e-paper, anti-aliased for colour.
"""

from __future__ import annotations

import logging
from functools import cache
from importlib.resources import as_file, files
from typing import Literal

from PIL import ImageFont, features

Weight = Literal["regular", "semibold"]

_FILES: dict[Weight, str] = {
    "regular": "IBMPlexSans-Regular.ttf",
    "semibold": "IBMPlexSans-SemiBold.ttf",
}
MIN_SIZE = 6
MAX_SIZE = 1000


@cache
def _layout_engine() -> ImageFont.Layout:
    """Use the reference text shaping engine whenever the host supports it."""
    if features.check_feature("raqm"):
        return ImageFont.Layout.RAQM
    logging.getLogger(__name__).warning(
        "Pillow lacks RAQM. Using BASIC layout for high-resolution text, which may change "
        "spacing. Install libfribidi0 on Debian or Ubuntu, or use Homebrew Python and "
        "fribidi on macOS. Restart PixelHub after installation."
    )
    return ImageFont.Layout.BASIC


@cache
def scalable_font(size: int, weight: Weight = "regular") -> ImageFont.FreeTypeFont:
    """The bundled face at ``size`` pixels (em size), loaded once per size and weight."""
    if not MIN_SIZE <= size <= MAX_SIZE:
        raise ValueError(f"font size must be {MIN_SIZE}-{MAX_SIZE} pixels, got {size}")
    resource = files("pixelhub.render.fonts").joinpath(_FILES[weight])
    with as_file(resource) as path:
        return ImageFont.truetype(str(path), size, layout_engine=_layout_engine())


def cap_height(size: int, weight: Weight = "regular") -> int:
    """Height of capital letters and digits above the baseline, in pixels."""
    box = scalable_font(size, weight).getbbox("H0", anchor="ls")
    return round(-box[1])
