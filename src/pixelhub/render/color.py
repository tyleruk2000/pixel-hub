"""RGB colours, a small named palette, and a Pydantic type for colour config."""

from __future__ import annotations

import re
from typing import Annotated, TypeAlias

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

RGB: TypeAlias = tuple[int, int, int]
"""An 8-bit-per-channel colour."""

BLACK: RGB = (0, 0, 0)
WHITE: RGB = (255, 255, 255)
RED: RGB = (255, 0, 0)
GREEN: RGB = (0, 255, 0)
BLUE: RGB = (0, 0, 255)
CYAN: RGB = (0, 255, 255)
MAGENTA: RGB = (255, 0, 255)
YELLOW: RGB = (255, 255, 0)
AMBER: RGB = (255, 176, 0)
ORANGE: RGB = (255, 110, 0)
PHOSPHOR: RGB = (51, 255, 102)
ICE: RGB = (120, 200, 255)

PALETTE: dict[str, RGB] = {
    "black": BLACK,
    "white": WHITE,
    "red": RED,
    "green": GREEN,
    "blue": BLUE,
    "cyan": CYAN,
    "magenta": MAGENTA,
    "yellow": YELLOW,
    "amber": AMBER,
    "orange": ORANGE,
    "phosphor": PHOSPHOR,
    "ice": ICE,
}

_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def parse_color(value: object) -> RGB:
    """Parse a palette name, ``#rrggbb`` string or 3-sequence of 0-255 ints."""
    if isinstance(value, str):
        named = PALETTE.get(value.strip().lower())
        if named is not None:
            return named
        match = _HEX.match(value.strip())
        if match is None:
            names = ", ".join(sorted(PALETTE))
            raise ValueError(f"not a colour: {value!r}; expected '#rrggbb' or one of: {names}")
        raw = int(match.group(1), 16)
        return ((raw >> 16) & 0xFF, (raw >> 8) & 0xFF, raw & 0xFF)
    if isinstance(value, (tuple, list)) and len(value) == 3:  # noqa: PLR2004
        channels = tuple(value)
        if all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in channels):  # noqa: PLR2004
            return (channels[0], channels[1], channels[2])
    raise ValueError(f"not a colour: {value!r}")


def to_hex(color: RGB) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)


def scale(color: RGB, factor: float) -> RGB:
    """Multiply each channel by ``factor`` (clamped to 0-255)."""
    r, g, b = (max(0, min(255, round(c * factor))) for c in color)
    return (r, g, b)


ColorValue = Annotated[
    RGB,
    BeforeValidator(parse_color),
    PlainSerializer(to_hex, return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "format": "color",
            "description": "Colour as '#rrggbb' or a palette name: " + ", ".join(sorted(PALETTE)),
            "examples": ["amber", "#ffb000"],
        }
    ),
]
"""Pydantic field type: accepts names or hex, stores RGB, serialises as hex."""
