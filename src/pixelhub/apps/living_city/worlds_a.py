"""Original animated dioramas, from the abyss to low Earth orbit."""

# ruff: noqa: PLR2004, S311, PLR0917  # Pixel geometry and seeded decorative noise.
from __future__ import annotations

from functools import lru_cache
from math import isqrt
from random import Random

from PIL import Image, ImageDraw

from pixelhub.apps.living_city import alpine
from pixelhub.apps.living_city.art import INK, WHITE, Scene, mix, sky
from pixelhub.sdk import RGB

Draw = ImageDraw.ImageDraw


def _tones(s: Scene, ink: str, day: str, twilight: str = "", night: str = "") -> list[RGB]:
    if s.paper:
        return [INK if c == "#" else WHITE for c in ink]
    colours = {"day": day, "twilight": twilight or day, "night": night or day}
    return [(int(c[:2], 16), int(c[2:4], 16), int(c[4:], 16)) for c in colours[s.phase].split()]


def _unit(s: Scene) -> int:
    return max(1, min(s.width // 36, s.height // 32))


def _swell(tick: int, amplitude: int, period: int) -> int:
    # Parabolic half-waves with a pause at each end.
    t = tick % period
    n = period // 2
    a = t % n
    value = (4 * amplitude * a * (n - a) + n * n // 2) // (n * n)
    return value if t < n else -value


@lru_cache(maxsize=64)
def _runs(pattern: str) -> list[tuple[int, int, int, int]]:
    """Store adjacent sprite pixels as horizontal spans. Dots leave the scene visible."""
    spans = []
    for j, row in enumerate(pattern.split()):
        i = 0
        while i < len(row):
            end = i + 1
            while end < len(row) and row[end] == row[i]:
                end += 1
            if row[i] != ".":
                spans.append((i, j, end, int(row[i])))
            i = end
    return spans


def _stamp(d: Draw, x: int, y: int, u: int, palette: list[RGB], pattern: str) -> None:
    for i, j, end, index in _runs(pattern):
        d.rectangle((x + i * u, y + j * u, x + end * u - 1, y + (j + 1) * u - 1), palette[index])


def _wash(d: Draw, w: int, y: int, end: int, start: RGB, stop: RGB) -> None:
    step = max(1, (end - y) // 36)
    for v in range(y, end, step):
        d.rectangle((0, v, w, min(end, v + step) - 1), mix(start, stop, (v - y) / (end - y)))


# Deep Ocean -----------------------------------------------------------------

_WHALE = """
..................23
..2...........22233322222
..122......2221111111111122
...1122..2211111111111111112
..21111221111111111111111111
.211...111111111111111101111
.11......1111111111111131110
...........01111111111100003
.............00111003333333
...............110.333333
..............110
.............10
"""

_SUB = """
.....000
.....3
...03330
.0333333330
00331330110
.0444444440
...000000
"""


def _ocean(d: Draw, s: Scene, rng: Random) -> None:
    w, h, u = s.width, s.height, _unit(s)
    sun, surface, blue, deep, ridge, reef, coral, tip, kelp = _tones(
        s,
        "....###.#",
        "dbfffa 47e3e0 0868a3 0a1446 133a6b 090e35 ff5d83 ffd5a4 14bba6",
        "fff6bf ff968c 58449a 170e48 391869 120b31 ff437e ffd989 24ccb6",
        "90fdff 1768a6 10285e 050622 131847 040518 f34aab ffbe90 34c9cf",
    )
    # Bands of light refract through the shallows and die out in the trench.
    for y in range(h):
        water = (
            mix(surface, blue, min(1, y * 2 / h))
            if y < h // 2
            else mix(blue, deep, (2 * y - h) / h)
        )
        d.line((0, y, w, y), water)
        if y * 4 < h * 3:
            for x in range(0, w + h, 29 * u):
                for a, b in ((0, 3), (4, 5), (19, 25)):
                    left = x + a * u - y // 2
                    ray = mix(water, sun, (3 * h - 4 * y) / (14 * h)) if not s.overcast else water
                    d.line((left, y, left + (b - a) * u + y // 9, y), ray)
    for _ in range(w // 2):
        x, y = rng.randrange(w), rng.randrange(max(1, h // 10))
        d.line((x, y, x + rng.randrange(5 * u), y), rng.choice((sun, surface)))
    for layer, colour in enumerate((ridge, reef)):
        for x in range(-5 * u, w + 6 * u, 4 * u):
            y = h - rng.randrange(2 * u, (10 - 4 * layer) * u)
            d.ellipse((x - 6 * u, y, x + 6 * u, h + 10 * u), colour)
            if layer:
                for j in range(3):
                    a = x + j * u
                    b = y - rng.randrange(1, 4 * u)
                    c = rng.choice((coral, kelp, reef))
                    d.line((a, y + u, a, b), c, width=u)
                    d.line((a, b + 2 * u, a + u, b + u, a + u, b), c)
                    d.point((a, b), tip)
    for _ in range(w // (3 * u)):
        x, y = rng.randrange(w), h - rng.randint(1, 2 * u)
        d.line((x, y, x + u, y), ridge)


def _drift(d: Draw, s: Scene, tick: int) -> None:
    w, h, u = s.width, s.height, _unit(s)
    colours = _tones(
        s,
        "###..",
        "081339 16275b 3387ae b0fcff f5903d",
        "250f46 371d61 9e69b7 ffd8d4 f58b49",
        "040c2c 182451 27659a 89f8ff f99c33",
    )
    # The whale and submersible travel at different depths.
    x = ((tick + 140) % 400) * (w + 32 * u) // 400 - 30 * u
    _stamp(d, x, h * 32 // 100 - 5 * u + _swell(tick, u, 96), u, colours, _WHALE)
    sub = _tones(s, "###..", "162044 72faff 256c9e ffc942 f97732")
    x = w - (tick + 150) % 480 * (w + 15 * u) // 480
    y = h * 69 // 100 - 3 * u + _swell(tick, u, 48)
    if not s.paper:
        d.polygon(
            [(x, y + 4 * u), (x - 10 * u, y + u), (x - 10 * u, y + 6 * u)],
            mix(colours[2], colours[3], 0.15),
        )
        d.polygon(
            [(x, y + 4 * u), (x - 5 * u, y + 3 * u), (x - 5 * u, y + 5 * u)],
            mix(colours[2], colours[3], 0.4),
        )
    _stamp(d, x, y, u, sub, _SUB)
    for i in range(3):
        t = (tick + i * 7) % 21
        d.point((x + 11 * u + t * u // 4, y + 4 * u - t * u // 5), colours[3])
    # Pulsing bells and independently trailing tentacles.
    for i in range(max(2, w // (32 * u))):
        t = tick + i * 19
        x = (
            w * 10 // 100
            + i * w // max(2, w // (32 * u))
            + (13 * u if i % 2 else 0)
            + _swell(t, 3 * u, 156)
        ) % w
        y = h * (44 if i % 2 else 53) // 100 + _swell(t, 3 * u, 56)
        r = (2 if i % 2 else 3) * u + _swell(t, u, 32)
        pink, light, fringe = _tones(s, "#.#", "f05cae ffe8f8 ffa4ea")
        for a in range(-2, 3):
            points = [
                (x + a * u + _swell(t - j * 5 + a, u, 32), y + j * u) for j in range(6 + abs(a) % 2)
            ]
            d.line(points, fringe if a % 2 else pink)
        d.ellipse((x - r, y - r, x + r, y + u), light)
        d.ellipse((x - r, y - r + u, x + r, y + u), pink)
        d.ellipse((x - r, y - u, x + r, y + u), fringe)
        d.line((x - r // 2, y - u, x, y - u), light)


# Orbital Station ------------------------------------------------------------

_TUG = """
....44
...01111
.201220110
3001222221
.201223110
...01111
....44
"""


def _orbit(d: Draw, s: Scene, rng: Random) -> None:
    w, h, u = s.width, s.height, _unit(s)
    space, stars, rim, halo, sea, land, cloud, lights = _tones(
        s,
        "#..#.#..",
        "060720 799bcf ecffed 35d8ff 1354ab 40adb5 c2f9ff fffcdb",
        "130b30 b076b3 fffac7 ff8c69 232359 474494 c18fc0 ffb254",
        "03031b 6878af ccffff 17a9fc 0c1748 152e65 3667a7 ffcb5d",
    )
    d.rectangle((0, 0, w, h), space)
    for _ in range(w * h // 180):
        x, y = rng.randrange(w), rng.randrange(h)
        if rng.randrange(12) == 0:
            d.line((x - u, y, x + u, y), stars)
            d.line((x, y - u, x, y + u), stars)
        d.point((x, y), rng.choice((stars, rim)))
    # A broad curved horizon, with broken cloud lanes and clusters of city lights.
    for x in range(w):
        y = h * 3 // 5 + (x - w * 2 // 5) ** 2 * h // (w * w)
        d.line((x, y - 3 * u, x, y), mix(space, halo, 0.36) if not s.paper else space)
        d.line((x, y - u, x, y + u), halo)
        d.line((x, y, x, y + u // 2), rim)
        d.line((x, y + u + 1, x, h), sea)
        for j in range(y + u + 1, h):
            depth = j - y
            bend = (x + 2 * depth) // u
            a = _swell(bend, 4 * u, 50) + _swell(bend, 2 * u, 14)
            if (depth + a) % (19 * u) < 8 * u:
                if not s.paper or depth % 3:
                    d.point((x, j), land)
                if s.phase != "day" and rng.randrange(22) == 0:
                    d.point((x, j), lights)
            if (depth * 2 + _swell(bend, 3 * u, 36)) % (13 * u) < rng.randrange(4 * u):
                d.point((x, j), cloud)


def _station(d: Draw, s: Scene, tick: int) -> None:
    w, h, u = s.width, s.height, _unit(s)
    x, y = w * 52 // 100, h * 36 // 100 + _swell(tick, u, 116)
    palette = _tones(s, "#....##", "182042 839cbe f7ffff 4af1ff ff8a33 264086 4068cc")
    dark, metal, lit, ice, copper, cell, edge = palette
    length = min(w // 2 - 2 * u, 25 * u)
    d.rectangle((x - length, y - u, x + length, y + u), metal)
    d.line((x - length, y - u, x + length, y - u), lit)
    d.line((x - length, y + u, x + length, y + u), dark)
    for side in (-1, 1):
        for offset in (11, 19):
            a = x + offset * u * side
            if abs(a - x) + 3 * u > length:
                continue
            for sign in (-1, 1):
                b = y + sign * 6 * u
                d.rectangle((a - 3 * u, b - 4 * u, a + 3 * u, b + 4 * u), cell, copper)
                for j in (-2, 0, 2):
                    d.line((a - 3 * u, b + j * u, a + 3 * u, b + j * u), edge)
                d.line((a, b - 4 * u, a, b + 4 * u), metal)
                d.line((a - 3 * u, b - 4 * u, a + 3 * u, b - 4 * u), lit)
        d.point((x + length * side, y), ice if tick % 16 < 8 else copper)
    _stamp(
        d,
        x - 7 * u,
        y - 7 * u,
        u,
        palette,
        """
        ......2
        .....22211
        ......100
        .....22221
        .....23310
        ..22212221222
        .2122122212212
        221221333122122
        110110111011011
        .....22221
        .....14410
        ......110
        ......101
        .....22221
    """,
    )
    # Service craft crosses between camera and Earth, two small thrusters pulse.
    a = (tick + 40) % 184 * (w + 11 * u) // 184 - 10 * u
    b = h * 71 // 100 + _swell(tick, u * 2, 112)
    _stamp(d, a, b, u, palette, _TUG)
    d.line((a - u * (tick % 3 + 1), b + 3 * u, a, b + 3 * u), ice)


# Midnight Market ------------------------------------------------------------


def _market(d: Draw, s: Scene, rng: Random) -> None:
    w, h, u = s.width, s.height, _unit(s)
    palette = _tones(
        s,
        "##..#...#",
        "1a1737 503150 ff9d45 ffe799 d93455 52edf0 ff6371 ffe1bb 155e78",
        "1c103b 673064 ff8248 ffe788 db2252 49ead8 ff6071 ffcc93 104969",
        "0c0b29 351f51 f86b30 ffe57d c91253 27e8dd fb4264 ffcb80 0b536b",
    )
    dark, wall, amber, gold, red, mint, pink, cream, teal = palette
    base = h - 7 * u
    # Layered roofs of the old town with a pagoda at the end of the street.
    for x in range(0, w + 6 * u, 6 * u):
        y = base - rng.randint(6 * u, max(8 * u, h // 3))
        d.rectangle((x - 4 * u, y, x + 4 * u, base), s.paint.wall)
        d.polygon(
            [(x - 5 * u, y), (x - 2 * u, y - 2 * u), (x + u, y - 2 * u), (x + 4 * u, y)], wall
        )
        for i in range(-2, 3, 2):
            d.line((x + i * u, y + u, x + i * u, y + 2 * u), amber)
    x = w // 2
    top = h // 3
    d.line((x, h // 6, x, base), dark)
    for i in range(3):
        r = (3 + 2 * i) * u
        y = min(base, top + i * 4 * u)
        d.rectangle((x - r + u, y, x + r - u, base), wall)
        for a in range(x - r + 2 * u, x + r - u, 2 * u):
            d.line((a, y + u, a, y + 2 * u), gold)
        d.polygon(
            [
                (x - r - u, y - u),
                (x - r, y),
                (x, y - 3 * u),
                (x + r, y),
                (x + r + u, y - u),
                (x + r, y + u),
                (x - r, y + u),
            ],
            dark,
        )
        d.line((x - r, y + u, x + r, y + u), red)
    d.rectangle((0, base, w, h), WHITE if s.paper else dark)
    for _ in range(w // 10 if s.paper else w):
        x, y = rng.randrange(w), rng.randrange(base, h)
        d.line((x, y, x + rng.randrange(5 * u), y), rng.choice((wall, wall, teal)))
    # Shelves, bowls and scalloped awnings.
    for x in range(w // 2 % (21 * u) - 21 * u, w, 21 * u):
        left = x + 4 * u
        y = base - 9 * u
        d.rectangle((left, y, left + 13 * u, base), dark)
        d.rectangle((left + u, y, left + 12 * u, base - 3 * u), amber)
        d.rectangle((left + 2 * u, y, left + 11 * u, base - 5 * u), gold)
        for i in (2, 5, 8, 11):
            a = left + i * u
            d.rectangle((a - u, base - 4 * u, a + u, base - 3 * u), rng.choice((red, teal, wall)))
            d.line((a - u, base - 4 * u, a + u, base - 4 * u), cream)
        d.rectangle((left, base - 3 * u, left + 13 * u, base - 2 * u), wall)
        d.line((left, base - 3 * u, left + 13 * u, base - 3 * u), pink)
        stripe, lit = (teal, mint) if x // (21 * u) % 2 else (red, pink)
        for i in range(5):
            a = left - u + i * 3 * u
            d.rectangle((a, y - 2 * u, a + 3 * u - 1, y + u), stripe if i % 2 else lit)
            d.rectangle((a, y + u, a + 3 * u - 1, y + 2 * u - 1), dark if i % 2 else stripe)
        d.line((left - u, y - 2 * u, left + 14 * u, y - 2 * u), cream)
        for _ in range(9):
            a = left + rng.randrange(12 * u)
            b = base + rng.randrange(6 * u)
            d.line((a, b, a + 2 * u, b), rng.choice((wall, stripe, lit, amber)))
        d.line((left - 3 * u, base, left - 3 * u, y - 3 * u), dark, width=u)
        _stamp(
            d,
            left - 5 * u,
            y - u,
            u,
            palette,
            """
           .000.
           05550
           05050
           05550
           05050
           00000
        """,
        )


def _crowd(d: Draw, s: Scene, tick: int) -> None:
    w, h, u = s.width, s.height, _unit(s)
    colours = _tones(s, "###..#.", "0a0923 a31843 ff5846 fffd94 ff953e 159bba 50f9ee")
    # Hanging lamps on a sagging cable, alternating paper colours and light.
    for x in range(0, w + u, u):
        y = h // 9 + _swell(x, 3 * u, 2 * w)
        d.line((x, y, x + u, h // 9 + _swell(x + u, 3 * u, 2 * w)), colours[0])
    for i, x in enumerate(range(3 * u, w, 9 * u)):
        y = h // 9 + _swell(x, 3 * u, 2 * w)
        a = x + _swell(tick + i * 3, u, 60)
        d.line((x, y, a, y + 2 * u), colours[0])
        _stamp(
            d,
            a - 2 * u,
            y + u,
            u,
            colours,
            """
             .000.
             .242.
             24342
             24342
             .242.
             .000.
             ..4..
        """,
        )
    for i in range(max(4, w // (16 * u))):
        t = tick + i * 61
        stride = (tick * u // (7 + i % 2)) * (-1 if i % 2 else 1)
        x = (stride + (i * 2 + 1) * w // (2 * max(4, w // (16 * u)))) % (w + 7 * u) - 4 * u
        y = h - (11 if i % 2 else 9) * u
        coat = colours[5:7] if i % 3 else colours[1:3]
        _stamp(
            d,
            x,
            y,
            u,
            [colours[0], *coat, colours[4]],
            """
            .000.
            .003.
            .030.
            .222.
            01210
            01110
            .000.
        """,
        )
        stride = u if (t // 3) % 2 else 0
        d.rectangle((x + u - stride, y + 7 * u, x + 2 * u - stride - 1, y + 8 * u - 1), colours[0])
        d.rectangle(
            (x + 3 * u + stride, y + 7 * u, x + 4 * u + stride - 1, y + 8 * u - 1), colours[0]
        )


# Alpine Railway -------------------------------------------------------------

_ENGINE = """
.000000......000
..3333........1
..3434...22...1
..34341111111110
..33331001001004
.011111111111110
.3333333333333330
..010.010..00.00
...0...0
"""
_COACH = """
.1111111111111
000000000000000
033433433433430
034434434434430
033333333333330
022222222222220
..00.......00
"""


def _railway(d: Draw, s: Scene, rng: Random) -> None:
    w, h, u = s.width, s.height, _unit(s)
    peaks = _tones(
        s,
        "...##",
        "fffafa bae6ff 95cdec 4576ad 274779",
        "fff7d0 ffc891 d998b4 76568e 463d73",
        "e1fbff 96bde9 627cba 3c4185 241e50",
    )
    snow, ice, _, _, rock = peaks
    pine, tip, timber, lamp, bridge, trim = _tones(
        s,
        "#.###.",
        "153958 427492 603944 ffdb75 292a47 62607c",
        "231e45 71517f 502346 fff096 211c39 8f5374",
        "0c1030 435589 301c42 ffbb47 100d29 5d4d78",
    )
    for x in range(-h // 3, w + h // 3, h // 3):
        alpine._peak(d, s, x, rng.randint(h // 4, h // 3), h // 2, colours=peaks)
    alpine._peak(d, s, w * 42 // 100, h // 12, h * 2 // 3, colours=peaks)
    base = h * 56 // 100
    d.rectangle((0, base, w, h), ice)
    for x in range(0, w, u):
        y = base + rng.randrange(3 * u)
        alpine._fir(d, x, y, rng.randint(2 * u, 5 * u), pine, tip=tip)
    for x in range(3 * u, w, 10 * u):
        y = base + rng.randint(2 * u, 4 * u)
        d.rectangle((x - 3 * u, y - 4 * u, x + 3 * u, y), timber)
        d.polygon([(x - 4 * u, y - 3 * u), (x, y - 7 * u), (x + 4 * u, y - 3 * u)], timber)
        d.line((x - 4 * u, y - 4 * u, x, y - 8 * u, x + 4 * u, y - 4 * u), snow)
        for i in range(-2, 3, 2):
            d.line(
                (x + i * u, y - 3 * u, x + i * u, y - 2 * u),
                lamp if not s.paper else WHITE,
                width=u,
            )
        alpine._fir(d, x + 4 * u, y + u, rng.randint(6 * u, 11 * u), pine, tip=snow)
    for j in range(base + 5 * u, h - 6 * u, 4 * u):
        for a in range(rng.randrange(4 * u), w, 3 * u):
            alpine._fir(d, a, j, rng.randint(3 * u, 9 * u), pine, tip=snow)
    # Deep masonry arches reveal the valley below.
    y = h - 6 * u
    d.rectangle((0, y, w, h), bridge)
    for x in range(6 * u, w + 6 * u, 12 * u):
        d.ellipse((x - 4 * u, y + 2 * u, x + 4 * u, y + 12 * u), trim)
        d.ellipse((x - 4 * u, y + 3 * u, x + 4 * u, y + 12 * u), rock if not s.paper else WHITE)
        d.line((x + 5 * u, y + 2 * u, x + 5 * u, h), trim, width=u)
    d.line((0, y, w, y), snow, width=u)


def _train(d: Draw, s: Scene, tick: int) -> None:
    w, h, u = s.width, s.height, _unit(s)
    palette = _tones(s, "##.#..", "0e1028 324568 ff9f36 cd243f fff68f fcfbfe")
    x = (tick + 54) % 192 * (w + 69 * u) // 192 - 17 * u
    y = h - 15 * u
    for i in range(3):
        _stamp(d, x - (i + 1) * 16 * u, y + 2 * u, u, palette, _COACH)
    _stamp(d, x, y, u, palette, _ENGINE)
    d.line((x + 3 * u, y + (7 + tick % 2) * u, x + 8 * u, y + (7 + tick % 2) * u), palette[2])
    for i in range(7):
        age = (tick + i * 5) % 35
        a = x + 14 * u - age * u // 2
        b = y - u - age * u // 5 + _swell(age, u, 32)
        r = u + age * u // 16
        d.ellipse((a - r, b - r, a + r, b + r), palette[5], INK if s.paper else None)
    for edge in (0, w - 1):
        alpine._fir(d, edge, h, 14 * u, palette[0], tip=palette[5])


# Tropical Island -------------------------------------------------------------


def _island(d: Draw, s: Scene, rng: Random) -> None:
    w, h, u = s.width, s.height, _unit(s)
    far, near, lit, skyward, lagoon, foam, shallows = _tones(
        s,
        ".##...#",
        "5c9db3 147676 3cb883 1168ab 1bdec9 fffcd8 83f7dc",
        "c35788 422454 964871 483371 dd6989 fff89e fd9b75",
        "3e448a 171846 24639c 0b1746 145994 c5f2ff 1381ab",
    )
    base = h * 55 // 100
    for i in range(max(3, w // (21 * u))):
        x = (i * 19 * u + w // 6) % w
        n = rng.randint(3 * u, 8 * u)
        d.polygon(
            [
                (x - n * 2, base),
                (x - n // 2, base - n // 2),
                (x, base - n),
                (x + n, base - n // 3),
                (x + 2 * n, base),
            ],
            far,
            INK if s.paper else None,
        )
    for x in (w // 8, w * 9 // 10):
        d.ellipse((x - 9 * u, base - 3 * u, x + 9 * u, base + 3 * u), near)
        for _ in range(10):
            a = x + rng.randint(-6 * u, 6 * u)
            b = base - rng.randint(u, 4 * u)
            d.ellipse((a - 2 * u, b, a + 2 * u, base), near)
            d.line((a, b, a + u, b), lit)
    _wash(d, w, base, h, skyward, lagoon)
    for _ in range(w // u):
        a, b = rng.randrange(w), rng.randrange(base, h)
        length = rng.randint(1, max(1, (b - base) // 2))
        colour = (INK if s.paper else foam) if abs(a - w * 67 // 100) < 5 * u else shallows
        d.line((a, b, a + length, b), colour)


_PALM = """
........1111
..1111...0111
.110011..01101
10...011.010...1111
......01000..1110011
...111100001100...01
..1100000220001....0
.100..002022.001
.0...000.02...001
....00...0.....00
....0..........0
"""


def _sail(d: Draw, s: Scene, tick: int) -> None:
    w, h, u = s.width, s.height, _unit(s)
    palette = _tones(
        s,
        "##.#..#..",
        "06343b 3cae51 9d522f 502b30 f7cc76 fff1bf ff4638 fffefe affff9",
        "151439 5d395d b64441 381838 dc7444 ffb96d fa3047 ffffb5 ffc878",
        "090c28 1a5468 62334b 1c1838 2c4275 6b83ad f44a62 d5efff 39dfe5",
    )
    leaf, _, _, trunk, sand, gold, _, _, glint = palette
    for i in range(w // (4 * u)):
        a = (i * 43 * u + tick // 3) % w
        b = h * 6 // 10 + (i * 7 * u) % max(1, h // 3)
        if (tick + i * 9) % 30 < 14:
            d.line((a, b, a + u, b), glint if not s.paper else INK)
    # A lateen sail reflects in broken stripes just under its keel.
    x = (tick + 212) % 480 * (w + 16 * u) // 480 - 14 * u
    y = h * 71 // 100 + _swell(tick, u, 48)
    for i in range(3):
        a = x + (i + 2) * u + _swell(tick + i * 7, u, 24)
        d.line((a, y + (2 + i) * u, a + 5 * u, y + (2 + i) * u), glint if i % 2 else palette[6])
    _stamp(
        d,
        x,
        y - 10 * u,
        u,
        palette,
        """
        ......3666
        .....73
        ....7736
        ...777366
        ...777366
        ..77773666
        .7777736666
        .7777736666
        ......3
        633333333336
        .3333333333
    """,
    )
    base = h - 4 * u
    for side in (0, 1):
        x = (w - 1) if side else 0
        direction = -1 if side else 1
        r = (14 if side else 23) * u
        d.ellipse((x - r, base + u, x + r, h + 4 * u), glint)
        d.ellipse((x - r, base, x + r, h + 5 * u), gold)
        d.ellipse((x - r, base + 2 * u, x + r, h + 6 * u), INK if s.paper else sand)
        for j in range(1 if side or w < 46 * u else 2):
            a = x + direction * (6 + j * 10) * u
            n = min(h * 2 // 3, (15 if side else 17 - j * 6) * u)
            for b in range(n):
                shift = direction * (b * b * 5 * u) // (n * n)
                c = a + shift
                d.line((c - u, base - b, c + u // 2, base - b), trunk)
                if b % (3 * u) == 0:
                    d.point((c, base - b), gold)
            c = a + direction * 5 * u + _swell(tick + 12 * j, u, 72)
            _stamp(d, c - 9 * u, base - n - 6 * u, u, palette, _PALM)
            d.ellipse((a - 3 * u, base - u, a + 2 * u, base + u), leaf)


# Medieval Kingdom ------------------------------------------------------------


def _kingdom(d: Draw, s: Scene, rng: Random) -> None:
    w, h, u = s.width, s.height, _unit(s)
    far, woods, hill, grass, rock, river, shine = _tones(
        s,
        ".####..",
        "638eb5 2e5a79 193d5a 7dba5f 29305b 347eab b5ffe7",
        "bf638c 783779 311c56 c7546e 271345 8c4b97 ffce75",
        "392e7e 24205d 100f33 23617a 090929 1b3663 8abbe5",
    )
    wall, stone, shadow, roof, tile, window = _tones(
        s,
        ".####.",
        "fff5d6 c2ad9d 6b627c 283468 395eb0 ffcd5d",
        "ffdaaa ce827e 79447b 351643 a22057 fff78d",
        "84799e 585487 2e2761 120e30 453c8f ffeb7d",
    )
    base = h * 68 // 100
    x = w * 29 // 100
    for i in range(2):
        for a in range(-h // 2, w + h // 2, h // 5):
            n = rng.randint(h // 7, h // 3)
            d.polygon(
                [(a - h // 3, base), (a, base - n + i * 3 * u), (a + h // 3, base)],
                woods if i else far,
                INK if s.paper else None,
            )
    _wash(d, w, base, h, river, woods if not s.paper else WHITE)
    for _ in range(w // u):
        a, b = rng.randrange(w), rng.randrange(base, h)
        d.line((a, b, a + rng.randint(1, 4 * u), b), shine if not s.paper else INK)
    # Aqueduct arches, and tree-covered cliffs either side of the gorge.
    for a in range(0, w, 10 * u):
        for j in range(10 * u):
            depth = 5 * u - isqrt((5 * u) ** 2 - (5 * u - j) ** 2)
            d.line((a + j, base - 2 * u, a + j, base + depth), rock)
        d.line((a, base + 4 * u, a, base + 6 * u), rock, width=u)
    d.line((0, base - 2 * u, w, base - 2 * u), stone)
    for a in range(w):
        b = base - 2 * u + (a - x) ** 2 // (33 * u)
        c = base - 4 * u + (a - w) ** 2 // (10 * u)
        y = min(b, c)
        if y < h:
            d.line((a, y, a, h), hill if a // (2 * u) % 4 else rock)
            d.line((a, y, a, y + rng.randrange(2 * u)), grass)
            if a % (2 * u) == 0 and (a > x + 14 * u or a < x - 12 * u):
                alpine._fir(d, a, y + u, rng.randint(3 * u, 10 * u), hill, tip=grass)
    # Layered keep, flanking towers and gatehouse.
    y = base - 2 * u
    for offset, height, radius in ((0, 11, 4), (-6, 9, 2), (6, 9, 2), (-11, 6, 2), (11, 6, 2)):
        a = x + offset * u
        b = y - height * u
        r = radius * u
        d.rectangle((a - r, b, a + r, y + u), wall, shadow)
        d.rectangle((a, b, a + r, y + u), stone)
        d.rectangle((a + r - u, b, a + r, y + u), shadow)
        d.polygon([(a - r - u, b), (a, b - r - u), (a + r + u, b)], roof)
        d.polygon([(a - r, b - u), (a, b - r - u), (a + u, b - u)], tile)
        for i in range(b + u, y - u, 4 * u):
            d.line((a - u, i, a - u, i + u), shadow, width=u)
            d.line((a + u, i, a + u, i + u), window, width=u)
    d.rectangle((x - 9 * u, y - 4 * u, x + 9 * u, y + u), stone, shadow)
    for j in range(-9, 10, 2):
        a = x + j * u
        d.rectangle((a, y - 5 * u, a + u - 1, y - 4 * u), wall)
    d.ellipse((x - 2 * u, y - 3 * u, x + 2 * u, y + u), roof)
    d.rectangle((x - 2 * u, y - u, x + 2 * u, y + u), roof)
    # Switchbacks widen towards the viewer.
    for j in range(h - y - u):
        a = x + _swell(j, 4 * u, 12 * u)
        r = u + j // 6
        d.line((a - r, y + u + j, a + r, y + u + j), wall)
    d.line((x - 2 * u, y + u, x + 2 * u, y + u), window)


_DRAGON = """
...................1..2
...................1122
.................1.11131
...11......1.1.1111111111
..1..11..111111111122
.1.....1111111111222
.1.......011111220
1.........00222001
.........01....01
"""


def _dragon(d: Draw, s: Scene, tick: int) -> None:
    w, h, u = s.width, s.height, _unit(s)
    colours = _tones(s, "##..#.", "130d31 401b43 ed4c4d ffe877 992147 ffa437")
    x = (tick + 136) % 320 * (w + 30 * u) // 320 - 27 * u + w // 6
    if x > w:
        x -= w + 30 * u
    y = h // 4 + _swell(tick, 2 * u, 64)
    n = _swell(tick + 5, 5 * u, 32)
    for a in (8, 12):
        d.polygon(
            [
                (x + a * u, y + 5 * u),
                (x + (a - 2) * u, y - n),
                (x + (a - 9) * u, y - n - 2 * u),
                (x + (a - 7) * u, y - n // 2),
                (x + (a - 4) * u, y - n // 2),
                (x + (a - 3) * u, y + 4 * u),
            ],
            colours[4],
            colours[0],
        )
    _stamp(d, x, y, u, colours, _DRAGON)
    if tick % 240 < 22:
        length = min(tick % 240, 22 - tick % 240) * u
        a = x + 25 * u
        b = y + 3 * u
        d.polygon([(a, b), (a + length, b + u), (a + length + u, b + 5 * u)], colours[5])
        d.line((a, b, a + length, b + 3 * u), colours[3], width=1)
    a = w * 29 // 100
    b = h * 68 // 100 - 18 * u
    d.line((a, b, a, b - 3 * u), colours[0])
    d.polygon(
        [(a, b - 3 * u), (a + 6 * u, b - 3 * u + _swell(tick, u, 32)), (a, b - u)],
        colours[2] if not s.paper else INK,
    )


_LAYERS = {
    "ocean": (_ocean, _drift),
    "orbital": (_orbit, _station),
    "market": (_market, _crowd),
    "railway": (_railway, _train),
    "island": (_island, _sail),
    "kingdom": (_kingdom, _dragon),
}


def backdrop(s: Scene) -> Image.Image:
    image = Image.new("RGB", (s.width, s.height), WHITE)
    d = ImageDraw.Draw(image)
    rng = Random(s.seed)
    if s.district not in ("ocean", "orbital"):
        sky(d, s, rng)
    still, _ = _LAYERS[s.district]
    still(d, s, rng)
    return image


def motion(img: Image.Image, s: Scene, tick: int) -> None:
    _, move = _LAYERS[s.district]
    move(ImageDraw.Draw(img), s, tick)
