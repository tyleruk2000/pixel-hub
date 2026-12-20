"""Six original pixel landscapes for Living city, from the firefly glade to the pit lane."""

# ruff: noqa: PLR2004, S311  # Pixel coordinates and deterministic decorative noise.
from __future__ import annotations

from math import isqrt
from random import Random

from PIL import Image, ImageDraw

from pixelhub.apps.living_city.alpine import _colours
from pixelhub.apps.living_city.art import INK, WHITE, Scene, mix, ridge_face
from pixelhub.sdk import RGB

Draw = ImageDraw.ImageDraw


def _sprite(
    d: Draw, x: int, y: int, unit: int, pixels: tuple[str, ...], *, colours: dict[str, RGB]
) -> None:
    """The anchor is the bottom centre. Each design works down to a one-pixel grid."""
    left = x - len(pixels[0]) * unit // 2
    for j, row in enumerate(reversed(pixels)):
        b = y - j * unit
        for i, c in enumerate(row):
            if c != ".":
                a = left + i * unit
                d.rectangle((a, b - unit + 1, a + unit - 1, b), fill=colours[c])


def _gradient(d: Draw, s: Scene, top: RGB, mid: RGB, haze: RGB) -> None:
    w, h = s.width, s.height
    if s.overcast and not s.paper:
        top, mid = mix(top, mid, 0.25), mix(mid, haze, 0.34)
    step = max(1, h // 54)
    for y in range(0, h, step):
        t = min(200, y * 300 // h)
        col = mix(top, mid, t / 100) if t < 100 else mix(mid, haze, (t - 100) / 100)
        d.rectangle((0, y, w, y + step - 1), fill=col)


def _ridge(d: Draw, s: Scene, rng: Random, y: int, r: int, *, colour: RGB, edge: RGB) -> None:
    """Broken ridge line with long slopes cut by small shelves."""
    x = -r
    top = y
    while x < s.width:
        end = x + rng.randint(1, 2 * r)
        b = y - rng.randrange(r)
        d.polygon([(x, y), (x, top), (end, b), (end, y)], fill=colour)
        d.line((x, top, end, b), fill=edge)
        x, top = end, b


def _cluster(d: Draw, rng: Random, x: int, y: int, r: int, *, shadow: RGB, lit: RGB) -> None:
    for _ in range(9):
        a, b = x + rng.randint(-r, r), y + rng.randint(-r, r) // 2
        size = rng.randint(max(1, r // 3), r)
        d.ellipse((a - size, b - size, a + size, b + size // 2), fill=shadow)
        d.ellipse((a - size, b - size, a + size // 2, b - size // 3), fill=lit)
        d.line((a + size, b - size // 2, a + size + size // 3, b - size // 2), fill=lit)


def _forest(d: Draw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    top, air, haze, far, mid, bark, dark, moss, light = _colours(
        s,
        "164269 4fb896 fff69d 53a88a 157479 0c465a 071838 25785c a6ef60",
        "322359 995689 ffbe7e 95507b 502f68 281e4d 0d1134 a83f75 ff9770",
        "080a33 21559b 48f3e1 226696 0c376b 081846 040722 053c5c 00ac9e",
        "....####.",
    )
    _gradient(d, s, top, air, haze)
    # Slanted shafts of light behind receding trunks.
    for x in range(w // 2, -h, -max(4, h // 3)):
        for y in range(h * 2 // 3):
            a = x + (h - y) // 2
            colour = mix(top, air, 3 * y / h) if 3 * y < h else mix(air, haze, 3 * y / h - 1)
            d.line((a, y, a + h // 9, y), fill=mix(colour, haze, 0.22))
            d.point((a - 2, y), fill=mix(colour, haze, 0.18))
    for layer, col in enumerate((far, mid, bark)):
        n = max(2, h // (9 - layer * 3))
        for x in range(-n, w + n, n):
            a = x + rng.randrange(n)
            if abs(a - w // 2) < min(w, h) * (layer + 1) // 10:
                continue
            r = max(1, n // 6)
            v = h * (65 + layer * 6) // 100
            b = a + rng.randint(-r, r)
            d.polygon(
                [
                    (a - r, 0),
                    (a + r, 0),
                    (b + r, v - r),
                    (b + 3 * r, v),
                    (b - 3 * r, v),
                    (b - r, v - r),
                ],
                fill=col,
            )
            d.polygon([(a, h // 3), (a + n, h // 8), (a, h // 3 + r)], fill=col)
            d.polygon([(a, h // 2), (a - n, h // 4), (a, h // 2 - r)], fill=col)
            _cluster(d, rng, a, r, n // 2, shadow=col, lit=col)
            _cluster(d, rng, b, v, n // 2, shadow=col, lit=col)
        y = h * (64 + layer * 6) // 100
        d.rectangle((0, y, w, h), fill=col)
    # A winding stream between two mossy banks.
    for y in range(h * 64 // 100, h):
        t = y - h * 64 // 100
        bend = abs(t - h // 6) - h // 12
        x = w // 2 + bend * min(w, h) // h
        r = 1 + t * min(w, h) // (2 * h)
        d.line((x - r, y, x + r, y), fill=haze if s.paper else mix(haze, mid, min(1, t * 3 / h)))
        if y % 3:
            d.line((x - rng.randrange(r), y, x + rng.randrange(r), y), fill=air)
    u = min(w, h * 2)
    for side in (-1, 1):
        a = 0 if side == 1 else w - 1

        def tree(*coords: tuple[int, int], side: int = side, a: int = a) -> list[tuple[int, int]]:
            return [(a + side * x * u // 100, y * h // 100) for x, y in coords]

        d.polygon(tree((0, 0), (27, 0), (17, 19), (13, 42), (17, 67), (32, 83), (0, 95)), fill=dark)
        d.polygon(
            tree((9, 53), (20, 33), (34, 30), (23, 32), (18, 34), (27, 15), (10, 32)), fill=dark
        )
        d.line(tree((12, 37), (16, 64), (24, 77), (15, 69), (11, 56)), fill=bark)
        for j in range(6):
            x = a + side * (j + 1) * u // 19
            _cluster(d, rng, x, 0, u // 14, shadow=dark, lit=bark)
            d.line((x, 0, x, rng.randrange(h // 8, h // 3)), fill=dark)
        for _ in range(35):
            x = a + side * rng.randrange(2 * u // 5)
            y = h * 75 // 100 + abs(x - a) * h // (3 * u) + rng.randint(0, h // 12)
            r = max(1, u // 28)
            d.ellipse((x - r, y - r, x + r, y + r), fill=moss)
            d.line((x - r, y - r, x, y - r), fill=light)
            d.rectangle((x - r, y, x + r, h), fill=dark)
        for _ in range(u // 2):
            x = a + side * rng.randrange(2 * u // 5)
            y = h - rng.randrange(h // 10)
            blade = rng.randint(1, h // 12)
            d.line(
                (x, y, x + side * blade // 2, y - blade), fill=moss if rng.randrange(4) else light
            )
    _mushrooms(d, s)


_CAP = (
    "...aaa...",
    "..ahhah..",
    ".ahhaaaa.",
    ".aaaahha.",
    "assaaaaaa",
    ".lwwwwwl.",
    "...wl....",
    "....wl...",
    "....wl...",
    "...wll...",
)


def _mushrooms(d: Draw, s: Scene) -> None:
    w, h = s.width, s.height
    for side, x, y, scale in ((1, 17, 83, 32), (-1, 18, 91, 40), (1, 33, 92, 64), (-1, 7, 85, 60)):
        if scale > 40 and w < 48:
            continue
        unit = max(1, min(h // scale, w // (scale + 12)))
        a = w * x // 100 if side == 1 else w - w * x // 100
        cap, shade, stem, spots = (
            _colours(
                s,
                "ef3764 98285c f9a176 fff9b4",
                "f43c96 a42486 ffc482 fffadc",
                "00d4f6 097cde 8692ff dffeff",
                "###.",
            )
            if side == 1
            else _colours(
                s,
                "f88836 cd314b f1bf85 fffab9",
                "c23aff 742ae2 ffacbb fff5ea",
                "fb40bf a326bd f99afa fff0fe",
                "###.",
            )
        )
        _sprite(
            d,
            a,
            h * y // 100,
            unit,
            _CAP,
            colours={
                "a": WHITE if s.paper else cap,
                "s": shade,
                "l": stem,
                "h": INK if s.paper else spots,
                "w": WHITE,
            },
        )


def _fireflies(d: Draw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    rng = Random(s.seed + 3)
    for i in range(max(10, w * 10 // h)):
        x = rng.randrange(w)
        y = rng.randrange(h // 8, h * 9 // 10)
        t = (tick + rng.randrange(72)) % 72
        x += (abs(36 - t) - 18) * h // 180
        y += (abs(9 - t % 18) - 4) * h // 90
        r = max(1, h // 48)
        if s.paper:
            d.ellipse((x - r, y - r, x + r, y + r), fill=WHITE, outline=INK)
        elif t < 59:
            if 12 < t < 37:
                d.ellipse(
                    (x - r, y - r, x + r, y + r), fill=(219, 126, 38) if i % 3 else (61, 186, 97)
                )
            d.line(
                (x, y, x + r - 1, y), fill=(255, 255, 137) if t < 42 else (163, 207, 61), width=r
            )


def _moon(d: Draw, x: int, y: int, r: int, palette: list[RGB]) -> None:
    lit, shadow, rim = palette
    for dy in range(-r, r + 1):
        dx = isqrt(r * r - dy * dy)
        b = y + dy
        d.line((x - dx, b, x + dx, b), fill=shadow)
        d.line((x - dx, b, x + dx * 2 // 3 + dy // 4, b), fill=lit)
        d.line((x - dx, b, x - dx + max(0, r // 8), b), fill=rim)
    for u, v, n in ((-4, -3, 2), (1, -5, 1), (-1, 2, 2), (-5, 4, 1)):
        a = x + r * u // 10
        b = y + r * v // 10
        k = r * n // 10
        d.ellipse((a - k, b - k, a + k, b + k), fill=shadow)
        d.line((a - k, b + k, a, b + k), fill=rim)


def _alien(d: Draw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    top, mid, haze, far, cliff, rock, night, soil, edge = _colours(
        s,
        "15346f 2783a7 ffeed8 908094 6e466b 462659 24123b eb784f ffce79",
        "391352 a33485 ffaa76 b9387e 832663 4a1758 1a0f36 d6476b ffa863",
        "08091f 272383 e367a6 732f98 492183 231455 070b29 4c3099 b54bd3",
        "...###..#",
    )
    _gradient(d, s, top, mid, haze)
    for _ in range(w * h // 99):
        x, y = rng.randrange(w), rng.randrange(h // 2)
        d.point((x, y), fill=INK if s.paper else rng.choice([mid, haze, WHITE]))
    # Two cratered moons, their dark limbs facing away from the same star.
    r = min(h // 5, w // 5)
    _moon(
        d,
        w * 64 // 100,
        h // 4,
        r,
        _colours(s, "ffc471 ef7376 fffde3", "ff9c58 e74671 fff09f", "ab88ff 6646bf e0edff", ".##"),
    )
    _moon(
        d,
        w * 31 // 100,
        h * 31 // 100,
        max(2, r // 2),
        _colours(s, "91ffe9 58b1cf ffffff", "edc6ff 9336a6 fffcfd", "41dcff 2b7ad1 fdfcff", ".##"),
    )
    horizon = h * 67 // 100
    _ridge(d, s, rng, horizon, h // 5, colour=far, edge=haze)
    # Aeolian spires with mushroom-like overhangs.
    for x in range(0, w, max(4, h // 4)):
        y = horizon - rng.randint(h // 10, h // 5)
        if x < w // 5 or x > w * 4 // 5:
            y -= h // 6
        n = rng.randint(1, max(2, h // 14))
        d.polygon(
            [
                (x - 2 * n, horizon),
                (x - n, y + 2 * n),
                (x - 2 * n, y),
                (x + 2 * n, y - n),
                (x + n, y + n),
                (x + n, horizon - n),
                (x + 3 * n, horizon),
            ],
            fill=cliff,
        )
        d.polygon(
            [
                (x - n, y + 2 * n),
                (x - 2 * n, y),
                (x + 2 * n, y - n),
                (x, y),
                (x + 1, horizon),
                (x - n, horizon),
            ],
            fill=rock,
        )
        d.line((x - 2 * n, y, x + 2 * n, y - n), fill=edge)
    d.rectangle((0, horizon, w, h), fill=soil)
    for _ in range(w // 2):
        x, y = rng.randrange(w), rng.randrange(horizon, h)
        d.line((x, y, x + rng.randrange(h // 6), y), fill=rng.choice([edge, cliff]))
    _ridge(d, s, rng, h, h // 8, colour=night, edge=rock)
    for side in (1, -1):
        x = w // 9 if side == 1 else w * 9 // 10
        for i in range(6):
            u = rng.randrange(1, max(2, min(h // 16, w // 18)))
            a = x + rng.randint(-3 * u, 3 * u)
            b = h - rng.randrange(h // 12) - 1
            tip = (a + side * (i % 3 - 1) * u, b - u * rng.randint(4, 8))
            gem = INK if s.paper else (17, 225, 211)
            d.polygon([(a - u, b), tip, (a + u, b)], fill=gem)
            d.polygon([tip, (a, b), (a + u, b)], fill=rock)
            d.line((a - u, b, *tip), fill=WHITE)


_EXPLORER = (
    "..wwww.",
    ".wggggs",
    ".wgcdds",
    ".wddddd",
    "s.wwss.",
    "scwwsw.",
    "sswccw.",
    ".wssws.",
)


def _expedition(d: Draw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    u = max(1, min(w // 28, h // 36))
    palette = {
        "w": WHITE,
        "g": INK if s.paper else (255, 180, 26),
        "d": INK,
        "c": INK if s.paper else (54, 239, 251),
        "s": INK if s.paper else (119, 129, 220),
    }
    count = max(2, w // max(1, h))
    for i in range(count):
        x = (tick * u // 3 + i * (w + 12 * u) // count + w // 3) % (w + 12 * u) - 6 * u
        palette["g"] = INK if s.paper else (255, 180, 26) if i % 2 else (141, 231, 251)
        y = h * 88 // 100 - (i % 2) * u
        step = (tick // 3 + i) % 4
        d.ellipse((x - 4 * u, y - u, x + 4 * u, y + u), fill=INK if s.paper else (22, 11, 58))
        for side in (-1, 1):
            a = x + side * (1 + step % 2) * u
            b = y - (u if step == 2 + side else 0)
            d.rectangle((a - u, y - 2 * u, a, b), fill=palette["g"])
            d.line((a - u, b, a + u, b), fill=palette["s"], width=u)
        _sprite(d, x, y - 2 * u, u, _EXPLORER, colours=palette)
        d.line((x + 4 * u, y - 7 * u, x + 4 * u, y), fill=palette["d"], width=u)
        d.line(
            (x + 4 * u, y - 7 * u, x + 5 * u, y - 7 * u),
            fill=palette["c"] if tick % 9 else WHITE,
            width=u,
        )


def _volcano(d: Draw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    top, mid, haze, ash, far, peak, rock, dark, fire, burn = _colours(
        s,
        "442450 b9394a ffac43 58253c a93844 731d3c 361739 160d25 fe5524 ffce53",
        "301842 aa1848 ff8d46 401539 911c45 641636 291232 100922 f9341d ffa830",
        "070622 4a144e ef3752 1f1043 711339 571035 261131 080619 f62929 ffa42d",
        "...####.#.",
    )
    _gradient(d, s, top, mid, haze)
    x = w * 55 // 100
    y = h * 32 // 100
    r = max(2, min(w, h) // 11)
    for i in range(16):
        a = x - i * i * h // 765
        b = y - i * h // 42
        size = r * (i + 3) // 8
        d.ellipse((a - size, b - size, a + size, b + size), fill=ash)
        d.ellipse((a - size, b - size, a, b), fill=rock)
    floor = h * 76 // 100
    _ridge(d, s, rng, floor, h // 3, colour=far, edge=ash)
    for side in (-1, 1):

        def pt(u: int, v: int, side: int = side) -> tuple[int, int]:
            return (x + side * u * r // 10, y + v * (floor - y) // 100)

        slope = [pt(0, 0), pt(10, -3), pt(20, 25), pt(30, 39), pt(34, 49), pt(73, 88), pt(100, 100)]
        d.polygon([*slope, pt(0, 100)], fill=peak if side < 0 else rock)
        for j in range(8):
            d.polygon(
                [pt(j, 3), pt(10 * j, 100), pt(8 * j, 100), pt(5 * j, 60)],
                fill=rng.choice([peak, rock, dark]),
            )
        d.line(slope, fill=fire)
        lava = [
            pt(side * 2, 0),
            pt(6, 16),
            pt(5, 27),
            pt(17, 45),
            pt(14, 51),
            pt(38, 78),
            pt(45, 100),
        ]
        for j in range(r // 2 + 1):
            d.line([(a + j, b) for a, b in lava], fill=fire if j != r // 4 else burn)
        d.line([lava[2], pt(14, 36), pt(17, 34), pt(33, 58)], fill=fire)
    d.rectangle((0, floor, w, h), fill=fire)
    for _ in range(w // 2):
        a, b = rng.randrange(w), rng.randrange(floor, h)
        d.line((a, b, a + rng.randrange(h // 5), b), fill=rng.choice([burn, peak]))
    _ridge(d, s, rng, h, h // 7, colour=dark, edge=rock)
    for side in (-1, 1):
        for i in range(18):
            a = i * min(w // 2, h) // 32
            b = floor + i * h // 70
            a = a if side == 1 else w - 1 - a
            n = max(1, min(w // 20, h // 20))
            top_edge = b - rng.randrange(h // 5)
            d.rectangle((a - n, top_edge, a + n, h), fill=dark)
            d.line((a - n, top_edge, a + n, top_edge), fill=peak)
            d.line((a + side * n, top_edge, a + side * n, b), fill=fire)


def _eruption(d: Draw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    x, y = w * 55 // 100, h * 32 // 100
    r = max(2, min(w, h) // 11)
    hot, fire, ember = (
        (WHITE, INK, INK) if s.paper else ((255, 254, 143), (255, 136, 12), (255, 63, 19))
    )
    d.ellipse((x - r, y - r // 2, x + r, y + r // 2), fill=fire)
    d.line((x - r, y, x + r, y), fill=hot)
    # Falling fragments follow parabolic arcs. A higher fountain breaks through in bursts.
    for i in range(22):
        age = (tick + 8 * i) % 21
        burst = (tick - age) % 160 > 127
        reach = r * (2 + i % 5) // 2
        rise = r * (1 + i % 4) * (2 if burst else 1) // 2
        side = 1 if i % 2 else -1
        a = x + side * age * reach // 21
        b = y - 4 * rise * age * (21 - age) // 441 + age * age * r // 441
        n = max(0, r // 5)
        d.line((a - n, b, a + n, b), fill=hot if age < 9 else ember, width=n + 1)
    for i in range(max(15, w // 8)):
        a = (i * 37 + tick * (1 + i % 3)) % w
        b = h - (i * i * 13 + tick) % (h * 3 // 4)
        d.line((a, b, a + r // 6, b), fill=fire if i % 3 else hot)


def _arctic(d: Draw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    top, mid, haze, peak, ice, snow, shade, wall, red, gold = _colours(
        s,
        "164982 488dbb a4dfef 5482be 86bdde d8f7ff 102656 ad3343 ff693a fff491",
        "1a2264 6e62ba ff9990 5854a1 9981c4 ffd2d0 211637 812545 f35a33 ffdf67",
        "020922 103076 0fbdca 203579 2562a6 81c4eb 050d2d 8a2048 eb4442 ffd96e",
        "...#..###.",
    )
    _gradient(d, s, top, mid, haze)
    base = h * 66 // 100
    _ridge(d, s, rng, base, h // 3, colour=peak, edge=haze)
    n = max(2, h // 6)
    for x0 in range(0, w + n, n):
        x = x0 + rng.randrange(n)
        y = rng.randint(h // 3, h // 2)
        ridge_face(
            d, [(x - n * 2, base), (x - n // 2, y + n // 2), (x, y), (x + n, base)], fill=peak
        )
        ridge_face(
            d,
            [
                (x, y),
                (x - n // 2, y + n // 2),
                (x - n * 2, base),
                (x - n // 2, base),
                (x - n // 3, y + n // 2),
            ],
            fill=ice,
        )
        d.line((x - n, y + n, x, y, x + n // 3, y + n // 2), fill=INK if s.paper else snow)
    d.rectangle((0, base, w, h), fill=snow)
    for _ in range(w // 3):
        x, y = rng.randrange(w), rng.randrange(base, h)
        d.line((x, y, x + rng.randrange(h // 4), y), fill=ice if not s.paper else INK)
    # Wind-scoured drifts and a stilted laboratory.
    u = max(1, min(w // 38, h // 32))
    x, y = w * 55 // 100, h * 75 // 100
    d.polygon(
        [(x - 12 * u, y), (x + 12 * u, y), (x + 19 * u, y + 3 * u), (x - 6 * u, y + 3 * u)],
        fill=ice,
    )
    for i in (-11, -8, -4, 2, 8):
        a = x + i * u
        d.rectangle((a, y - 4 * u, a + u - 1, y), fill=shade)
    for a, b, elevation in ((-12, -5, 8), (-6, 10, 10)):
        left, right, roof = x + a * u, x + b * u, y - elevation * u
        d.rectangle((left, roof, right, y - 2 * u), fill=shade)
        d.rectangle((left, roof + u, right - u, y - 3 * u), fill=wall)
        d.rectangle((left, roof + u, right - 3 * u, y - 4 * u), fill=red)
        d.line((left - u, roof, right, roof), fill=shade, width=u * 2)
        d.line((left - u, roof - u, right, roof - u), fill=snow, width=u)
        for i in range(a + 1, b - 3, 3):
            z = x + i * u
            d.rectangle((z, roof + 2 * u, z + 2 * u - 1, roof + 4 * u - 1), fill=gold)
    for i in range(5):
        a = x + (10 + i) * u
        d.rectangle((a, y - (5 - i) * u, a + u, y - (4 - i) * u), fill=shade)
    # Radar dome with a segmented shell, guyed aerial and supply drums.
    x -= u
    d.ellipse((x - 4 * u, y - 17 * u, x + 4 * u, y - 10 * u), fill=snow, outline=shade)
    d.line((x - 3 * u, y - 15 * u, x - u, y - 12 * u, x + 2 * u, y - 16 * u), fill=peak)
    d.rectangle((x - 4 * u, y - 12 * u, x + 4 * u, y - 11 * u), fill=shade)
    for i in (-4, 4):
        d.line((x + (i - 9) * u, y - 9 * u, x - 9 * u, y - 17 * u), fill=shade)
    d.line((x - 9 * u, y - 8 * u, x - 9 * u, y - 20 * u), fill=shade, width=u)
    for i in range(4):
        a = x - (12 + 3 * i) * u
        d.rectangle((a, y - 2 * u, a + 2 * u, y + u), fill=red if i % 2 else shade)
        d.line((a, y - u, a + 2 * u, y - u), fill=snow)
    _ridge(d, s, rng, h, h // 9, colour=ice, edge=snow if not s.paper else INK)


def _blizzard(d: Draw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    u = max(1, min(w // 38, h // 32))
    x, y = w * 55 // 100, h * 75 // 100
    shade = INK if s.paper else (10, 24, 58)
    d.line((x + 7 * u, y - 10 * u, x + 7 * u, y - 18 * u), fill=shade, width=u)
    for i in range(7 * u):
        a = x + 7 * u + i
        b = y - 18 * u + (abs((i * 2 // u - tick) % 10 - 5) - 2) * i // 21
        d.line((a, b, a, b + 2 * u), fill=shade if s.paper else (255, 88, 41))
        if i // u in (1, 4):
            d.line((a, b, a, b + 2 * u), fill=WHITE)
    if tick % 16 < 6:
        d.rectangle(
            (x - 11 * u, y - 21 * u, x - 10 * u, y - 20 * u), fill=INK if s.paper else (255, 46, 43)
        )
    # Flurries carry across the joined panels. Strong gusts recur roughly every half minute.
    rng = Random(s.seed + 9)
    gust = (tick % 211) > 158
    n = max(1, h // 105)
    for i in range(max(15, w * h // (85 * n * n))):
        speed = (2 + i % 3) * n
        a = (rng.randrange(w) + tick * speed) % w
        b = (rng.randrange(h) + tick * n // 2) % h
        k = n * (i % 4 if gust else i % 2)
        d.line((a, b, a + k, b + k // 4), fill=INK if s.paper else WHITE)


def _circuit(d: Draw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    sky, mid, haze, back, wall, shade, road, aqua, sign, lamp = _colours(
        s,
        "284381 657eba f2ae84 424577 38416b 111529 434a63 34ffeb ff344d ffff9e",
        "241250 aa3983 ff995e 682565 411e56 130c2d 43214c 18fdff ff285a ffcb61",
        "050524 231560 a32784 38196b 211554 080923 18183b 0cf1ff ff1671 ffce56",
        "...###..#.",
    )
    _gradient(d, s, sky, mid, haze)
    roof = h * 36 // 100
    apron = h * 61 // 100
    u = max(1, min(h // 32, w // 46))
    for x in range(0, w, 3 * u):
        y = rng.randint(h // 10, roof)
        d.rectangle((x, y, x + 3 * u, roof), fill=back)
        for j in range(y + 1, roof - u, u + 1):
            d.line((x + u, j, x + 2 * u, j), fill=rng.choice([wall, shade, lamp]))
    # Service bays of a floodlit pit lane.
    d.rectangle((0, roof, w, h), fill=wall)
    d.line((0, roof, w, roof), fill=aqua, width=u)
    for i, x in enumerate(range(-u, w, 13 * u)):
        neon = (sign, aqua, lamp)[i % 3]
        d.rectangle((x, roof + 2 * u, x + 11 * u, apron), fill=shade)
        d.line((x + u, roof + 2 * u, x + 10 * u, roof + 2 * u), fill=neon, width=u)
        d.line((x + u, roof + 3 * u, x + u, apron), fill=neon, width=u)
        for j in range(3):
            a = x + (3 + j * 2) * u
            d.rectangle((a, apron - 4 * u, a + u - 1, apron - 3 * u), fill=neon)
            d.line((a, apron - 2 * u, a, apron), fill=wall if not s.paper else WHITE, width=u)
        d.rectangle((x + 9 * u, apron - 3 * u, x + 10 * u, apron), fill=wall)
        d.line((x + 9 * u, apron - 2 * u, x + 10 * u, apron - 2 * u), fill=lamp)
    for x in range(6 * u, w, 24 * u):
        d.line((x, roof, x, roof - 7 * u), fill=shade, width=u)
        for i in range(4):
            a = x + (i * 2 - 3) * u
            d.rectangle(
                (a, roof - 8 * u, a + u, roof - 7 * u), fill=lamp, outline=INK if s.paper else None
            )
        d.line((x - 4 * u, roof - 6 * u, x + 4 * u, roof - 6 * u), fill=WHITE)
    d.rectangle((0, apron, w, h), fill=road)
    d.line((0, apron + u, w, apron + u), fill=aqua, width=u)
    for x in range(0, w, 8 * u):
        d.line((x, h - 2 * u, x + 4 * u, h - 2 * u), fill=sign, width=u)
        d.line((x + 4 * u, h - 2 * u, x + 8 * u, h - 2 * u), fill=WHITE, width=u)
        d.line((x, apron + 4 * u, x + 2 * u, apron + 4 * u), fill=wall if not s.paper else INK)
    # Checkered timing gantry above the garages.
    x = w * 69 // 100
    for a in (-6, 5):
        d.line((x + a * u, roof, x + a * u, roof - 9 * u), fill=shade, width=u)
    for i in range(6):
        for j in range(3):
            a = x + (2 * i - 6) * u
            b = roof + (2 * j - 10) * u
            d.rectangle((a, b, a + 2 * u - 1, b + 2 * u - 1), fill=shade if (i + j) % 2 else WHITE)


_RACER = (
    "rrr....ww..........",
    ".r...rrrdbw........",
    ".rddrrrrddrrrdd....",
    "rdssdrrwwrrrdsssd.r",
    ".dwwdrrrrrrrdwwwdr.",
    ".dssdddddddddsssd..",
    "..dd.........ddd...",
)


def _race(d: Draw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    u = max(1, min(h // 32, w // 46))
    shade = INK if s.paper else (5, 4, 25)
    yellow = INK if s.paper else (255, 217, 37)
    # The far car is being serviced. A crew member's paddle rises to release it.
    a = w // 4
    b = h * 61 // 100
    d.rectangle((a - 4 * u, b - 2 * u, a + 4 * u, b), fill=yellow)
    for side in (-1, 1):
        z = a + side * 3 * u
        d.ellipse((z - u, b - u, z + u, b + u), fill=shade)
    high = b - (3 + min(2, abs(tick % 38 - 19) // 5)) * u
    d.line((a + 6 * u, b, a + 6 * u, high), fill=shade, width=u)
    d.ellipse((a + 5 * u, high - u, a + 7 * u, high + u), fill=yellow)
    for i in (0, 2, 1):
        cycle = w + 26 * u
        x = (tick * (2 + i % 2) * u + i * cycle // 4 + w // 2) % cycle - 13 * u
        y = h - 3 * u if i == 1 else h * 72 // 100 + 3 * u
        paint = INK if s.paper else ((250, 32, 79), (8, 213, 250), (251, 149, 6))[i]
        for dy in (1, 3):
            d.line((x - 14 * u, y - dy * u, x - 7 * u, y - dy * u), fill=paint)
        d.line((x - 9 * u, y, x + 9 * u, y), fill=shade, width=u)
        _sprite(
            d,
            x,
            y,
            u,
            _RACER,
            colours={
                "w": WHITE,
                "r": paint,
                "d": shade,
                "s": WHITE if s.paper else (75, 76, 118),
                "b": yellow,
            },
        )


def _countryside(d: Draw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    sky, mid, haze, sun, peak, snow, far, near, grass, water, ink = _colours(
        s,
        "4e81c7 ffbca9 ffe59c ff564b 6b77b6 fff4e1 4f7384 135159 9dcd56 78cecb 20203f",
        "493491 ee7d86 ffa765 ffffac 794588 ffd7a4 6a3967 4a2452 d87952 d56675 241435",
        "0a0b37 433886 c16aa0 ffedc1 393983 9badef 252369 151542 28578a 3c5297 080920",
        "...##.##..#",
    )
    _gradient(d, s, sky, mid, haze)
    if not s.storm:
        x, y = w * 68 // 100, h // 4
        r = min(w // 8, h // 8)
        d.ellipse((x - r, y - r, x + r, y + r), fill=sun)
        if s.phase == "night":
            for _ in range(w * h // 210):
                d.point((rng.randrange(w), rng.randrange(h // 3)), fill=snow)
    for _ in range(max(5, w // 20)):
        x, y = rng.randrange(w), rng.randint(h // 5, h // 2)
        d.line((x, y, x + rng.randint(h // 8, h // 2), y), fill=haze if not s.paper else INK)
    x, y = w * 42 // 100, h * 28 // 100
    r = max(1, h // 18)
    d.polygon(
        [
            (x - 10 * r, h * 68 // 100),
            (x - 10 * r, y + 6 * r),
            (x - 4 * r, y + 3 * r),
            (x - r, y),
            (x + r, y),
            (x + 5 * r, y + 4 * r),
            (x + 10 * r, y + 6 * r),
            (x + 10 * r, h * 68 // 100),
        ],
        fill=peak,
    )
    d.polygon(
        [
            (x - 4 * r, y + 3 * r),
            (x - r, y),
            (x + r, y),
            (x + 4 * r, y + 3 * r),
            (x + 2 * r, y + 2 * r),
            (x + 2 * r, y + 3 * r),
            (x + r, y + r),
            (x, y + 2 * r),
            (x, y + r),
            (x - 2 * r, y + 3 * r),
            (x - r, y + r),
        ],
        fill=snow,
        outline=INK if s.paper else None,
    )
    _ridge(d, s, rng, h * 68 // 100, h // 5, colour=far, edge=peak)
    _ridge(d, s, rng, h * 73 // 100, h // 8, colour=near, edge=grass)
    # Tiered paddies, the lower mirrors catching a streak of sky.
    d.rectangle((0, h * 72 // 100, w, h), fill=water)
    u = max(1, h // 36)
    for i in range(3):
        y = h * (76 + i * 9) // 100
        d.line((0, y, w, y), fill=near, width=u)
        d.line((0, y - u, w, y - u), fill=grass, width=u)
        for a in range(0, w, h // 3):
            d.line((a, y, a - h // 13, y + h // 12), fill=near)
        for _ in range(w // 7):
            a = rng.randrange(w)
            d.line((a, y + u, a + rng.randrange(h // 10), y + u), fill=haze)
    # Rails and power lines.
    level = h * 72 // 100
    d.line((0, level, w, level), fill=ink, width=u)
    for x in range(3 * u, w, h):
        d.line((x, level - 9 * u, x, level), fill=ink, width=u)
        d.line((x - 2 * u, level - 8 * u, x + 2 * u, level - 8 * u), fill=ink)
        d.line((x, level - 8 * u, x + h // 2, level - 7 * u, x + h, level - 8 * u), fill=ink)


_TRAIN = (
    "..ssssssssssssss.",
    ".wwwwwwwwwwwwwwww",
    ".dllldlldlldlllld",
    ".dllldlldlldlllld",
    "wrrrrrrrrrrrrrrrw",
    "rwwwrrwwwwwwwwwwr",
    ".ddddd......dddd.",
)


def _sakura(d: Draw, s: Scene, tick: int) -> None:
    w, h = s.width, s.height
    ink, red, lit, petal, blossom, lamp = _colours(
        s,
        "211341 d03830 ff8263 db4d85 ffaac8 fff3e2",
        "260f2b e3383a ff9b50 d4307c ff8ca4 fff5b4",
        "0d0b2c ae1442 fe625c 812263 f24892 ffcd78",
        "###...",
    )
    unit = max(1, min(h // 32, w // 28))
    span = 17 * unit
    count = max(2, w // (span * 2))
    nose = (tick * unit + w * 7 // 10) % (w + span * count)
    y = h * 72 // 100 - 1
    glass = (37, 86, 122) if s.phase == "day" and not s.paper else lamp
    for i in range(count):
        x = nose - span // 2 - i * span
        _sprite(
            d, x, y, unit, _TRAIN, colours={"w": WHITE, "s": ink, "l": glass, "d": ink, "r": red}
        )
    d.line((nose - unit, y - unit, nose - 1, y - unit), fill=WHITE, width=unit)
    # Vermilion gate in the foreground.
    u = max(1, min(h // 30, w // 40))
    x, y = w * 77 // 100, h * 94 // 100
    for side in (-1, 1):
        a = x + side * 3 * u
        d.rectangle((a - u, y - 10 * u, a, y), fill=red)
        d.line((a - u, y - 2 * u, a - u, y - 8 * u), fill=lit)
        d.rectangle((a - u, y - 2 * u, a, y), fill=ink)
    d.line((x - 5 * u, y - 7 * u, x + 5 * u, y - 7 * u), fill=red, width=u)
    d.line((x - 6 * u, y - 10 * u, x + 6 * u, y - 10 * u), fill=red, width=2 * u)
    d.line(
        (
            x - 7 * u,
            y - 12 * u,
            x - 4 * u,
            y - 11 * u,
            x + 4 * u,
            y - 11 * u,
            x + 7 * u,
            y - 12 * u,
        ),
        fill=ink,
    )
    d.line((x, y - 10 * u, x, y - 7 * u), fill=ink, width=u)
    # Blossoming boughs frame the moving train.
    rng = Random(s.seed + 2)
    for edge, side in ((0, 1), (w - 1, -1)):
        a = edge + side * w // 14
        r = max(2, min(h // 7, w // 13))
        d.polygon(
            [
                (a - side * r // 2, h),
                (a, h),
                (a, h // 2),
                (a + side * r, h // 3),
                (a - r * side // 2, h // 2),
            ],
            fill=ink,
        )
        for j in range(6):
            b = a + side * rng.randrange(2 * r)
            c = h // 3 + rng.randint(-r, r)
            d.line((a, h // 2, b, c), fill=ink, width=1)
            _cluster(d, rng, b, c, r // 2, shadow=petal if not s.paper else ink, lit=blossom)
            _cluster(
                d,
                rng,
                edge + j * r * side // 3,
                h,
                r // 2,
                shadow=petal if not s.paper else ink,
                lit=blossom,
            )
    for i in range(max(8, w // 6)):
        b = (rng.randrange(h) + tick * (1 + i % 2) * unit // 2) % h
        a = (rng.randrange(w) + tick * unit // 2 + abs((tick + i) % 12 - 6)) % w
        d.line((a, b, a + unit - 1, b), fill=ink if s.paper else lamp if i % 2 else blossom)


_BACKDROPS = {
    "forest": _forest,
    "alien": _alien,
    "volcano": _volcano,
    "arctic": _arctic,
    "circuit": _circuit,
    "countryside": _countryside,
}
_MOTIONS = {
    "forest": _fireflies,
    "alien": _expedition,
    "volcano": _eruption,
    "arctic": _blizzard,
    "circuit": _race,
    "countryside": _sakura,
}


def backdrop(s: Scene) -> Image.Image:
    img = Image.new("RGB", (s.width, s.height))
    _BACKDROPS[s.district](ImageDraw.Draw(img), s, Random(s.seed))
    return img


def motion(img: Image.Image, s: Scene, tick: int) -> None:
    _MOTIONS[s.district](ImageDraw.Draw(img), s, 0 if s.paper else tick)
