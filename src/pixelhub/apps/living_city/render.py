"""Render each landscape once per hub tick, then crop for each display."""

# Pixel geometry.
from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

from PIL import Image, ImageDraw

from pixelhub.apps.living_city import alpine, art, coast, cyberpunk, desert, worlds_a, worlds_b
from pixelhub.apps.living_city.art import INK, WHITE, Scene

# The landscape owns both its still and moving layers. Reuse each still across ticks.
Backdrop = Callable[[Scene], Image.Image]
Motion = Callable[[Image.Image, Scene, int], None]


def _alley(img: Image.Image, s: Scene, tick: int) -> None:
    cyberpunk.motion(ImageDraw.Draw(img), s, tick)


def _desert(img: Image.Image, s: Scene, tick: int) -> None:
    desert.motion(ImageDraw.Draw(img), s, tick)


def _river(img: Image.Image, s: Scene, tick: int) -> None:
    art.transport(ImageDraw.Draw(img), s, tick)


_LAYERS: dict[str, tuple[Backdrop, Motion]] = {
    key: pair
    for names, pair in (
        (("alley", "skyport", "highway"), (cyberpunk.backdrop, _alley)),
        (("alpenglow", "aurora", "falls"), (alpine.backdrop, alpine.motion)),
        (("canyon", "dunes"), (desert.backdrop, _desert)),
        (("lighthouse", "observatory"), (coast.backdrop, coast.motion)),
        (
            ("ocean", "orbital", "market", "railway", "island", "kingdom"),
            (worlds_a.backdrop, worlds_a.motion),
        ),
        (
            ("forest", "alien", "volcano", "arctic", "circuit", "countryside"),
            (worlds_b.backdrop, worlds_b.motion),
        ),
    )
    for key in names
}


def _layers(district: str) -> tuple[Backdrop, Motion]:
    return _LAYERS.get(district, (art.backdrop, _river))


@lru_cache(maxsize=8)
def backdrop(s: Scene) -> Image.Image:
    paint, _ = _layers(s.district)
    return paint(s)


@lru_cache(maxsize=4)
def animate(s: Scene, tick: int, precip: str, *, flight: bool) -> Image.Image:
    img = backdrop(s).copy()
    _, move = _layers(s.district)
    move(img, s, tick)
    d = ImageDraw.Draw(img)
    w, h = s.width, s.height
    if s.district not in ("ocean", "orbital"):
        art.sky_event(d, s, tick)
    if flight:
        x = (tick + w // 2) % (w + 18) - 9
        y = max(9, h // 6)
        for j, line in enumerate(("..#.....", "#..#....", "########", "...#....", "..#.....")):
            for i, dot in enumerate(line):
                if dot == "#":
                    d.point((x + i, y + j), fill=INK if s.paper or s.phase == "day" else WHITE)
    if move is _river:
        art.shoreline(d, s, tick)
    _foreground(d, s, tick)
    if precip:
        for i in range(w * h // 140):
            snow = precip == "snow"
            x = (i * 79 - tick // 3 + (i * i % 37)) % w
            y = (i * 43 + tick * (1 if snow else 3 + i % 3)) % h
            d.line(
                (x, y, x if snow else x - 1, y if snow else y + 2),
                fill=INK if s.paper else WHITE if snow else (142, 174, 216),
            )
    return img


def _foreground(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    if s.layer == "skyline":
        for x in range(0, w, max(3, h // 15)):
            top = h - 2 - (x * 31 % max(3, h // 5))
            d.rectangle((x, top, x + max(3, h // 15) - 1, h), fill=INK)
            for floor in range(top + 2, h, 4):
                if (x + floor + tick // 16) % 5:
                    d.point((x + 1, floor), fill=WHITE if s.paper else (255, 192, 94))
    if s.layer == "fireflies":
        for i in range(1, max(12, w // 4)):
            x = (i * 47 + tick // (3 + i % 5)) % w
            y = h // 3 + (i * 17 + abs((tick + i * 7) % 20 - 10)) % max(1, h * 2 // 3)
            d.point(
                (x, y), fill=INK if s.paper else (255, 247, 100) if (tick // 3 + i) % 4 else WHITE
            )
    if s.layer == "airship":
        x = (tick // 2 + w // 2) % (w + 34) - 17
        y = h // 3
        r = max(6, h // 10)
        d.ellipse((x - r, y - r // 3, x + r, y + r // 3), fill=INK, outline=WHITE)
        d.line((x - r + 2, y, x + r - 2, y), fill=WHITE if s.paper else (255, 109, 83))
        d.rectangle((x - r // 3, y + r // 3, x + r // 3, y + r // 2), fill=INK)
