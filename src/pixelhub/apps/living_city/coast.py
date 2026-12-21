"""A striped light on basalt cliffs and a telescope on a high desert ridge."""

# ruff: noqa: PLR2004, S311  # Pixel geometry and seeded illustration details.
from __future__ import annotations

import math
from random import Random

from PIL import Image, ImageDraw

from pixelhub.apps.living_city.art import INK, WHITE, Scene, mix, sky
from pixelhub.sdk import RGB

SEA: RGB = (9, 32, 65)
FOAM: RGB = (156, 245, 235)
CORAL: RGB = (244, 61, 46)
GOLD: RGB = (255, 207, 89)


def _lamp(s: Scene) -> tuple[int, int, int]:
    return (
        s.width * 29 // 100,
        max(12 if s.height == 32 else 0, s.height * 33 // 100),
        max(1, min(s.width // 21, s.height // 30)),
    )


def _tower(d: ImageDraw.ImageDraw, s: Scene) -> None:
    x, y, u = _lamp(s)
    base = s.height * 68 // 100
    shadow = s.paint.shade
    red = INK if s.paper else CORAL
    ivory = WHITE if s.paper else (255, 236, 196)
    side = INK if s.paper else (79, 76, 120)
    # Alternating bands follow the taper of the tower, with one face in shadow.
    for v in range(y + u, base + 1):
        t = (v - y - u) / max(1, base - y - u)
        r = round((1.1 + t) * u)
        stripe = int(5 * t) % 2
        d.line((x - r, v, x + r, v), fill=red if stripe else ivory)
        d.line((x - r, v, x - r // 2, v), fill=shadow if stripe else side)
        d.point((x + r, v), fill=shadow)
    for i in (2, 5, 8):
        top = y + i * u
        if top < base:
            d.line((x, top, x, top + u - 1), fill=shadow, width=max(1, u // 2))
    d.rectangle((x - u, y - u, x + u, y + u), fill=WHITE, outline=shadow)
    d.line((x, y - 3 * u, x, y - u), fill=shadow, width=max(1, u // 3))
    d.polygon([(x - 2 * u, y - u), (x, y - 3 * u), (x + 2 * u, y - u)], fill=red, outline=shadow)
    d.rectangle((x - 2 * u, y + u, x + 2 * u, y + u + u // 2), fill=shadow)
    if u >= 3:
        d.line((x - 2 * u, y, x + 2 * u, y), fill=shadow)
        for dx in (-2, -1, 1, 2):
            d.line((x + dx * u, y, x + dx * u, y + u), fill=shadow)
    # Attached keeper's cottage.
    a = x - 4 * u
    d.rectangle((a - 2 * u, base - 2 * u, a + 2 * u, base), fill=ivory, outline=shadow)
    d.polygon(
        [
            (a - 3 * u, base - 2 * u),
            (a - 2 * u, base - 3 * u),
            (a + u, base - 3 * u),
            (a + 2 * u, base - 2 * u),
        ],
        fill=red,
    )
    for i in (-1, 1):
        d.rectangle((a + i * u, base - u, a + i * u + u // 2, base - 1), fill=shadow)
        if not s.paper:
            d.point((a + i * u, base - u), fill=GOLD)


def _shore(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h, p = s.width, s.height, s.paint
    horizon = h * 60 // 100
    deep = WHITE if s.paper else SEA
    surf = INK if s.paper else FOAM
    for y in range(horizon, h):
        t = (y - horizon) / (h - horizon)
        d.line((0, y, w, y), fill=deep if s.paper else mix(p.trim, deep, min(1, t * 1.4)))
        if s.paper and y % 3:
            continue
        for _ in range(w // 12):
            x = rng.randrange(w)
            lit = abs(x - w * 0.67) < h * (0.04 + rng.random() * t * 0.28)
            light = (
                INK if s.paper else (255, 170, 102) if lit else mix(deep, surf, rng.random() * 0.65)
            )
            d.line((x, y, x + rng.randint(1, max(2, h // 18)), y), fill=light)
    d.line((0, horizon, w, horizon), fill=INK if s.paper else p.haze)
    # An eroded headland and outlying rock stacks, cut into stepped columns.
    for i, (centre, radius, level) in enumerate(
        ((0.95, 0.19, 0.69), (0.73, 0.04, 0.84), (0.88, 0.11, 0.96), (0.18, 0.31, 1.06))
    ):
        low = round(h * level)
        width = max(2, round(w * radius))
        step = max(1, min(width // 9, h // 36))
        for dx in range(-width, width, step):
            x = round(centre * w) + dx
            height = 0.12 if i == 0 else 0.07 if i == 1 else 0.17 if i == 2 else 0.39
            top = low - round(h * height * (1 - (abs(dx) / width) ** 5)) + rng.randint(-step, step)
            top = min(top, low - 1)
            wall = INK if s.paper else (p.wall if i == 0 else p.shade)
            d.rectangle((x, top, x + step, low), fill=wall)
            d.line((x, top, x + step, top), fill=INK if s.paper else (233, 125, 78))
            if low - top > step:
                end = rng.randint(top + 1, low)
                edge = WHITE if s.paper else p.trim
                d.polygon(
                    [
                        (x, top + 1),
                        (x + step - 1, top + 1),
                        (x + step - 1, end),
                        (x + step // 2, (top + end) // 2),
                    ],
                    fill=WHITE if s.paper else p.wall,
                )
                d.line((x + step - 1, top + 1, x + step - 1, end), fill=edge)
                if step >= 3:
                    d.line((x, top, x + step - 1, top), fill=WHITE if s.paper else (218, 134, 95))
                    d.line((x, top + 1, x + step // 2, top + 1), fill=wall)
            if low < h:
                d.line((x, low, x + step, low), fill=surf)
    # The cliff path and railings catch the last of the light.
    for i in range(16):
        x = round(w * (0.25 + i * 0.012))
        y = round(h * (0.704 + i * 0.014))
        d.line((x, y, x + max(1, w // 60), y), fill=WHITE if s.paper else p.lamp)
        if i % 4 == 0:
            d.line((x, y - h // 26, x, y), fill=WHITE if s.paper else p.trim)
    _tower(d, s)


def _ridge(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h, p = s.width, s.height, s.paint
    for i in range(4):
        origin = h * (52 + i * 12) // 100
        delta = rng.randrange(32)
        for x in range(w):
            wave = (
                math.sin(x * 7 / h + delta)
                + 0.5 * math.sin(x * 14 / h)
                + 0.2 * math.cos(x * 45 / h)
            )
            y = origin + round(wave * h * 0.055) + rng.randint(0, max(1, h // 80))
            col = (p.far, p.trim, p.wall, p.shade)[i]
            if s.paper:
                col = INK if i == 3 or (x + 1) % (5 - i) == 0 else WHITE
            d.line((x, y, x, h), fill=col)
            if s.paper:
                d.point((x, y), fill=INK)
    d.polygon(
        [
            (0, h),
            (0, 4 * h // 5),
            (w // 4, 2 * h // 3),
            (w * 43 // 100, 2 * h // 3),
            (w * 4 // 5, h),
        ],
        fill=p.shade,
    )
    for x in range(0, w, max(2, h // 22)):
        y = h - rng.randint(1, max(2, h // 11))
        u = max(1, h // 45)
        d.polygon([(x, y - u * 2), (x - u, y + u), (x + u, y + u)], fill=p.shade)
        d.line((x, y, x, h), fill=p.shade)


def _galaxy(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    # Star dust along two lanes separated by a darker rift.
    if s.phase == "day" or s.paper or s.overcast:
        return
    w, h = s.width, s.height
    for _ in range(w * h // 5):
        y = rng.randrange(2 * h // 3)
        offset = rng.gauss(0, h * 0.075)
        x = round(w * 0.5 + h * 0.21 - y * 0.88 + offset)
        if abs(offset + h * 0.02 * math.sin(y * 0.09)) < h * 0.012:
            continue
        d.point((x, y), fill=rng.choice((s.paint.far, (92, 68, 162), (54, 105, 170), s.paint.wall)))
    for i in range(w * h // 310):
        x, y = rng.randrange(w), rng.randrange(2 * h // 3)
        if i % 17 == 0:
            d.line((x - 1, y, x + 1, y), fill=s.paint.neon)
            d.line((x, y - 2, x, y + 2), fill=s.paint.neon)
        d.point((x, y), fill=WHITE)


def backdrop(s: Scene) -> Image.Image:
    img = Image.new("RGB", (s.width, s.height))
    d = ImageDraw.Draw(img)
    rng = Random(s.seed)
    sky(d, s, rng)
    if s.district == "lighthouse":
        _shore(d, s, rng)
    else:
        _galaxy(d, s, rng)
        _ridge(d, s, rng)
    return img


def _observatory(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h, p = s.width, s.height, s.paint
    r = max(2, min(h // 8, w // 5))
    x, y = w // 3, h * 57 // 100
    side = INK if s.paper else (44, 53, 110)
    light = WHITE if s.paper else (163, 202, 237)
    glow = WHITE if s.paper else GOLD
    base = h * 71 // 100
    d.rectangle((x - r, y, x + r, base), fill=side, outline=p.shade)
    for i in range(x - r + 1, x + r - 1, max(2, r // 4)):
        d.line((i, y + r // 3, i, y + r // 2), fill=glow, width=max(1, r // 9))
    d.pieslice((x - r, y - r, x + r, y + r), 180, 360, fill=light, outline=p.shade)
    d.pieslice((x - r, y - r, x + r // 2, y + r), 180, 360, fill=side)
    d.line((x - r - 1, y, x + r + 1, y), fill=p.shade, width=max(1, r // 6))
    d.line((x - r, base, x + r, base), fill=light)
    # Narrow access road on the near side of the ridge.
    for i in range(h - base):
        t = i / (h - base)
        a = x + round(r * (0.4 + t) * math.sin(10 * t))
        d.line(
            (a, base + i + 1, a + 1 + round(r * t * 0.36), base + i + 1),
            fill=WHITE if s.paper else side,
        )
        if i % max(2, r // 3) == 1:
            d.point((a - 1, base + i + 1), fill=glow)
    # Articulated telescope on a pivot inside the split dome.
    angle = 0.72 + 0.34 * math.sin(math.tau * tick / 160)
    vx, vy = math.cos(angle), -math.sin(angle)

    def barrel(start: float, end: float, width: float, col: RGB) -> None:
        d.polygon(
            [
                (x + round(r * (a * vx - b * vy)), y + round(r * (a * vy + b * vx)))
                for a, b in ((start, -width), (end, -width), (end, width), (start, width))
            ],
            fill=col,
        )

    barrel(0.36, 2.4, 0.26, p.shade)
    barrel(0.85, 2.12, 0.15, light)
    barrel(1.45, 1.61, 0.2, side)
    barrel(2.34, 2.43, 0.17, WHITE if s.paper else p.neon)
    # Traversing satellite above the ridge.
    if not s.paper and s.phase != "day" and not s.overcast:
        a = w * (tick % 231) // 231
        b = h // 3 - a * h // (4 * w)
        d.line((a - max(1, h // 22), b + 1, a, b), fill=p.trim)
        d.point((a, b), fill=WHITE)


def motion(img: Image.Image, s: Scene, tick: int) -> None:
    d = ImageDraw.Draw(img)
    if s.district == "observatory":
        _observatory(d, s, tick)
        return
    w, h = s.width, s.height
    x, y, u = _lamp(s)
    if not s.paper:
        beam = ImageDraw.Draw(img, "RGBA")
        extent = round(w * 0.84 * math.cos(math.tau * (tick + 6) / 96))
        for i in (3, 2, 1):
            spread = round(abs(extent) * h / w * 0.045 * i)
            beam.polygon(
                [(x, y), (x + extent, y - spread), (x + extent, y + spread)],
                fill=(255, 230, 128, 33),
            )
        beam.ellipse((x - u * 2, y - u * 2, x + u * 2, y + u * 2), fill=(255, 183, 55, 70))
        d.ellipse((x - u // 2, y - u // 2, x + u // 2, y + u // 2), fill=(255, 255, 215))
    for i in range(w // 4):
        a = (i * 73 + tick * (1 + i % 3) // 3) % w
        b = h * (63 + i * 17 % 37) // 100
        if a < w * 0.5 or (a > w * 0.78 and b < h * 0.7):
            continue
        d.line(
            (a, b, a + i % max(2, h // 27), b),
            fill=INK if s.paper else FOAM if i % 3 else s.paint.lamp,
        )
