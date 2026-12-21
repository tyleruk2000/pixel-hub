"""Whole-screen animations: starfield, plasma and glyph rain.

Each is a pure function of the time ``t`` (seconds) and the canvas size; caches only
hold precomputed tables, never state that would make a frame depend on the previous one.
"""

from __future__ import annotations

import math
from functools import cache

from PIL import Image, ImageChops

from pixelhub.apps.animations.noise import unit
from pixelhub.sdk import RGB, Canvas, load_font

# -- starfield ------------------------------------------------------------------------------

STARS = 90
STAR_TINT: RGB = (200, 215, 255)


def starfield(canvas: Canvas, t: float) -> None:
    """Stars streaming out of the centre; each respawns at a new angle every pass."""
    w, h = canvas.width, canvas.height
    cx, cy = w / 2, h / 2
    reach = math.hypot(cx, cy)
    for i in range(STARS):
        speed = 0.18 + 0.32 * unit(i, 1)
        travel = t * speed + unit(i, 2)
        lap = math.floor(travel)
        depth = 1.0 - (travel - lap)  # 1 far .. 0 near
        angle = 2 * math.pi * unit(i, lap, 3)
        dx, dy = math.cos(angle), math.sin(angle)
        for lag, dim in ((0.0, 1.0), (0.035, 0.35)):
            z = min(1.0, depth + lag)
            r = reach * 0.06 / max(z, 0.04)
            x, y = round(cx + dx * r), round(cy + dy * r)
            level = dim * min(1.0, 1.8 * (1.0 - z) ** 1.5)
            color = (
                round(STAR_TINT[0] * level),
                round(STAR_TINT[1] * level),
                round(STAR_TINT[2] * level),
            )
            canvas.pixel(x, y, color)
            if lag == 0.0 and z < 0.22:  # noqa: PLR2004 - close stars are two pixels
                canvas.pixel(x + round(dx), y + round(dy), color)


# -- plasma ---------------------------------------------------------------------------------

PALETTES: dict[str, tuple[RGB, ...]] = {
    "sunset": ((0, 0, 0), (120, 20, 80), (255, 110, 40), (255, 200, 90), (40, 0, 60)),
    "ocean": ((0, 0, 0), (0, 40, 110), (0, 160, 200), (180, 240, 255), (0, 20, 60)),
    "aurora": ((0, 0, 0), (0, 90, 60), (40, 220, 120), (120, 60, 200), (10, 0, 40)),
    "ember": ((0, 0, 0), (90, 0, 0), (230, 60, 0), (255, 180, 40), (40, 0, 0)),
}
"""Colour stops, cycled smoothly around the 256-entry table (each starts dark)."""


@cache
def plasma_lut(name: str) -> tuple[int, ...]:
    """The palette as a flat 256 x RGB table for ``Image.putpalette``."""
    stops = PALETTES[name]
    table: list[int] = []
    for i in range(256):
        pos = i / 256 * len(stops)
        a, b = stops[int(pos)], stops[(int(pos) + 1) % len(stops)]
        f = (1 - math.cos((pos - int(pos)) * math.pi)) / 2
        table.extend(round(a[c] + (b[c] - a[c]) * f) for c in range(3))
    return tuple(table)


@cache
def plasma_layers(width: int, height: int) -> tuple[Image.Image, Image.Image]:
    """Two greyscale wave fields twice the canvas size; frames crop and add them."""
    w2, h2 = width * 2, height * 2
    waves = Image.new("L", (w2, h2))
    rings = Image.new("L", (w2, h2))
    waves.putdata(
        [
            round(64 * (2 + math.sin(x / 9.0) + math.sin((x + y) / 13.0))) % 256
            for y in range(h2)
            for x in range(w2)
        ]
    )
    rings.putdata(
        [
            round(64 * (2 + math.sin(math.hypot(x - w2 / 2, y - h2 / 2) / 6.0) + math.sin(y / 7.0)))
            % 256
            for y in range(h2)
            for x in range(w2)
        ]
    )
    return waves, rings


def plasma(canvas: Canvas, t: float, palette: str) -> None:
    """Two drifting wave fields summed modulo 256, through a rotating colour table.

    Everything per frame runs in Pillow's C code: two crops, one modular add, one
    palette lookup. The trigonometry is done once per size.
    """
    w, h = canvas.width, canvas.height
    waves, rings = plasma_layers(w, h)
    ax = round((math.sin(t * 0.31) + 1) / 2 * w)
    ay = round((math.cos(t * 0.23) + 1) / 2 * h)
    bx = round((math.cos(t * 0.17) + 1) / 2 * w)
    by = round((math.sin(t * 0.29) + 1) / 2 * h)
    field = ImageChops.add_modulo(
        waves.crop((ax, ay, ax + w, ay + h)), rings.crop((bx, by, bx + w, by + h))
    )
    lut = plasma_lut(palette)
    shift = int(t * 40) % 256 * 3
    field.putpalette(lut[shift:] + lut[:shift])
    canvas.image.paste(field.convert("RGB"))


# -- glyph rain -----------------------------------------------------------------------------

RAIN_GLYPHS = "0123456789+=*<>:|ÆØÞßðþ§¤µ¥ŁŊŒ"
"""An original set from the bundled 4x6 font's Latin coverage."""
RAIN_HEAD: RGB = (210, 255, 215)
RAIN_TAIL: RGB = (30, 220, 90)


def rain(canvas: Canvas, t: float) -> None:
    """Columns of falling glyphs: a bright head and a fading trail; glyphs flicker."""
    font = load_font("4x6")
    pitch_x, pitch_y = 4, 6
    columns, rows = canvas.width // pitch_x, canvas.height // pitch_y + 1
    for c in range(columns):
        speed = 5.0 + 9.0 * unit(c, 1)
        length = 4 + int(8 * unit(c, 2))
        period = rows + length + int(rows * unit(c, 3))
        travel = t * speed + period * unit(c, 4)
        lap = int(travel // period)
        head = int(travel - lap * period)
        for k in range(length):
            row = head - k
            if not 0 <= row < rows:
                continue
            flicker = int(t * (2 + 6 * unit(c, row, 5)))
            glyph = RAIN_GLYPHS[int(unit(c, row, lap, flicker) * len(RAIN_GLYPHS))]
            if k == 0:
                color = RAIN_HEAD
            else:
                level = (1 - k / length) ** 1.5
                color = (
                    round(RAIN_TAIL[0] * level),
                    round(RAIN_TAIL[1] * level),
                    round(RAIN_TAIL[2] * level),
                )
            canvas.text(c * pitch_x, row * pitch_y, glyph, font, color)
