"""Painted sandstone, drifting balloons and a caravan on the slip face of a dune."""

# ruff: noqa: PLR2004, S311  # Pixel geometry and seeded decorative noise.
from __future__ import annotations

import math
from random import Random

from PIL import Image, ImageDraw

from pixelhub.apps.living_city.art import INK, WHITE, Scene, mix, sky
from pixelhub.sdk import RGB


def _tone(s: Scene, day: RGB, dusk: RGB, night: RGB, paper: RGB = INK) -> RGB:
    if s.paper:
        return paper
    return day if s.phase == "day" else night if s.phase == "night" else dusk


def _sky(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    if s.phase == "night" or s.storm:
        sky(d, s, rng)
        return
    w, h = s.width, s.height
    dunes = s.district == "dunes"
    high, middle, low = (19, 117, 180), (116, 216, 221), (255, 203, 153)
    if dunes:
        high, middle, low = (39, 149, 170), (255, 176, 80), (255, 228, 126)
    if s.phase == "twilight":
        high, middle, low = (53, 32, 108), (233, 64, 99), (255, 179, 81)
    x, y = round(w * (0.59 if dunes else 0.65)), round(h * (0.39 if dunes else 0.29))
    r = max(2, min(round(h * (0.17 if dunes else 0.09)), w // 6))
    for j in range(h * 3 // 4):
        t = (j * 42 // h) / 12
        bg = mix(high, middle, t) if t < 1 else mix(middle, low, min(1, t - 1))
        d.line((0, j, w, j), fill=WHITE if s.paper else bg)
        dy = j - y
        if s.paper or abs(dy) > 3 * r:
            continue
        for k in range(8, 0, -1):
            radius = r + k * r // 4
            if abs(dy) <= radius:
                dx = math.isqrt(radius**2 - dy**2)
                d.line((x - dx, j, x + dx, j), fill=mix(bg, (255, 222, 94), (9 - k) ** 2 / 120))
    if s.paper:
        d.ellipse((x - r, y - r, x + r, y + r), outline=INK, width=max(1, r // 10))
    else:
        for dy in range(-r, r + 1):
            if dy > r // 3 and dy % max(3, r // 4) == 0:
                continue
            dx = math.isqrt(r * r - dy * dy)
            d.line(
                (x - dx, y + dy, x + dx, y + dy),
                fill=mix((255, 255, 220), (255, 238, 122), (dy + r) / (2 * r)),
            )
    _clouds(d, s, rng, mix(middle, high if s.overcast else low, 0.48), mix(low, WHITE, 0.35))


def _clouds(d: ImageDraw.ImageDraw, s: Scene, rng: Random, shade: RGB, edge: RGB) -> None:
    w, h = s.width, s.height
    # Wisps of dust and high cloud, with a sunlit lower edge.
    for _ in range(max(3, w * (14 if s.overcast else 5) // h)):
        a, b = rng.randrange(w), rng.randint(h // 9, h // 2)
        u = rng.randint(1, max(1, h // 40))
        for _ in range(rng.randint(2, 5)):
            n = u * rng.randint(3, 9)
            if not s.paper:
                d.line((a - n, b, a + n, b), fill=shade, width=u)
            a += rng.randint(-4 * u, 4 * u)
            b += u
        d.line((a - 6 * u, b, a + 9 * u, b), fill=INK if s.paper else edge)


def _mesa(
    d: ImageDraw.ImageDraw,
    s: Scene,
    rng: Random,
    x: int,
    y: int,
    *,
    r: int,
    height: int,
    light: RGB,
    dark: RGB,
) -> None:
    """Vertical sandstone ribs, eroded shelves and talus along the foot."""
    u = max(1, min(height // 20, s.width // 54))
    rim = WHITE if s.paper else mix(light, (255, 207, 109), 0.48)
    for i in range(height):
        flare = round(max(0, i - height * 0.67) * min(1, s.width / s.height))
        span = r + i * u // height + flare + (i // (5 * u)) * u // 3
        if i % (2 * u) == 0:
            left, right = rng.randrange(u), rng.randrange(u)
        a = x - span - left
        b = x + span + right
        level = (i // u) % 9
        band = 0.22 if level in (2, 6, 7) else 0
        lit = WHITE if s.paper else mix(light, dark, band)
        shadow = dark if s.paper else mix(dark, light, 0.12 if level in (0, 4) else 0)
        d.line((a, y + i, b, y + i), fill=shadow)
        split = x + r // 7 + i // (5 * u) * u // 3 - flare
        if x > s.width * 0.6:
            b, a = a, b
            split = 2 * x - split
        d.line((split, y + i, b, y + i), fill=(lit if i else rim) if not s.paper or i else INK)
        d.point((b, y + i), fill=INK if s.paper else rim)
    for _ in range(max(2, r // u * 2)):
        dx = rng.randint(-r, r)
        y0 = y + rng.randrange(max(1, height // 4))
        length = rng.randint(1, max(1, height * 2 // 3))
        tint = (
            rim
            if (dx > 0) == (x < s.width * 0.6)
            else (WHITE if s.paper else mix(light, dark, 0.45))
        )
        d.polygon([(x + dx - u, y0), (x + dx, y0 - u), (x + dx, y0 + length)], fill=tint)


def _river(s: Scene, y: int) -> tuple[int, int]:
    t = (y - s.height * 0.64) / (0.36 * s.height)
    x = s.width * (0.54 + (0.07 + 0.12 * t) * math.sin(8 * t - 0.4))
    half = s.width * (0.014 + 0.20 * t**1.5)
    return round(x - half), round(x + half)


def _canyon(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    light = _tone(s, (238, 93, 40), (248, 78, 45), (78, 69, 142), WHITE)
    dark = _tone(s, (120, 40, 65), (92, 24, 77), (28, 24, 73))
    near = _tone(s, (62, 28, 54), (42, 15, 48), (10, 10, 39))
    far = _tone(s, (215, 134, 116), (187, 69, 106), (81, 50, 122), WHITE)
    sand = _tone(s, (255, 164, 80), (255, 113, 61), (104, 72, 151), WHITE)
    d.rectangle((0, h // 2, w, h), fill=far)
    for x in range(0, w, max(6, h // 5)):
        peak = rng.randint(h * 37 // 100, h * 46 // 100)
        r = rng.randint(max(1, h // 40), max(2, h // 10))
        d.polygon(
            [
                (x - r * 2, h // 2),
                (x - r, peak + h // 22),
                (x - r, peak),
                (x + r, peak),
                (x + r, peak + h // 20),
                (x + r * 2, h // 2),
            ],
            fill=far,
            outline=INK if s.paper else None,
        )
    d.rectangle((0, h * 57 // 100, w, h), fill=sand)
    for _ in range(w // 3):
        a, b = rng.randrange(w), rng.randint(h * 57 // 100, h)
        d.line((a, b, a + rng.randrange(max(1, w // 12)), b), fill=rng.choice((light, dark, far)))
    # The two mittens flank the opening to the valley.
    for x0, top, base, r0 in (
        (0.38, 0.37, 0.61, 0.031),
        (0.74, 0.42, 0.64, 0.05),
        (0.26, 0.25, 0.66, 0.015),
        (0.17, 0.20, 0.68, 0.055),
        (0.88, 0.23, 0.71, 0.056),
        (0.79, 0.32, 0.7, 0.012),
        (0.01, 0.33, 0.80, 0.08),
        (0.99, 0.38, 0.87, 0.075),
    ):
        _mesa(
            d,
            s,
            rng,
            round(w * x0),
            round(h * top),
            r=max(1, round(w * r0)),
            height=round(h * (base - top)),
            light=light,
            dark=dark,
        )
    water = _tone(s, (18, 157, 175), (65, 82, 156), (28, 58, 128), WHITE)
    foam = _tone(s, (149, 255, 238), (255, 187, 146), (108, 193, 238))
    for y in range(math.ceil(h * 0.64), h):
        a, b = _river(s, y)
        margin = max(1, (y - h // 2) // 9)
        d.line((a - 2 * margin, y, b + 2 * margin, y), fill=dark)
        d.line((a - margin, y, b + margin, y), fill=foam)
        d.line(
            (a, y, b, y), fill=WHITE if s.paper else mix(foam, water, (y - h * 0.64) / (0.36 * h))
        )
        x = rng.randint(a, b)
        d.line((x, y, min(b, x + (b - a) // 6), y), fill=water)
    # A cactus and its smaller neighbour on the near rim.
    d.polygon([(0, h * 3 // 4), (w // 5, h * 4 // 5), (w * 2 // 5, h), (0, h)], fill=near)
    for _ in range(w // 8):
        x = rng.randrange(max(1, w * 2 // 5))
        y = h * 3 // 4 + x * h // (4 * w) + max(0, x - w // 5) * h // w
        d.line((x, y, x + max(1, h // 48), y + rng.randint(1, max(2, h // 14))), fill=near)
        if not s.paper:
            d.line((x, y + h // 16, x + max(1, h // 33), y + h // 16), fill=dark)
    for x0, y0, scale in ((0.1, 0.83, 1), (0.22, 0.89, 0.55)):
        u = max(1, round(min(w / 40, h / 22) * scale))
        x, y = round(w * x0), round(h * y0)
        d.line((x, y, x, y - 6 * u), fill=near, width=u)
        for side in (-1, 1):
            a, b = x + side * 2 * u, y - (3 if side < 0 else 2) * u
            d.line((x, b, a, b, a, b - 2 * u), fill=near, width=u)


def _balloons(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    for i, (pos, alt, size) in enumerate(
        ((0.76, 0.19, 0.051), (0.32, 0.28, 0.041), (0.46, 0.15, 0.09))
    ):
        r = max(2, round(min(h, w) * size))
        x = (round(pos * w) + tick * max(1, r // 4) // (7 - i) + r) % (w + 2 * r) - r
        y = round(h * alt + r * 0.28 * math.sin((tick % 256) * math.tau / 256 + i * 3))
        trim = _tone(s, (56, 21, 58), (59, 20, 74), (23, 14, 45))
        cloth = ((10, 176, 192), (255, 138, 32), (240, 37, 70))[i]
        glow = WHITE if s.paper else (255, 229, 102)
        for dy in range(-r, r + r // 2 + 1):
            dx = math.isqrt(r * r - dy * dy) if dy < 0 else r - round(0.36 * dy**2 / r)
            d.line((x - dx, y + dy, x + dx, y + dy), fill=trim)
            if dx > 1:
                d.line((x - dx + 1, y + dy, x + dx - 1, y + dy), fill=WHITE if s.paper else cloth)
                d.line((x - dx // 3, y + dy, x + dx // 3, y + dy), fill=INK if s.paper else glow)
                if r > 6 and not s.paper:
                    d.line(
                        (x - dx + 1, y + dy, x - dx * 2 // 3, y + dy), fill=mix(cloth, trim, 0.38)
                    )
                    d.point((x + dx - 1, y + dy), fill=glow)
        a = y + r + r // 2
        for side in (-1, 1):
            d.line((x + side * r // 4, a, x + side * r // 6, y + 2 * r), fill=trim)
        d.rectangle((x - r // 5, y + 2 * r, x + r // 5, y + 2 * r + r // 4), fill=trim)
        if tick % 49 < 11:
            d.point((x, a), fill=glow)


def _ridge(s: Scene, x: int) -> int:
    return round(s.height * (0.754 + 0.044 * math.cos(8 * x / s.width - 0.3)))


def _palm(d: ImageDraw.ImageDraw, x: int, y: int, size: int, lean: int, *, color: RGB) -> None:
    u = max(1, size // 15)
    a, b = x + lean, y - size
    d.line((x, y, x + lean // 4, y - size // 2, a, b), fill=color, width=u)
    for side in (-1, 1):
        for rise, reach, fall in (
            (0.44, 0.35, -0.23),
            (0.31, 0.63, 0.06),
            (0.11, 0.49, 0.35),
            (-0.09, 0.24, 0.45),
        ):
            px, py = a, b
            for j in range(1, 11):
                t = j / 10
                nx = a + round(side * reach * size * t)
                ny = b + round(size * (fall * t * t - 2 * rise * t * (1 - t)))
                d.line((px, py, nx, ny), fill=color, width=max(1, u // 2))
                if j < 9:
                    d.line(
                        (nx, ny, nx - side * u, ny + round(size * (10 - j) / 60)),
                        fill=color,
                        width=max(1, u // 2),
                    )
                px, py = nx, ny


def _dunes(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    crest = _tone(s, (255, 228, 122), (255, 178, 84), (172, 159, 229), WHITE)
    sand = _tone(s, (253, 167, 48), (245, 96, 51), (86, 94, 177), WHITE)
    lee = _tone(s, (206, 76, 31), (154, 37, 73), (54, 39, 115))
    dark = _tone(s, (121, 37, 35), (75, 17, 64), (25, 22, 74))
    near = _tone(s, (64, 22, 38), (38, 12, 46), (10, 9, 39))
    # Overlapping crescent ridges. The steep slip face curves away from each crest.
    for layer in range(2 if s.paper else 4):
        period = max(12, min(w, h * 2) * (0.31 + layer * 0.192))
        amp = h * (0.038 + layer * 0.022)
        for x in range(w):
            t = (x / period + (0.42, 0.1, 0.35, 0.82)[layer]) % 1
            level = h * (0.456 + layer * 0.052)
            rise = (1 - math.cos(t * math.tau)) / 2
            y = round(level + amp * rise)
            line = INK if s.paper else crest
            lit = WHITE if s.paper else mix(crest, sand, 0.38 + 0.18 * layer)
            shade = INK if s.paper else mix(sand, lee, 0.18 + 0.27 * layer)
            d.line((x, y, x, h), fill=lit)
            if t < 0.63 and (not s.paper or layer == 0):
                end = round(y + amp * 3.6 * t**0.56 * (1 - t / 0.63))
                d.line((x, y, x, end), fill=shade)
                if not s.paper:
                    d.line((x, end, x, end + round(amp * 0.26 * (1 - t / 0.63))), fill=crest)
            d.point((x, y), fill=line)
    for x in range(w):
        y = _ridge(s, x)
        depth = round(h * (0.065 + 0.048 * math.sin(7 * x / w + 1)))
        d.line((x, y, x, h), fill=dark)
        if not s.paper:
            for n in range(3):
                ripple = y + round(h * (0.19 + n * 0.035 + 0.029 * math.cos(x / w * 13 - n * 0.44)))
                d.line((x, ripple, x, ripple + max(0, h // 130)), fill=mix(dark, lee, 0.22))
        d.line((x, y, x, y + depth), fill=lee)
        d.line((x, y, x, y + depth // 4), fill=WHITE if s.paper else sand)
        d.point((x, y), fill=crest)
    for _ in range(w // 2):
        x = rng.randrange(w)
        y = _ridge(s, x) + rng.randint(1, max(1, h // 8))
        d.line((x, y, x + rng.randrange(max(1, h // 28)), y), fill=lee if s.paper else dark)
    for x0, size, lean in ((0.86, 0.35, -0.06), (0.9, 0.25, 0.09)):
        _palm(
            d,
            round(x0 * w),
            round(0.87 * h),
            round(min(h, 1.3 * w) * size),
            round(min(h, w) * lean),
            color=near,
        )
    d.polygon([(w * 0.66, h), (w * 0.84, h * 0.85), (w, h * 0.8), (w, h)], fill=near)


def _caravan(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    u = max(0.54, min(h / 87, w / 86))
    gap = round(u * 23)
    count = max(2, round(w / (gap * 1.65)))
    span = max(w + round(17 * u), (count + 1) * gap)
    for i in range(count):
        x = (
            round(0.59 * w) - i * gap + tick * max(1, round(u)) // 5 + round(10 * u)
        ) % span - round(10 * u)
        _camel(d, s, x, u, (tick + i * 5) % 24 * math.tau / 24, rider=i % 3 == 0)


def _camel(d: ImageDraw.ImageDraw, s: Scene, x: int, u: float, gait: float, *, rider: bool) -> None:
    ink = _tone(s, (62, 16, 33), (39, 11, 48), (10, 9, 38))
    cloth = _tone(s, (8, 114, 132), (59, 48, 124), (186, 67, 125), WHITE)
    y = _ridge(s, x)
    bob = round(0.5 * u * math.sin(gait * 2))

    def pt(a: float, b: float) -> tuple[int, int]:
        return x + round(a * u), y - round(b * u) + bob

    for a in (-4, 4):
        for side in (-1, 1):
            step = math.sin(gait + 0.15 * a) * side
            foot = x + round(u * (a + step * 2 + side))
            d.line(
                [pt(a, 7), pt(a + step, 3), (foot, _ridge(s, foot))],
                fill=ink,
                width=max(1, round(u)),
            )
    d.polygon(
        [
            pt(a, b)
            for a, b in (
                (-6, 8),
                (-4, 10),
                (-2, 10),
                (0, 13),
                (2, 13),
                (4, 9),
                (6, 9),
                (7, 14),
                (9, 14),
                (11, 13),
                (11, 12),
                (9, 12),
                (8, 7),
                (5, 6),
                (3, 5),
                (-3, 5),
                (-5, 7),
                (-7, 4),
            )
        ],
        fill=ink,
    )
    d.line([pt(-2, 9), pt(3, 9)], fill=cloth, width=max(1, round(2 * u)))
    if rider:
        d.line([pt(1, 11), pt(0, 16)], fill=ink, width=max(1, round(2 * u)))
        d.line([pt(0, 15), pt(5, 11), pt(8, 13)], fill=ink)
        d.line([pt(-1, 17), pt(1, 17)], fill=ink, width=max(1, round(2 * u)))
        d.line(
            [pt(0, 16), pt(-3, 15), pt(-6, 15 + math.sin(gait))],
            fill=cloth,
            width=max(1, round(u)),
        )


def backdrop(s: Scene) -> Image.Image:
    image = Image.new("RGB", (s.width, s.height))
    d = ImageDraw.Draw(image)
    rng = Random(s.seed)
    _sky(d, s, rng)
    if s.district == "canyon":
        _canyon(d, s, rng)
    else:
        _dunes(d, s, rng)
    return image


def motion(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    if s.district == "canyon":
        _balloons(d, s, tick)
        for y in range(math.ceil(s.height * 0.66), s.height, max(2, s.height // 40)):
            a, b = _river(s, y)
            x = a + (y * 31 + tick // 2) % (b - a + 1)
            d.line((x, y, min(b, x + (b - a) // 8), y), fill=INK if s.paper else WHITE)
    else:
        _caravan(d, s, tick)
