"""Bundled BDF fonts. See README.md in this directory for sources and licences."""

from __future__ import annotations

from functools import cache
from importlib.resources import files

from pixelhub.render.font import BitmapFont

FONT_NAMES: tuple[str, ...] = ("tom-thumb", "4x6", "5x8", "6x10", "7x13B", "9x18B", "10x20")


@cache
def load_font(name: str) -> BitmapFont:
    """Load a bundled font by name (parsed once per process)."""
    if name not in FONT_NAMES:
        raise KeyError(f"unknown font {name!r}; bundled fonts: {', '.join(FONT_NAMES)}")
    source = files("pixelhub.render.fonts").joinpath(f"{name}.bdf").read_text(encoding="latin-1")
    return BitmapFont.parse(source, name)
