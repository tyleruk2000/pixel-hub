"""Pixel landscapes composed for the output aspect ratio."""

from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageDraw

from .sprites import Habitat

SCENES = {
    # high sky, horizon, distant ridge, near ridge, foliage, lawn, glint, bloom
    "meadow": (
        "#292256",
        "#ff937b",
        "#743c75",
        "#432753",
        "#1f243e",
        "#316465",
        "#8ace77",
        "#ffce63",
    ),
    "lagoon": (
        "#091945",
        "#50e7d7",
        "#32759a",
        "#1b4569",
        "#131f40",
        "#145874",
        "#4fb8c1",
        "#ff8acc",
    ),
    "starlight": (
        "#090d2b",
        "#904b9f",
        "#483878",
        "#2d285c",
        "#171834",
        "#382d64",
        "#9184d5",
        "#75f3e5",
    ),
}

WHITE = "#ffffff"
BLACK = "#000000"
PAPER = (WHITE, WHITE, WHITE, WHITE, BLACK, WHITE, BLACK, BLACK)


def grid(width: int, height: int) -> tuple[int, int]:
    unit = max(1, max(width, height) // 240)
    return max(1, width // unit), max(1, height // unit)


def gradient(pen: ImageDraw.ImageDraw, w: int, h: int, high: str, low: str) -> None:
    start = bytes.fromhex(high[1:])
    end = bytes.fromhex(low[1:])
    for y in range(h):
        colour = bytes(a + (b - a) * y // h for a, b in zip(start, end, strict=True))
        pen.line((0, y, w - 1, y), "#" + colour.hex())


def wave(t: int, amplitude: int) -> int:
    """Integer triangular wave, going from zero to amplitude and back."""
    return amplitude - abs(t % (2 * amplitude) - amplitude)


def star(pen: ImageDraw.ImageDraw, x: int, y: int, colour: str, radius: int = 1) -> None:
    pen.line((x - radius, y, x + radius, y), colour)
    pen.line((x, y - radius, x, y + radius), colour)


def _planet(pen: ImageDraw.ImageDraw, place: Habitat, w: int, h: int, *, paper: bool) -> None:
    x, y, r = w * 4 // 5, h // 4, max(3, min(w, h) // 9)
    if place == "meadow":
        pen.ellipse(
            (x - r, y - r, x + r, y + r),
            WHITE if paper else "#ffda89",
            BLACK if paper else "#ffbb72",
        )
        # Wind-stretched peach clouds.
        for i in range(w // 20):
            left = i * i * 37 % w - w // 8
            top = h // 6 + (i * 7 % max(1, h // 4))
            for j in range(3):
                pen.line(
                    (left + j * 3, top + j, left + w // 10 + j * 2, top + j),
                    BLACK if paper else "#ffc080",
                )
    elif place == "lagoon":
        pen.ellipse(
            (x - r, y - r, x + r, y + r),
            WHITE if paper else "#fffbd2",
            BLACK if paper else "#9befe8",
        )
        pen.ellipse((x - r, y - r, x - 1, y - 1), BLACK if paper else "#c2f4eb")
    else:
        x = w // 5
        pen.ellipse(
            (x - r, y - r, x + r, y + r),
            WHITE if paper else "#e571a1",
            BLACK if paper else "#ffa475",
        )
        pen.arc(
            (x - r + 2, y - r + 2, x + r - 2, y + r - 2), 195, 282, BLACK if paper else "#ffd690"
        )
        pen.line(
            (x - 2 * r, y + r, x + 2 * r, y - r), BLACK if paper else "#ffdfa2", max(1, r // 4)
        )


def _ridges(pen: ImageDraw.ImageDraw, w: int, h: int, place: Habitat, *, paper: bool) -> None:
    _, _, far, near, dark, base, glint, bloom = PAPER if paper else SCENES[place]
    floor = 7 * h // 10
    for i, tone in enumerate((far, near)):
        a = max(3, h // 7)
        for x in range(w):
            offset = x + 43 * i
            rise = wave(offset, a) + wave(offset // 3, a // 2) + wave(offset // 2, 3)
            top = floor - rise - (1 - i) * h // 12
            pen.line((x, top, x, floor), tone)
            if paper:
                pen.point((x, top), BLACK)
    pen.rectangle((0, floor, w, h), base)
    for x in range(0, w, 3):
        tall = 1 + wave(x * 7, max(2, h // 8))
        if place == "starlight":
            pen.line((x, floor - tall // 2, x + 2, floor), dark, 2)
        else:
            pen.polygon([(x - tall // 3, floor), (x, floor - tall), (x + tall // 3, floor)], dark)
    for i in range(w * h // 150):
        x = i * 47 % w
        y = floor + i * i * 13 % max(1, h - floor)
        pen.line((x, y, x + 2, y), glint)
    for i in range(w // 5):
        x = (i * 23 + i * i * 7) % w
        y = h - i * 19 % max(1, h - floor)
        if abs(x - w // 2) < min(w, h) // 3:
            continue
        if place == "lagoon":
            pen.ellipse((x - 3, y, x + 3, y + 1), dark)
        else:
            pen.line((x, y - 2, x, y + 2), glint)
        if i % 2:
            star(pen, x, y - 2, bloom)
            pen.point((x, y - 2), WHITE)


@lru_cache(maxsize=12)
def _landscape(w: int, h: int, place: Habitat, *, paper: bool) -> Image.Image:
    image = Image.new("RGB", (w, h), WHITE)
    pen = ImageDraw.Draw(image)
    if not paper:
        gradient(pen, w, h * 7 // 10, *SCENES[place][:2])
    _planet(pen, place, w, h, paper=paper)
    _ridges(pen, w, h, place, paper=paper)
    return image


def landscape(w: int, h: int, place: Habitat, tick: int, *, paper: bool) -> Image.Image:
    image = _landscape(w, h, place, paper=paper).copy()
    pen = ImageDraw.Draw(image)
    for i in range(max(6, w * h // 350)):
        x = (i * 107 + i * i * 31 + tick // (6 + i % 6)) % w
        y = (i * i * 71 + 7 * i) % max(1, h * 2 // 3)
        phase = (tick + i * 3) % 32
        colour = BLACK if paper else ("#fff1ac" if phase in range(16) else "#ae8ab4")
        if phase in range(4):
            star(pen, x, y, colour)
        else:
            pen.point((x, y), colour)
    return image
