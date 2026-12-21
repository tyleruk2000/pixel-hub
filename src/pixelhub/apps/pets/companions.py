"""Pose the current companion on its little patch of ground."""

from __future__ import annotations

from PIL import Image, ImageDraw

from pixelhub.sdk import Align, Canvas, load_font

from .scenery import BLACK, SCENES, WHITE, grid, landscape, wave
from .sprites import Habitat, Species, sprite

COMPACT = 40


def _reaction(pen: ImageDraw.ImageDraw, action: str, tick: int, x: int, y: int, *, s: int) -> None:
    if action == "play":
        y -= wave(tick, 5) * s
        pen.ellipse((x - 3 * s, y - 3 * s, x + 3 * s, y + 3 * s), "#fc6475", "#301b43")
        pen.line((x - 2 * s, y - 2 * s, x + 2 * s, y + 2 * s), "#fce793", s)
        pen.point((x, y - 2 * s), WHITE)
    elif action == "feed":
        y += wave(tick // 2, 2) * s
        pen.ellipse((x - 3 * s, y - 2 * s, x + 3 * s, y + 3 * s), "#f94d50", "#4e204d")
        pen.line((x, y - 2 * s, x + s, y - 4 * s), "#5ae66d", s)
        pen.line((x - s, y - s, x - s, y), WHITE, s)
    elif action == "pet":
        y -= wave(tick // 2, 4) * s
        pen.polygon(
            [
                (x + a * s, y + b * s)
                for a, b in (
                    (-3, -1),
                    (-2, -2),
                    (-1, -2),
                    (0, -1),
                    (1, -2),
                    (2, -2),
                    (3, -1),
                    (3, 0),
                    (0, 3),
                    (-3, 0),
                )
            ],
            "#ff5579",
            "#a62654",
        )
        pen.point((x - s, y - s), WHITE)


def _name(canvas: Canvas, name: str, y: int, *, paper: bool) -> None:
    w, h = canvas.width, canvas.height
    font = load_font("4x6" if h <= COMPACT or w < 6 * 12 + 4 else "6x10")
    scale = max(1, min(w // (font.text_width(name) + 4), h // 54, w // 45))
    x = w // 2
    width = (font.text_width(name) + 4) * scale
    height = font.line_height * scale
    y = min(h - height, y)
    canvas.rect(x - width // 2, y, width, height, (0, 0, 0) if paper else (24, 19, 47), filled=True)
    canvas.text(x, y, name, font, (255, 255, 255), scale=scale, align=Align.CENTER)


def portrait(
    canvas: Canvas,
    species: Species,
    place: Habitat,
    name: str,
    tick: int,
    *,
    action: str,
    paper: bool,
) -> None:
    w, h = grid(canvas.width, canvas.height)
    frame = landscape(w, h, place, tick, paper=paper)
    pen = ImageDraw.Draw(frame)
    scale = max(1, min(w // 42, h // 31))
    x = w // 2
    floor = h * 4 // 5 if name else h * 6 // 7
    if h > w:
        floor = h * 3 // 4
    ground = BLACK if paper else SCENES[place][4]
    pen.ellipse((x - 13 * scale, floor - 2 * scale, x + 13 * scale, floor + scale), ground)
    still = paper or bool(action)
    hop = (
        wave(tick, 4)
        if action == "play"
        else (wave(tick, 3) if tick % 48 in range(6) and not still else 0)
    )
    nod = action in ("pet", "feed") and tick % 6 in range(3)
    if not still and species in ("robot", "dragon"):
        hop = 1 + wave(tick // 3, 2)
    blink = not paper and (tick % 36 in (19, 20) or (action == "pet" and tick % 10 in range(7)))
    pet = sprite(
        species,
        blink=blink,
        breathe=nod or bool(tick // 8 % 2),
        wag=bool(tick // 4 % 2),
        paper=paper,
    )
    pet = pet.resize((31 * scale, 23 * scale), Image.Resampling.NEAREST)
    top = max(-scale, floor - pet.height - hop * scale)
    frame.paste(pet, (x - pet.width // 2, top), pet)
    _reaction(pen, action, tick, x - 18 * scale, floor - 11 * scale, s=scale)
    canvas.image.paste(frame.resize(canvas.image.size, Image.Resampling.NEAREST))
    if name:
        _name(canvas, name, (floor + scale) * canvas.height // h, paper=paper)
