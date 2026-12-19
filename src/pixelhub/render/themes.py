"""Per-panel colour grading. One small colour cube per palette, no per-pixel Python."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from PIL import Image, ImageFilter

PanelTheme = Literal["instrument", "amber", "blueprint", "midnight", "mint"]

# Peak RGB and luminance curve. Black stays off, saturated signals keep their hue.
_PALETTES = {
    "amber": ((1.0, 0.71, 0.22), 0.86),
    "blueprint": ((0.47, 0.84, 1.0), 0.91),
    "midnight": ((0.78, 0.68, 1.0), 1.12),
    "mint": ((0.43, 1.0, 0.74), 0.9),
}


@lru_cache(maxsize=4)
def _cube(theme: PanelTheme) -> ImageFilter.Color3DLUT:
    peak, gamma = _PALETTES[theme]

    def grade(r: float, g: float, b: float) -> tuple[float, float, float]:
        # Preserve chromatic status indicators and original artwork. Apply the
        # full tint to neutral lettering and scale smoothly through antialiasing.
        value = max(r, g, b)
        keep = min(1.0, (value - min(r, g, b)) * 2.25)
        light = value**gamma * (1 - keep)
        return (r * keep + peak[0] * light, g * keep + peak[1] * light, b * keep + peak[2] * light)

    return ImageFilter.Color3DLUT.generate(9, grade)


def themed(image: Image.Image, theme: PanelTheme) -> Image.Image:
    return image if theme == "instrument" else image.filter(_cube(theme))
