"""Three views of the same neon metropolis, from street level to the stratosphere."""

# ruff: noqa: PLR2004, S311  # Pixel coordinates and seeded decoration.
from __future__ import annotations

import math
from random import Random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from pixelhub.apps.living_city.art import INK, WHITE, Scene, mix
from pixelhub.sdk import RGB

CYAN = (43, 255, 243)
ROSE = (255, 38, 128)
GOLD = (255, 185, 64)
VOID = (8, 5, 34)
VIOLET = (61, 25, 116)


def _sky(d: ImageDraw.ImageDraw, s: Scene, rng: Random, horizon: int) -> None:
    w, h = s.width, s.height
    zenith, haze = {
        "night": ((8, 4, 44), (252, 34, 160)),
        "day": ((20, 65, 176), (255, 206, 144)),
        "twilight": ((55, 9, 109), (255, 104, 63)),
    }[s.phase]
    if s.district == "skyport":
        zenith, haze = {
            "night": ((11, 7, 55), (35, 218, 214)),
            "day": ((0, 69, 142), (157, 255, 249)),
            "twilight": ((51, 12, 87), (251, 132, 127)),
        }[s.phase]
    if s.district == "alley":
        haze = mix(haze, CYAN, 0.72)
    band = max(1, h // 55)
    if s.paper:
        d.rectangle((0, 0, w, horizon), fill=WHITE)
    else:
        for y in range(0, horizon + 1, band):
            d.rectangle((0, y, w, y + band), fill=mix(zenith, haze, (y / horizon) ** 1.3))
        if s.phase != "day":
            for _ in range(w * horizon // 140):
                x, y = rng.randrange(w), rng.randrange(horizon)
                color = mix(WHITE, zenith, rng.random() * 0.85)
                d.point((x, y), fill=color)
                if rng.randrange(22) == 0:
                    d.line((x - band, y, x + band, y), fill=color)
                    d.line((x, y - band, x, y + band), fill=color)
    if s.district == "alley":
        return
    _planet(d, s, rng, horizon, colors=(zenith, haze))


def _planet(
    d: ImageDraw.ImageDraw, s: Scene, rng: Random, horizon: int, *, colors: tuple[RGB, RGB]
) -> None:
    zenith, haze = colors
    w, h = s.width, s.height
    port = s.district == "skyport"
    cx = w * 31 // 100 if port else w // 2
    r = max(2, min(w // 4, h * (21 if port else 30) // 100))
    cy = h * 30 // 100 if port else horizon - r // 2
    top = (255, 238, 153) if not port else (255, 204, 134)
    end = (255, 27, 112) if not port else (236, 57, 127)
    if s.phase == "day":
        top, end = WHITE, GOLD
    if not s.paper:
        for i in range(8, 0, -1):
            radius = r + round(i * r / 14)
            for j in range(-radius, radius + 1):
                span = math.isqrt(radius * radius - j * j)
                bg = mix(zenith, haze, min(1, max(0, (cy + j) / horizon)) ** 1.3)
                d.line((cx - span, cy + j, cx + span, cy + j), fill=mix(bg, end, (9 - i) * 0.045))
    for j in range(-r, r + 1):
        span = math.isqrt(r * r - j * j)
        if not port and j > -r // 3 and (j % max(2, r // 5)) <= (j + r // 3) // 11:
            continue
        light = INK if s.paper else mix(top, end, (j + r) / (2 * r))
        d.line((cx - span, cy + j, cx + span, cy + j), fill=light)
    if port:
        _rings(d, s, rng, (cx, cy), r)


def _rings(d: ImageDraw.ImageDraw, s: Scene, rng: Random, center: tuple[int, int], r: int) -> None:
    cx, cy = center
    w, h = s.width, s.height
    band = max(1, h // 55)
    # Atmospheric bands pitch up toward the ship's bow.
    for level in (0, 2, 5):
        for offset in range(-2 * r, 2 * r):
            y = cy - offset // 4 + round(level * r / 12)
            d.line(
                (cx + offset, y, cx + offset, y + band - 1),
                fill=WHITE if not s.paper or abs(offset) < r else INK,
            )
    for _ in range(w // 6):
        x = rng.randrange(w)
        y = rng.randint(h // 3, h)
        k = rng.randint(1, max(2, h // 17))
        for j in range(3):
            x += rng.randint(-k, k)
            d.line(
                (x - k * j, y + j * band, x + k * (4 - j), y + j * band),
                fill=INK if s.paper else mix(s.paint.neon, s.paint.haze, rng.random() * 0.55),
                width=band,
            )


def _blocks(
    d: ImageDraw.ImageDraw, s: Scene, rng: Random, base: int, height: int, *, layer: int
) -> None:
    """Interleaved silhouettes, with a notch for the road's vanishing point."""
    w, h = s.width, s.height
    step = max(2, min(h // 55, w // 36))
    x = 0
    while x < w:
        size = rng.randint(max(2, min(w, h) // 27), max(4, min(w, h) // 7))
        rise = rng.randint(height // 5, height)
        if s.district != "skyport":
            rise = round(rise * min(1, 3 * abs(x + size // 2 - w // 2) / min(w, 2 * h) + 0.14))
        y = base - rise
        wall = (mix(s.paint.haze, s.paint.wall, 0.52), s.paint.wall, VOID)[layer]
        trim = mix(wall, s.paint.neon, 0.32)
        if s.paper:
            wall, trim = (INK, WHITE) if layer else (WHITE, INK)
        d.rectangle((x, y, x + size, base), fill=wall, outline=INK if s.paper else None)
        if rng.randrange(2):
            a = x + size // 2
            d.rectangle((a - size // 4, y - size // 3, a + size // 4, y), fill=wall)
            d.line((a, y, a, y - size), fill=INK if s.paper else wall)
            d.point((a, y - size), fill=s.paint.sign)
        if layer:
            d.line((x, y, x, base), fill=trim)
            light = rng.choice((s.paint.lamp, s.paint.neon, s.paint.sign))
            if rng.randrange(3) == 0:
                d.line((x, y, x + size - 1, y), fill=light)
                d.line((x + size - 1, y, x + size - 1, y + rise // 2), fill=light)
            for v in range(y + step, base, step):
                for u in range(x + step, x + size - 1, step):
                    if rng.randrange(4) == 0:
                        d.line(
                            (u, v, u + step // 2 - 1, v),
                            fill=light if rng.randrange(3) == 0 else trim,
                        )
        x += size + 1


def _road(d: ImageDraw.ImageDraw, s: Scene, rng: Random, y: int) -> None:
    w, h = s.width, s.height
    x = w // 2
    _blocks(d, s, rng, y, min(h, w) // 3, layer=0)
    _blocks(d, s, rng, y, min(h, w) // 4, layer=2)
    d.rectangle((0, y, w, h), fill=INK if s.paper else VOID)
    if not s.paper:
        for v in range(y, h):
            d.line((0, v, w, v), fill=mix(VIOLET, VOID, (v - y) / (h - y)))
    for side in (-1, 1):
        for span, color in ((1.35, ROSE), (1.05, VIOLET), (0.90, CYAN), (0.85, VOID), (0.82, ROSE)):
            a = x + round(w * span) * side
            b = x + round(w * (span + 0.04)) * side
            # Integer scanlines keep half-pixel edges identical on ARM and x86.
            for dy in range(h - y):
                left = x + ((a - x) * dy + (h - y) // 2) // (h - y)
                right = x + ((b - x) * dy + (h - y) // 2) // (h - y)
                d.line((left, y + dy, right, y + dy), fill=WHITE if s.paper else color)
        # Cantilevered lamp posts shrink into the distance.
        for span in (0.41, 0.22, 0.12, 0.06):
            a = x + side * round(span * w)
            b = y + round(span * (h - y))
            top = b - round(span * 1.32 * h)
            tip = a - side * round(span * w / 5)
            thick = max(1, round(h * span / 24))
            d.line((a, b, a, top + thick, tip, top), fill=INK if s.paper else VOID, width=thick)
            d.line((tip, top + thick, (tip + a) // 2, top + thick), fill=s.paint.neon, width=thick)


def _drive(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    y = h * 57 // 100
    for i in range(7):
        t = ((tick * 3 + i * 19) % 133 / 133) ** 2
        a = y + round((h - y) * t)
        b = y + round((h - y) * t * 1.24)
        d.line((0, a, w, a), fill=WHITE if s.paper else (94, 26, 121))
        for side in (-1, 1):
            for span in (0.33, 0.65, 1.6):
                x0 = w // 2 + side * round(span * w * t)
                x1 = w // 2 + side * round(span * w * t * 1.24)
                d.line(
                    (x0, a, x1, b),
                    fill=s.paint.neon if span != 0.65 else s.paint.sign,
                    width=max(1, round(t * h / 40)),
                )
    # Low wedge coupe viewed from behind, with a split light bar and spoiler.
    cx = w // 2 + round(min(h, w) * 0.08 * math.sin(math.tau * (tick % 104) / 104))
    scale = max(0.4, min(h / 34, w / 34))
    bottom = h * 9 // 10

    def car(points: list[tuple[int, int]], color: RGB) -> None:
        d.polygon(
            [(cx + round(a * scale), bottom - round(b * scale)) for a, b in points], fill=color
        )

    dark, red, pink, glass = (
        (INK, WHITE, INK, INK) if s.paper else (VOID, ROSE, (158, 16, 96), (34, 36, 112))
    )
    for side in (-1, 1):
        a = side * 7
        if not s.paper:
            car([(a - 3, 2), (a + 3, 2), (a * 2 + 3, -7), (a * 2 - 3, -7)], (95, 18, 103))
            car([(a, 2), (a + 1, 2), (a * 2 + 1, -7)], ROSE)
        car([(a - 2, 0), (a + 2, 0), (a + 2, 4), (a - 2, 4)], dark)
    car([(-10, 2), (-10, 5), (-8, 6), (-5, 10), (5, 10), (8, 6), (10, 5), (10, 2)], red)
    car([(-7, 6), (-5, 9), (5, 9), (7, 6)], glass)
    car([(-4, 9), (0, 9), (-2, 6), (-6, 6)], s.paint.neon)
    car([(-10, 2), (-10, 5), (10, 5), (10, 2)], dark)
    car([(-9, 6), (-9, 6), (9, 6)], pink)
    if scale > 1.5:
        car([(-9, 7), (9, 7), (9, 7)], red)
        car([(-9, 2), (-8, 1), (8, 1), (9, 2)], pink)
        car([(-4, 4), (4, 4), (4, 4)], pink)
    car([(-2, 2), (-2, 3), (2, 3), (2, 2)], s.paint.lamp)
    for side in (-1, 1):
        car([(side * 9, 4), (side * 9, 5), (side * 4, 5), (side * 4, 4)], red)
        for i in (5, 7, 9):
            a = side * i
            car(
                [(a, 4), (a, 5), (a, 5), (a, 4)],
                WHITE if s.paper else (255, 221, 145),
            )
        car([(side * 6, 1), (side * 6, 2), (side * 4, 2), (side * 4, 1)], s.paint.neon)


def _port(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    _blocks(d, s, rng, h, h * 45 // 100, layer=0)
    _blocks(d, s, rng, h, h // 3, layer=1)
    _blocks(d, s, rng, h, h // 5, layer=2)
    # Landing pylons with suspended galleries and horizontal docking arms.
    for side in (-1, 1):
        u = max(1, min(w // 40, h // 23))
        y = h // 4 if side == 1 else h // 2
        x = w - 4 * u if side == 1 else 3 * u
        dark, steel = (INK, WHITE) if s.paper else (VOID, (49, 48, 112))
        d.line((x, y - 4 * u, x, h), fill=dark, width=u)
        for j in range(3):
            a, b = x - (j + 1) * u, y + j * 4 * u
            d.rectangle((a, b, x + (j + 1) * u, h), fill=dark)
            d.line((a, b, a, h), fill=steel, width=u)
            d.line((a, b, x + (j + 1) * u, b), fill=s.paint.sign)
            d.rectangle((x - 3 * u, b + u, x + 3 * u, b + 2 * u), fill=dark)
            d.line((x - 3 * u, b + u, x + 3 * u, b + u), fill=s.paint.neon)
        d.line((x, y + 5 * u, x - side * 7 * u, y + 5 * u, x, y + 8 * u), fill=dark, width=u)
        d.line((x, y + 5 * u, x - side * 7 * u, y + 5 * u), fill=s.paint.lamp)


def _freighter(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    scale = max(0.23, min(w / 78, h / 43))
    x = w // 2 + round(w * 0.13 * math.sin(math.tau * (tick % 260) / 260))
    y = h * 42 // 100 + round(h * 0.042 * math.sin(math.tau * (tick % 72) / 72))

    def hull(points: list[tuple[int, int]], color: RGB) -> None:
        d.polygon([(x + round(a * scale), y + round(b * scale)) for a, b in points], fill=color)

    def plate(a: int, b: int, c: int, e: int, color: RGB) -> None:
        hull([(a, b), (c, b), (c, e), (a, e)], color)

    night, armor, edge, hot, boost = (
        (INK, WHITE, WHITE, WHITE, WHITE)
        if s.paper
        else (VOID, (65, 54, 119), (166, 120, 159), (255, 115, 51), CYAN)
    )
    # Armoured bridge, swept tail fin, belly-mounted cargo and aft turbines.
    hull([(-18, 0), (-24, -10), (-19, -10), (-8, -2)], night)
    hull([(-20, -8), (-18, -8), (-12, -3)], hot)
    plate(-3, -12, -3, -6, night)
    plate(-6, -9, 3, -6, night)
    plate(-5, -8, 2, -8, boost)
    hull([(-10, -3), (-5, -7), (5, -7), (11, -3)], night)
    hull(
        [(-23, -4), (14, -4), (21, -2), (25, 1), (20, 5), (13, 5), (11, 7), (-16, 7), (-22, 3)],
        night,
    )
    hull([(-20, -4), (14, -4), (21, -2), (22, 0), (-11, 0)], armor)
    plate(-14, -4, 14, -4, edge)
    hull([(8, -4), (15, -4), (21, -2), (14, -2), (12, 1), (6, 1)], hot)
    hull([(14, -2), (21, -2), (24, 0), (13, 0)], night)
    plate(15, -1, 21, -1, boost)
    plate(18, 2, 22, 2, hot)
    if scale > 1.4:
        for a in (-11, -9, -7):
            plate(a, -3, a, -1, night)
        plate(-4, -2, 4, -2, edge)
        plate(-4, -1, 1, -1, edge)
        plate(7, 2, 14, 2, hot)
        plate(11, 3, 15, 3, hot)
        plate(-19, 0, -15, 0, hot)
    for i in range(5):
        a = i * 5 - 14
        plate(a, 5, a + 4, 9, night)
        plate(a + 1, 5, a + 4, 8, hot if i % 2 else armor)
        plate(a + 1, 5, a + 4, 5, edge)
        plate(a + 2, 6, a + 2, 8, night)
    for i in range(8):
        plate(i * 3 - 11, 2, i * 3 - 10, 2, boost)
    for j in (-3, 3):
        plate(-24, j - 2, -14, j + 2, night)
        plate(-23, j - 1, -15, j, armor)
        plate(-18, j - 1, -15, j - 1, hot)
        for i in range(3):
            length = 3 + (tick * 7 + i * 3 + j) % 8
            plate(
                -24 - length,
                j + i - 1,
                -24,
                j + i - 1,
                INK if s.paper else boost if i != 1 else WHITE,
            )
        plate(-23, j - 1, -22, j + 1, boost)
    d.point(
        (x - 3 * round(scale), y - round(12 * scale)), fill=WHITE if tick % 10 < 5 else s.paint.sign
    )


# Five-by-five illuminated shop emblems. One bit per tube, top row first.
_SIGNS = (
    (0b10101, 0b01010, 0b00000, 0b11111, 0b01110),
    (0b01110, 0b10001, 0b10101, 0b10001, 0b01110),
    (0b00100, 0b01110, 0b11111, 0b01110, 0b00100),
    (0b10001, 0b01010, 0b00100, 0b00100, 0b00100),
)


def _facade(
    d: ImageDraw.ImageDraw, s: Scene, corner: tuple[int, int], end: int, depth: float, *, sign: RGB
) -> None:
    """Recessed shutters, backlit doors and apartments above the arcade."""
    x, y = corner
    h = round(depth * s.height)
    step = max(1, h // 44)
    shade = INK if s.paper else VOID
    glow = WHITE if s.paper else mix(sign, VOID, 0.58)
    for i in range(1, 8):
        a = x + (end - x) * i // 8
        b = x + (end - x) * (i + 1) // 8
        for row in range(5):
            top = y - round(h * (0.4 + 0.11 * row) * (1 + i / 11))
            if (row * 7 + i * 3) % 5 < 2:
                d.line((a, top, b, top - step), fill=glow, width=step)
                d.line((a, top + 2 * step, b, top + step), fill=glow)
        high = y - round(h * 0.09 * (1 + i / 11))
        if i % 3:
            d.polygon(
                [(a, high), (b, high - step), (b, y + 2 * step), (a, y + 2 * step)], fill=glow
            )
            d.line((a, high, a, y + 2 * step), fill=shade, width=step)
            d.line((a, high + step, b, high), fill=sign)
        else:
            for v in range(high, y + 4 * step, step * 2):
                d.line((a, v, b, v), fill=glow)
    for i in range(4):
        offset = step * (i + 1)
        d.line(
            (x, y - h // 4 + offset, end, y - round(h * 0.42) + offset),
            fill=glow if i == 1 else shade,
            width=step,
        )


def _shops(d: ImageDraw.ImageDraw, s: Scene, side: int, center: int, y: int) -> None:
    w, h = s.width, s.height
    for j, depth in enumerate((0.08, 0.15, 0.26, 0.44, 0.70)):
        x = center + side * round(depth * w / 2)
        base = y + round(depth * h * 0.16)
        top = y - round(depth * h * 2.5)
        end = center + side * round(depth * w * 0.85)
        sign = (CYAN, ROSE, GOLD, ROSE, CYAN, ROSE)[j if side == 1 else (j + 1) % 6]
        if s.paper:
            sign = WHITE
        wall = INK if s.paper else mix((62, 51, 127), VOID, (j + 1) / 6)
        edge = WHITE if s.paper else mix(wall, sign, 0.45)
        d.polygon(
            [(x, top), (end, top - h), (end, base + round(depth * h * 0.1)), (x, base)], fill=wall
        )
        d.line((x, top, x, base), fill=edge)
        # Perspective strips of windows, canopies and lit storefront glass.
        for level in (0.12, 0.3, 0.65, 1.15, 1.55):
            v = y - round(depth * h * level)
            r = y - round(depth * h * level * 1.7)
            # Wide diagonal strokes use floating-point polygon edges in Pillow.
            # Stack single-pixel strokes for reproducible neon strips.
            thick = max(1, round(depth * h / 36))
            for dy in range(-(thick // 2), (thick + 1) // 2):
                d.line((x, v + dy, end, r + dy), fill=edge if level > 0.3 else sign)
        for i in range(1, 6):
            a = x + (end - x) * i // 6
            d.line((a, y - round(depth * h * 0.12 * (1 + i / 9)), a, base), fill=edge)
        if depth * w > 30:
            _facade(d, s, (x, y), end, depth, sign=sign)
        u = max(1, round(min(depth * h / 27, depth * w / 18)))
        a = x - side * 4 * u
        b = y - round(h * min(0.54, depth * 1.17)) + (u if side < 0 else -u)
        if depth * w < 25 or depth * h < 16:
            d.line((x - side, b, x - side, b + round(depth * h * 0.6)), fill=sign)
            continue
        d.rectangle((a - 4 * u, b, a + 4 * u, b + 14 * u), fill=wall, outline=sign, width=u)
        for k in range(2):
            glyph = _SIGNS[(j + k + side) % len(_SIGNS)]
            for row, bits in enumerate(glyph):
                for col in range(5):
                    if bits & (1 << col):
                        left = a + (col - 2) * u - u // 2
                        v = b + (2 + 6 * k + row) * u
                        d.rectangle((left, v, left + u - 1, v + u - 1), fill=sign)


def _alley(img: Image.Image, d: ImageDraw.ImageDraw, s: Scene, rng: Random, y: int) -> None:
    w, h = s.width, s.height
    x = w // 2
    _blocks(d, s, rng, y, h, layer=0)
    _blocks(d, s, rng, y, h * 4 // 5, layer=1)
    d.rectangle((0, y, w, h), fill=WHITE if s.paper else VOID)
    # Broken, elongated reflections in wet pavement below the shop signs.
    for side in (-1, 1):
        _shops(d, s, side, x, y)
    for v in range(y + 1, h):
        row = img.crop((0, max(0, y - 2 * (v - y)), w, max(0, y - 2 * (v - y)) + 1))
        if not s.paper:
            row = Image.blend(Image.new("RGB", row.size, VOID), row, rng.uniform(0.34, 0.77))
        elif v % 3:
            continue
        shift = rng.randint(-max(1, h // 70), max(1, h // 70))
        cut = round((v - y) * w / (h * 0.32))
        img.paste(row.crop((max(0, x - cut), 0, min(w, x + cut), 1)), (max(0, x - cut) + shift, v))
    for side in (-1, 1):
        for span in (0.12, 0.64, 0.72):
            d.line((x, y, x + round(side * span * w), h), fill=INK if s.paper else VIOLET)
    for i in range(3):
        a = rng.randint(-h // 6, h // 12)
        b = rng.randint(-h // 8, h // 9)
        d.line(
            [
                (u, round(a + (b - a) * u / w + 4 * u * (w - u) / w**2 * (0.09 + i * 0.06) * h))
                for u in range(w)
            ],
            fill=INK if s.paper else VOID,
            width=max(1, h // 140),
        )


def _walk(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    u = max(1, round(min(h / 34, w / 24)))
    x = w // 2 + round(min(w, h) * 0.05 * math.sin(math.tau * (tick % 96) / 96))
    y = h * 4 // 5
    dark = INK if s.paper else VOID
    step = round(u * math.sin(math.tau * (tick % 11) / 11))
    for side in (-1, 1):
        d.line((x + side * u, y - 3 * u, x + side * u, y + side * step), fill=dark, width=u)
    d.polygon(
        [(x - u, y - 6 * u), (x + u, y - 6 * u), (x + 2 * u, y - 2 * u), (x - 2 * u, y - 2 * u)],
        fill=dark,
    )
    d.line((x - u, y - 5 * u, x - 2 * u, y - 2 * u), fill=WHITE if s.paper else CYAN, width=u)
    b = y - 6 * u + abs(step) // 2
    d.pieslice(
        (x - 4 * u, b - 3 * u, x + 4 * u, b + 3 * u),
        180,
        360,
        fill=WHITE if s.paper else ROSE,
        outline=dark,
        width=max(1, u // 2),
    )
    d.line((x - u, b - 2 * u, x + u, b - 2 * u), fill=dark if s.paper else GOLD, width=u)
    if u > 1:
        d.line(
            (x, b - 3 * u, x + 2 * u, b - 2 * u, x + 3 * u, b - u),
            fill=dark if s.paper else (169, 13, 96),
            width=max(1, u // 2),
        )
        d.line((x - u, b + u, x + u, b + u), fill=WHITE if s.paper else ROSE, width=max(1, u // 2))
    for i in range(w // 8):
        a = (i * 29 + tick // 3) % w
        v = y + (tick // 2 + i * 7) % (h - y)
        d.line((a, v, a + i % 4, v), fill=INK if s.paper else s.paint.trim)


def backdrop(s: Scene) -> Image.Image:
    img = Image.new("RGB", (s.width, s.height))
    d = ImageDraw.Draw(img)
    rng = Random(s.seed)
    horizon = {"alley": 65, "skyport": 100, "highway": 57}[s.district] * s.height // 100
    _sky(d, s, rng, horizon)
    if s.district == "highway":
        _road(d, s, rng, horizon)
    elif s.district == "skyport":
        _port(d, s, rng)
    else:
        _alley(img, d, s, rng, horizon)
    if s.paper:
        return img
    # Diffuse the brightest pixels into nearby haze in coarse, stepped rings.
    glow = img.point([max(0, value - 114) for value in range(256)] * 3)
    reduced = (max(1, s.width // 2), max(1, s.height // 2))
    glow = glow.resize(reduced, Image.Resampling.BOX).filter(
        ImageFilter.BoxBlur(max(1, s.height // 56))
    )
    return ImageChops.screen(img, glow.resize(img.size, Image.Resampling.NEAREST))


def motion(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    {"alley": _walk, "skyport": _freighter, "highway": _drive}[s.district](d, s, tick)
