"""Colour correction for the LED panel: per-channel gain and gamma as one Pillow LUT."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image

    from pixelhub.settings import ColourCorrection

LEVELS = 256


def channel_table(gain_percent: int, gamma: float) -> list[int]:
    """``out = round(255 * gain * (in / 255) ** gamma)`` for every 8-bit input."""
    top = LEVELS - 1
    gain = gain_percent / 100
    return [round(top * gain * (value / top) ** gamma) for value in range(LEVELS)]


def colour_table(colour: ColourCorrection) -> list[int] | None:
    """A 768-entry ``Image.point`` table (R, G, then B); None when it would change nothing."""
    if colour.identity:
        return None
    return [
        entry
        for gain in (colour.red, colour.green, colour.blue)
        for entry in channel_table(gain, colour.gamma)
    ]


def apply_table(image: Image.Image, table: list[int] | None) -> Image.Image:
    return image if table is None else image.point(table)
