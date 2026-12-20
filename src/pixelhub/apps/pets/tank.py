"""Tide pool with a hand-drawn life cycle, changing currents and swaying kelp."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from PIL import Image, ImageDraw

from pixelhub.sdk import Canvas

from .scenery import BLACK, WHITE, gradient, grid, wave

Theme = Literal["reef", "kelp", "twilight"]
WATER = {
    "reef": (
        "#157db3",
        "#070e35",
        "#123560",
        "#0f1e3e",
        "#348879",
        "#61e49c",
        "#ff7a6f",
        "#77e9ef",
    ),
    "kelp": (
        "#239e91",
        "#0c273a",
        "#144653",
        "#0e2538",
        "#62953c",
        "#c3ed6a",
        "#ffc643",
        "#99ffdf",
    ),
    "twilight": (
        "#6741a1",
        "#140e35",
        "#282051",
        "#151332",
        "#9d3996",
        "#fb77ac",
        "#87ebec",
        "#cdadff",
    ),
}
INK = (WHITE, WHITE, WHITE, BLACK, BLACK, BLACK, BLACK, BLACK)
# Head, fins, stripe. The dark outline is separate from the moving fan tail.
FISH = (
    ("#ff903e", "#fc5057", "#fff4da"),
    ("#57e0ef", "#2289e5", "#fff86f"),
    ("#ffcc42", "#f3793b", "#fffcad"),
    ("#ff78ba", "#c654cd", "#ffe0f4"),
    ("#7be2af", "#15af8e", "#c8ff61"),
    ("#b49afe", "#6346f2", "#ffbffc"),
)
STAGES = (
    ("....###..", "f..#saa#.", "fffsaaea#", "f..#saa#.", "....###.."),
    ("....##.....", "f..#ff###..", "ff#asaasa#.", "ffaaasaaea#", "ff#asaaa##.", "f..#####..."),
    (
        "......##.....",
        ".....#ff###..",
        "f...#aasasa#.",
        "ff##saasaasa#",
        "fffasaaasaea#",
        "ff##saaaass#.",
        "f...#ff####..",
        ".....##......",
    ),
    (
        ".....###.......",
        ".....#ff###....",
        "f...##aasaa##..",
        "ff.#asaasaasa#.",
        "fff#asaasaaaea#",
        "fff#asaffaaaea#",
        "ff.#asaasaaa##.",
        "f...##ff####...",
        ".....###.......",
    ),
)


@lru_cache(maxsize=96)
def _fish(index: int, stage: int, *, flap: bool, paper: bool) -> Image.Image:
    rows = STAGES[stage]
    a, f, s = FISH[index]
    colours = {"#": "#0a193b", "a": a, "s": s, "f": f, "e": "#110e29"}
    image = Image.new("RGBA", (len(rows[0]), len(rows)))
    pen = ImageDraw.Draw(image)
    for y, row in enumerate(rows):
        for x, key in enumerate(row):
            if key == ".":
                continue
            colour = colours[key] if not paper else (WHITE if key == "a" else BLACK)
            # Sweep the tail edge by a pixel without losing its silhouette.
            pen.point((x + int(not x and flap), y), colour)
    return image


@lru_cache(maxsize=12)
def _water(w: int, h: int, theme: Theme, *, paper: bool) -> Image.Image:
    sky, deep, ridge, dark, _, _, _, _ = INK if paper else WATER[theme]
    frame = Image.new("RGB", (w, h), WHITE)
    pen = ImageDraw.Draw(frame, "RGBA")
    if not paper:
        gradient(pen, w, h, sky, deep)
        for x in range(0, w + h, max(8, w // 4)):
            beam = max(2, h // 9)
            pen.polygon(
                [(x, 0), (x + beam, 0), (x - h // 2 + beam, h), (x - h // 2 - beam, h)],
                (125, 255, 255, 17),
            )
    for x in range(w):
        floor = h * 7 // 8
        top = floor - wave(x, max(2, h // 8)) - wave(x // 3, max(2, h // 12))
        pen.line((x, top, x, h), ridge)
        if paper:
            pen.point((x, top), BLACK)
        pen.line((x, floor + wave(x // 3, 2), x, h), dark)
    # Stagger gravel so regular display widths do not produce stripes.
    for i in range(w * h // 108):
        x = ((i * 2654435761) >> 14) % w
        y = h - 1 - ((i * i * 48271) >> 8) % max(1, h // 9)
        pen.line((x, y, x + i % 3, y), WHITE if paper else "#65729a")
    return frame


def _current(pen: ImageDraw.ImageDraw, w: int, h: int, tick: int, colours: tuple[str, ...]) -> None:
    _, _, _, _, stem, leaf, coral, foam = colours
    unit = max(1, min(w, h) // 56)
    for i in range(w // (7 * unit)):
        x = (i * 29 + 4) % w
        floor = h * 7 // 8 + unit
        tall = 3 + (i * i * 17 + 9) % max(1, h // 3)
        for j in range(0, tall, unit):
            # Each blade lags the current at its root.
            drift = (wave(tick // 3 + j // unit + i, 6) - 3) * j // tall
            cx = x + drift * unit
            side = unit if j // unit % 2 else -unit
            pen.line((cx, floor - j, cx + side, floor - j - unit), stem, unit)
            if j // unit % 3 == 0:
                pen.line(
                    (cx, floor - j, cx + 2 * side, floor - j - 2 * unit),
                    leaf if i % 3 else coral,
                    unit,
                )
        bubble_x = x + unit * wave(tick // 4 + i, 3)
        bubble_y = (i * 31 - tick // 2) % floor
        pen.ellipse((bubble_x, bubble_y, bubble_x + unit * 2, bubble_y + unit * 2), outline=foam)
        pen.line((x, wave(tick // 3 + i, 2), x + 3 * unit, wave(tick // 3 + i, 2)), foam)


def _swim(frame: Image.Image, fish: int, stage: int, tick: int, *, paper: bool) -> None:
    w, h = frame.size
    rows = (fish + 1) // 2
    unit = max(1, min(w // 34, h // (rows * 12 + 6)))
    for i in range(fish):
        # Pair a left and right swimmer per band so even grown fish have space.
        rank = i % rows
        offset = w // 2 if i >= rows else 0
        sprite = _fish(i, stage, flap=bool((tick // 3 + i) % 2), paper=paper)
        sprite = sprite.resize(
            (sprite.width * unit, sprite.height * unit), Image.Resampling.NEAREST
        )
        span = (w // 2 if rank + rows < fish else w) - sprite.width - 2
        period = 46 + rank * 8 + i * 3
        phase = (tick + 11 + 27 * i) % (period * 2)
        x = offset + 1 + span * wave(phase, period) // period
        y = h // 12 + (2 * rank + 1) * h * 3 // (8 * rows) - sprite.height // 2
        bob = max(1, (h * 3 // (4 * rows) - sprite.height) // 4)
        y += wave(tick // 3 + i * 5, 2 * bob) - bob
        if phase >= period:
            sprite = sprite.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        frame.paste(sprite, (x, y), sprite)


def aquarium(
    canvas: Canvas,
    theme: Theme,
    fish: int,
    stage: int,
    tick: int,
    *,
    action: str,
    elapsed: int,
    paper: bool,
) -> None:
    w, h = grid(canvas.width, canvas.height)
    frame = _water(w, h, theme, paper=paper).copy()
    pen = ImageDraw.Draw(frame)
    _current(pen, w, h, tick, INK if paper else WATER[theme])
    if action == "feed":
        for i in range(fish * 3):
            x = (i * 97 + tick // 4) % w
            y = (elapsed * h // 48 + i * 17) % (h * 7 // 8)
            r = max(1, h // 80)
            pen.rectangle((x, y, x + r, y + r), "#ffe98a")
    if action == "tap":
        for i in range(3):
            r = ((elapsed + 4 * i) % 16) * min(w, h) // 32
            pen.ellipse((w // 2 - r, h // 2 - r, w // 2 + r, h // 2 + r), outline="#c4f6fc")
        tick += wave(elapsed, 20)
    _swim(frame, fish, stage, tick, paper=paper)
    canvas.image.paste(frame.resize(canvas.image.size, Image.Resampling.NEAREST))
