"""Three alpine valleys, drawn across the full width of a panorama."""

# ruff: noqa: PLR2004, S311  # Pixel geometry and deterministic decorative noise.
from __future__ import annotations

import math
from random import Random

from PIL import Image, ImageChops, ImageDraw

from pixelhub.apps.living_city.art import INK, WHITE, Scene, mix, ridge_face
from pixelhub.sdk import RGB


def _colours(s: Scene, day: str, twilight: str, night: str, ink: str) -> list[RGB]:
    if s.paper:
        return [INK if c == "#" else WHITE for c in ink]
    row = {"day": day, "twilight": twilight, "night": night}[s.phase]
    return [(int(c[:2], 16), int(c[2:4], 16), int(c[4:], 16)) for c in row.split()]


def _sky(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    top, mid, base, sun = _colours(
        s,
        "2064b0 74c8ed fff1bc fffde2",
        "452d89 ef6c88 ffbe70 fff9ae",
        "06092b 353481 dc6cb0 e0faff",
        "...#",
    )
    if s.overcast:
        top, mid = mix(top, mid, 0.27), mix(mid, base, 0.4)
    for y in range(h):
        t = min(1, y // max(1, h // 50) * max(1, h // 50) / (h * 0.54))
        d.line((0, y, w, y), fill=mix(top, mid, t * 2) if t < 0.5 else mix(mid, base, t * 2 - 1))

    night = s.phase == "night"
    if night and not s.paper:
        for _ in range(w * h // 240):
            d.point((rng.randrange(w), rng.randrange(h // 2)), fill=rng.choice((sun, mid, base)))
    if not s.storm:
        x, y = w * 30 // 100, h * 27 // 100
        r = max(1, min(w // 9, h // 9))
        if not s.paper:
            for i in range(5, 0, -1):
                radius = r + i * max(1, r // 6)
                for dy in range(-radius, radius + 1):
                    dx = math.isqrt(radius**2 - dy**2)
                    tint = (
                        mix(mid, base, max(0, dy / (h * 0.27)))
                        if dy > 0
                        else mix(mid, top, -dy / (h * 0.27))
                    )
                    d.line((x - dx, y + dy, x + dx, y + dy), fill=mix(tint, sun, (6 - i) * 0.065))
        for v in range(-r, r + 1):
            a = math.isqrt(r * r - v * v)
            b = round(a * math.cos(math.radians(s.moon)))
            left, right = ((b, a) if s.moon < 180 else (-a, -b)) if night else (-a, a)
            if left < right or not night:
                d.line((x + left, y + v, x + right, y + v), fill=sun)
    # Long, wind-sheared clouds.
    for _ in range(max(3, w // (5 if s.overcast else 14))):
        x, y = rng.randrange(w), rng.randint(h // 9, h * 2 // 5)
        n = rng.randint(1, max(2, h // 8))
        shade = INK if s.paper else mix(mid, base, rng.uniform(0.15, 0.8))
        d.line((x - n, y, x + n, y), fill=shade, width=max(1, n // 7))
        d.line((x, y + max(1, n // 9), x + n * 2, y + max(1, n // 9)), fill=shade)


def _fir(d: ImageDraw.ImageDraw, x: int, y: int, n: int, col: RGB, *, tip: RGB) -> None:
    """Tapered trunk with an uneven skirt of layered boughs."""
    d.line((x, y - n, x, y), fill=col, width=max(1, n // 28))
    for i in range(1, 7):
        b = y - n + n * i // 8
        a = b - max(1, n // 4)
        r = (n * (i + 1) + 12) // 38
        for side in (-1, 1):
            u = x + side * (r + ((x + i * side) % 3) * n // 65)
            d.polygon([(x, a), (u, b), (x, b - n // 24)], fill=col)
            if n > 10 and side == 1:
                d.line((x + n // 32, a + n // 12, u, b), fill=tip)


def _peak(d: ImageDraw.ImageDraw, s: Scene, x: int, y: int, n: int, *, colours: list[RGB]) -> None:
    """Trace the sunlit arête and the broken ice on its shadow side."""
    snow, gold, ice, rock, deep = colours
    span = min(n, round(s.width * 0.65))

    def facet(col: RGB, *path: tuple[int, int]) -> None:
        points = [(x + round(u * span / 100), y + round(v * n / 100)) for u, v in path]
        if s.district == "railway":
            ridge_face(d, points, col)
        else:
            d.polygon(points, fill=col)

    left = (
        (-125, 88),
        (-74, 53),
        (-62, 49),
        (-39, 26),
        (-34, 29),
        (-18, 18),
        (-14, 11),
        (-8, 10),
        (0, 0),
    )
    right = ((8, 6), (17, 23), (24, 20), (41, 42), (48, 44), (66, 62), (75, 63), (120, 90))
    spine = ((5, 25), (-4, 37), (3, 44), (-12, 69), (-6, 94))
    facet(rock, *left, *right, (120, 160), (-125, 160))
    facet(gold, *left, *spine, (-63, 91), (-47, 71), (-92, 86))
    facet(
        snow,
        *left,
        (3, 16),
        (-4, 12),
        (-18, 35),
        (-14, 22),
        (-39, 53),
        (-30, 36),
        (-53, 51),
        (-39, 31),
        (-70, 69),
        (-61, 54),
    )
    facet(ice, (0, 0), *right, (68, 75), (35, 51), (26, 32), (30, 49), (11, 21), (14, 37))
    facet(deep, (0, 0), (9, 21), (10, 35), (28, 62), (14, 53), (31, 91), (-6, 94), *reversed(spine))
    facet(deep, (24, 20), (34, 48), (51, 64), (40, 59), (64, 92), (19, 63), (42, 78), (23, 46))
    facet(ice, (5, 25), (-4, 37), (3, 44), (-12, 69), (9, 44), (3, 37))
    facet(rock, (-4, 29), (-18, 47), (-11, 43), (-38, 79), (-22, 70), (-12, 50))
    facet(rock, (-32, 43), (-57, 65), (-49, 61), (-82, 87), (-43, 69), (-26, 54), (-46, 66))
    facet(ice, (-39, 26), (-34, 29), (-36, 39), (-29, 32), (-40, 48))
    if n >= 42:
        facet(rock, (-8, 53), (-25, 79), (-18, 73), (-27, 88), (-15, 76))
        facet(deep, (-14, 69), (-32, 89), (-20, 81))
        facet(ice, (1, 54), (12, 39), (8, 53), (4, 56), (8, 49))
        facet(ice, (3, 64), (12, 61), (22, 73), (12, 66), (11, 72))
        facet(ice, (25, 29), (28, 46), (17, 36), (25, 40))
        facet(gold, (-44, 58), (-70, 82), (-61, 68))
        facet(snow, (-16, 31), (-30, 50), (-24, 45))
    if s.paper:
        d.line(
            [(x + round(u * span / 100), y + round(v * n / 100)) for u, v in left + right], fill=INK
        )


def _alpenglow(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    peaks = _colours(
        s,
        "fff9da ffb878 b4ceed 7462a5 37447a",
        "fff6bd ff9251 d09cd2 994777 503879",
        "ebfaff 8bccff 657ac7 393779 191950",
        "...##",
    )
    mist, far, pine, shade, light, water = _colours(
        s,
        "b5a8c6 557492 1d5264 0f253e 6eac92 fff4ba",
        "ed8894 a54e73 592f61 211839 c35369 ffdd7e",
        "835697 48417c 1f2053 080d2b 4b5997 96ceff",
        ".###..",
    )
    # Behind the principal horns a serrated ridge continues into the distance.
    for i in range(0, w + h, h // 5):
        _peak(
            d,
            s,
            i,
            rng.randint(h * 35 // 100, h // 2),
            h // 3,
            colours=[mix(c, mist, 0.55) if not s.paper else c for c in peaks],
        )
    for pos, elev, size in ((0.12, 0.32, 0.42), (0.86, 0.28, 0.45), (0.63, 0.12, 0.60)):
        _peak(d, s, round(pos * w), round(elev * h), round(size * h), colours=peaks)
    for i, col in enumerate((mist, far, pine)):
        for x in range(w):
            v = x / w
            slope = abs(v - (0.41 + 0.12 * (i % 2))) * 0.51
            y = round(
                h
                * (
                    0.73
                    + i * 0.061
                    - slope
                    + 0.027 * math.sin(13 * v + i * 3)
                    + 0.014 * math.sin(x * 39 / h)
                )
            )
            y += rng.randint(0, h // 62)
            d.line((x, y, x, h), fill=col)
            if i and x % max(2, h // 70) == 0:
                _fir(d, x, y + 1, rng.randint(1, max(2, h * i // 22)), col, tip=col)
            if s.paper and i:
                d.line((x, y + 1, x, y + max(2, h // 48)), fill=WHITE)
    for y in range(h * 79 // 100, h):
        f = (y - h * 0.79) / (h * 0.21)
        x = round(w * 0.43 + min(w, h) * f * 0.18 * math.sin(f * 9))
        r = max(1, round(f * h * 0.09))
        d.line((x - r, y, x + r, y), fill=water)
        if y % 3 == 0:
            d.line((x, y, x + r // 2, y), fill=light)
    _frame(d, s, rng, shade, light)


def _frame(d: ImageDraw.ImageDraw, s: Scene, rng: Random, shade: RGB, tip: RGB) -> None:
    w, h = s.width, s.height
    for edge, side in ((0, 1), (w - 1, -1)):
        extent = min(w // 3, h // 2)
        for u in range(extent):
            x = edge + side * u
            y = h - round(0.16 * h * (1 - u / extent)) + rng.randint(0, h // 40)
            d.line((x, y, x, h), fill=shade)
            if u % max(2, extent // 7) == 0:
                n = round(h * (1 - u / extent) * rng.uniform(0.12, 0.38))
                _fir(d, x, y + 1, n, shade, tip=tip)


def _eagles(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    for i in range(2):
        span = max(2, min(s.width // 15, s.height // (10 + 6 * i)))
        x = (tick * (1 + i) * max(1, s.height // 100) + s.width * (54 - 25 * i) // 100) % (
            s.width + 4 * span
        ) - 2 * span
        y = round(s.height * (0.17 + 0.075 * i + 0.05 * math.sin(tick * 0.07 + i)))
        wing = round(span * (0.35 * math.sin(tick * 0.5 + i) if tick % 40 < 12 else -0.25))
        colour = INK if s.paper else (4, 4, 22)
        for side in (-1, 1):
            d.line(
                (x, y, x + side * span // 2, y - max(1, span // 5), x + side * span, y + wing),
                fill=colour,
                width=max(1, span // 7),
            )
        d.line((x, y, x, y + max(1, span // 6)), fill=colour, width=max(1, span // 6))


def _boreal(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    sky, glow, far, near, shore = _colours(
        s,
        "102768 56bcdc 305499 172e69 081632",
        "1a124b e469a4 723779 3e245f 110d2c",
        "030620 214b95 1c2470 101546 030919",
        "##.##",
    )
    for y in range(h):
        d.line((0, y, w, y), fill=mix(sky, glow, min(1, (y / (0.59 * h)) ** 2)))
    for _ in range(w * h // 132):
        x, y = rng.randrange(w), rng.randrange(h // 2)
        if rng.randrange(18) == 0:
            d.line((x - 1, y, x + 1, y), fill=WHITE)
            d.line((x, y - 1, x, y + 1), fill=WHITE)
        elif not s.paper or rng.randrange(3) == 0:
            d.point((x, y), fill=WHITE if s.paper else rng.choice((WHITE, glow, (155, 164, 255))))
    for i, col in enumerate((far, near, shore)):
        for x in range(w):
            slope = abs(x / w - 0.52) * 0.085
            y = round(
                h
                * (
                    0.51
                    + 0.041 * i
                    - slope
                    + 0.017 * math.sin(19 * x / h + i)
                    + 0.013 * math.sin(43 * x / h)
                )
            )
            y += rng.randrange(max(1, h // 64))
            d.line((x, y, x, h), fill=col)
            if i == 2 and x % max(2, h // 58) == 0:
                n = rng.randint(1, max(2, h // 12))
                _fir(d, x, y + 1, n, col, tip=col)
                if s.paper:
                    d.line((x, y - n, x, y), fill=WHITE)
    if s.paper:
        d.line((0, h * 3 // 5 - 1, w, h * 3 // 5 - 1), fill=WHITE)


def _ribbons(im: Image.Image, s: Scene, tick: int) -> None:
    # Compose luminous curtains additively. Each ray tapers to violet at the top.
    w, h = s.width, s.height
    glow = Image.new("RGB", (w, max(1, h * 43 // 100)))
    d = ImageDraw.Draw(glow)
    for i, (base, edge) in enumerate(
        (((89, 15, 218), (255, 62, 174)), ((0, 74, 139), (6, 255, 124)))
    ):
        step = max(1, h // 160)
        bands = min(20, max(6, h // 6))
        ramps = []
        for k in range(8):
            row = []
            for j in range(bands):
                v = j / (bands - 1)
                colour = mix(base, edge, v * v)
                row.append(mix(INK, colour, (k + 3) * 0.1 * v))
            ramps.append(row)
        for x in range(0, w, step):
            u = x / max(h, w * 0.35)
            t = tick * 0.035 + i * 3
            fold = math.sin(3.8 * u + t * 0.5 + 1.36 * math.sin(4 * u - t * 0.24))
            height = 0.21 + i * 0.09 + 0.104 * fold + 0.014 * math.sin(10 * u - t)
            foot = round(h * height)
            strength = round(
                3.4
                + 2.4 * math.sin(9 * u + t)
                + 0.7 * math.sin(54 * u - t)
                + 0.4 * math.sin(142 * u + t)
            )
            length = h * (0.14 + 0.018 * strength + 0.042 * math.sin(6 * u - t))
            if s.paper:
                rise = round(length * (0.12 if x % (step * 3) else 1))
                d.line((x, foot - rise, x, foot), fill=WHITE)
                continue
            for j, colour in enumerate(ramps[strength]):
                y = foot - round(length * (1 - j / bands))
                end = foot - round(length * (1 - (j + 1) / bands))
                if end > y:
                    d.line((x, y, x, end - 1), fill=colour, width=step)
            d.line((x, foot, x, foot + step), fill=ramps[strength][bands // 2], width=step)
    im.paste(ImageChops.add(im.crop((0, 0, w, glow.height)), glow))


def _lake(im: Image.Image, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    shore = h * 3 // 5
    _ribbons(im, s, tick)
    mirror = im.crop((0, 0, w, shore)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    mirror = mirror.resize((w, h - shore), Image.Resampling.NEAREST)
    if not s.paper:
        mirror = Image.blend(mirror, Image.new("RGB", mirror.size, (1, 9, 40)), 0.33)
    rng = Random(s.seed)
    for y in range(h - shore):
        scale = y / (h - shore)
        dx = round((1 + scale * h * 0.057) * math.sin(0.25 * tick + rng.random() * math.tau))
        row = mirror.crop((0, y, w, y + 1))
        if s.paper and y % 3:
            row = Image.new("RGB", row.size, WHITE)
        elif not s.paper and y % 3 == 1:
            row = Image.blend(row, Image.new("RGB", row.size, (1, 8, 32)), 0.32)
        im.paste(row, (dx, shore + y))
    d = ImageDraw.Draw(im)
    for _ in range(w // 4):
        x = (rng.randrange(w) + tick // 4) % w
        y = rng.randrange(shore, h)
        d.line(
            (x, y, x + rng.randint(1, max(2, h // 18)), y), fill=INK if s.paper else (67, 180, 203)
        )
    _frame(d, s, rng, INK if s.paper else (3, 5, 24), WHITE if s.paper else (25, 87, 108))


def _gorge(s: Scene) -> list[RGB]:
    return _colours(
        s,
        "788bbc 474e82 213058 112137 127378 85d85d 097694 41d5d8 b1ffed fffff4",
        "bc6b97 753a69 492754 1b1339 823f60 ffab45 365288 33bccd f0c4ee fff7ce",
        "394383 1b2057 12143a 060c20 103360 377fa2 143f79 118dc8 57eef7 ceffff",
        ".###.#.#..",
    )


def _cliffs(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    rim, rock, shade, dark, fir, moss, pool, flow, foam, _ = _gorge(s)
    _peak(
        d,
        s,
        round(0.49 * w),
        h // 10,
        h // 3,
        colours=[WHITE if s.paper else foam, rim, rim, rock, shade],
    )
    unit = max(1, h // 36)
    for layer in range(2):
        x = -unit
        while x < w:
            width = rng.randint(2, 6) * unit
            edge = abs((x + width / 2) / w - 0.59)
            y = round(h * (0.29 + 0.30 * layer - 0.16 * edge + rng.uniform(-0.04, 0.03)))
            colour = rock if layer == 0 else shade
            d.rectangle((x, y, x + width, h), fill=colour)
            d.rectangle((x, y, x + width // 3, h), fill=shade if not layer else dark)
            for _ in range(7):
                u = rng.randrange(x, x + width)
                b = y + rng.randrange(h // 5)
                d.line(
                    (u, b, u, b + rng.randrange(h // 5)),
                    fill=rng.choice((rim, dark, rock)),
                    width=unit,
                )
            d.line((x, y, x + width, y), fill=fir, width=unit * 2)
            d.line((x, y - unit, x + width, y - unit), fill=moss, width=unit)
            if edge > 0.13:
                for u in range(x, x + width, 2 * unit):
                    _fir(d, u, y, rng.randint(unit * 2, unit * 7), fir, tip=moss)
            x += width
    # The last slab of ice meets the lip of the falls.
    d.rectangle((w * 48 // 100, h * 24 // 100, w * 69 // 100, h * 31 // 100), fill=rock)
    d.line((w * 48 // 100, h * 24 // 100, w * 69 // 100, h * 24 // 100), fill=fir, width=unit)
    for start, end, level in ((0.32, 0.76, 0.54), (0.0, 1.0, 0.84)):
        x1, x2 = round(start * w), round(end * w)
        surface = round(level * h)
        depth = h - surface if not start else max(1, h // 17)
        for dy in range(depth):
            col = WHITE if s.paper else mix(flow, pool, dy / depth)
            d.line((x1, surface + dy, x2, surface + dy), fill=col)
        for _ in range((x2 - x1) // 3):
            x = rng.randrange(x1, x2)
            b = surface + rng.randrange(depth)
            d.line((x, b, x + rng.randint(1, unit * 3), b), fill=rng.choice((flow, pool, foam)))
    _terraces(d, s, rng)


def _terraces(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    """Pine terraces cling to the near rock pinnacles."""
    w, h = s.width, s.height
    unit = max(1, h // 36)
    _, _, shade, dark, fir, moss, pool, *_ = _gorge(s)

    for side in (-1, 1):
        for j in range(7, 0, -1):
            pos = j * 0.046 if side < 0 else 1 - j * 0.037
            x = round(w * pos)
            base = round(h * (0.94 - j * 0.013 + rng.uniform(-0.012, 0.012)))
            y = round(h * (0.28 + 0.064 * j + rng.uniform(-0.095, 0.095)))
            r = max(2, w // 23)
            d.polygon(
                [(x - r, base), (x - r, y + unit), (x + r, y), (x + r, base - unit)], fill=dark
            )
            for _ in range(12):
                u = x + rng.randint(-r, r)
                a = y + rng.randrange(max(1, (base - y) // 2))
                b = min(base - unit, a + rng.randint(1, 7) * unit)
                d.line((u, a, u, b), fill=rng.choice((shade, shade, dark)), width=unit)
            for k in range(2 * r):
                u = x + k - r
                a = y + unit - k * unit // (2 * r)
                d.line((u, a, u, a + rng.randint(0, 3 * unit)), fill=fir)
                if rng.randrange(4):
                    d.line((u, a, u, a + rng.randint(0, unit)), fill=moss)
            d.line((x - r, base, x + r, base - unit), fill=pool)

            _fir(d, x, y + unit, rng.randint(3, 8) * unit, dark, tip=fir)
    _frame(d, s, rng, INK if s.paper else mix(dark, INK, 0.58), moss)


def _cascade(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    *_, flow, foam, white = _gorge(s)
    rng = Random(s.seed + 14)
    for mid, start, end, width in (
        (0.59, 0.24, 0.54, 0.074),
        (0.453, 0.59, 0.84, 0.098),
        (0.662, 0.59, 0.84, 0.024),
    ):
        x, y, b = round(mid * w), round(start * h), round(end * h)
        r = max(1, round(min(w, h * 2) * width))
        size = max(1, h // 68)
        d.polygon([(x - r, y), (x + r, y), (x + r + size, b), (x - r - size, b)], fill=foam)
        for u in range(x - r, x + r + 1, size):
            v = rng.randrange(3)
            stripe = rng.choice((foam, white, flow))
            d.line((u, y, u, b), fill=stripe, width=size)
            d.line((u, y, u, y + rng.randrange(max(1, (b - y) // 2))), fill=white, width=size)

            head = (tick * (1 + v) * size + rng.randrange(b - y)) % (b - y)
            tail = min(b, y + head + rng.randrange(1, 6) * size)
            d.line((u, y + head, u, tail), fill=rng.choice((white, flow, foam)), width=size)
        d.line((x - r, y, x + r, y), fill=white, width=size)
        d.ellipse((x - r - 3 * size, b - size, x + r + 3 * size, b + size), fill=white)
        for _ in range(max(2, 2 * r // size)):
            u = x + rng.randint(-r - size, r + size)
            age = (tick + rng.randrange(13)) % 13
            drop = round(math.sin(age * 0.24) * rng.randrange(1, 6) * h / 68)
            d.point((u, b - drop), fill=white)
            d.ellipse(
                (u - 2 * size, b - drop, u + 2 * size, b + size), fill=rng.choice((white, foam))
            )
        for j in range(3):
            u = x + rng.randint(-r, r)
            v = b + size + (j + tick // 3) % (size * 2)
            d.line((u - size, v, u + size, v), fill=flow)


def backdrop(s: Scene) -> Image.Image:
    im = Image.new("RGB", (s.width, s.height))
    d = ImageDraw.Draw(im)
    rng = Random(s.seed)
    if s.district == "aurora":
        _boreal(d, s, rng)
    else:
        _sky(d, s, rng)
        if s.district == "alpenglow":
            _alpenglow(d, s, rng)
        else:
            _cliffs(d, s, rng)
    return im


def motion(image: Image.Image, s: Scene, tick: int) -> None:
    if s.district == "aurora":
        _lake(image, s, tick)
    elif s.district == "alpenglow":
        _eagles(ImageDraw.Draw(image), s, tick)
    else:
        _cascade(ImageDraw.Draw(image), s, tick)
