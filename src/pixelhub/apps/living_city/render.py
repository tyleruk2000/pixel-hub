"""Render each landscape once per hub tick, then crop for each display."""

# Pixel geometry.
from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

from PIL import Image, ImageDraw

from pixelhub.apps.living_city import alpine, art, coast, cyberpunk, desert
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


def _layers(district: str) -> tuple[Backdrop, Motion]:
    if district in ("alley", "skyport", "highway"):
        return cyberpunk.backdrop, _alley
    if district in ("alpenglow", "aurora", "falls"):
        return alpine.backdrop, alpine.motion
    if district in ("canyon", "dunes"):
        return desert.backdrop, _desert
    if district in ("lighthouse", "observatory"):
        return coast.backdrop, coast.motion
    return art.backdrop, _river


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
