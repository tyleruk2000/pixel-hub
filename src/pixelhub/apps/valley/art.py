"""Three inhabited terraces around a mountain spring.

The water, terrain and buildings are shared across ticks. The small moving cast
represents the residents outdoors, with more walkers as each village grows.
"""

# ruff: noqa: PLR2004, S311  # Isometric pixel geometry and stable visual noise.
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from random import Random

from PIL import Image, ImageDraw

from pixelhub.apps.living_city.art import INK, WHITE, Scene, mix
from pixelhub.sdk import RGB

Trio = tuple[int, int, int]
Point = tuple[int, int]
Draw = ImageDraw.ImageDraw


def _colours(s: Scene, ink: str, day: str, twilight: str = "", night: str = "") -> list[RGB]:
    if s.paper:
        return [INK if c == "#" else WHITE for c in ink]
    colours = {"day": day, "twilight": twilight or day, "night": night or day}[s.phase]
    return [(int(c[:2], 16), int(c[2:4], 16), int(c[4:], 16)) for c in colours.split()]


@dataclass(frozen=True)
class _Land:
    x: int
    y: int
    radius: int
    height: int
    place: int

    def point(self, a: int, b: int) -> Point:
        """Across and down in local artwork units. The terrace spans 64 by 32."""
        return self.x + ((a * self.radius + 16) // 32), self.y + ((b * self.radius + 16) // 32)

    @property
    def unit(self) -> int:
        return max(1, (self.radius + 12) // 28)


def _places(s: Scene) -> tuple[_Land, _Land, _Land]:
    w, h = s.width, s.height
    if w < h:
        radius = max(6, min(38 * w // 100, h // 4))
        centres = ((40, 79), (61, 51), (39, 22))
    else:
        radius = max(6, min(22 * w // 100, h * 46 // 100))
        centres = ((23, 67), (77, 65), (50, 31))
    cove, orchard, ridge = (
        _Land(w * x // 100, h * y // 100, radius, (3, 4, 8)[i] * radius // 32, i)
        for i, (x, y) in enumerate(centres)
    )
    return cove, orchard, ridge


def _water(d: Draw, s: Scene, rng: Random) -> None:
    w, h = s.width, s.height
    far, deep, ripple, shine, cloud = _colours(
        s,
        "..#.#",
        "63d5db 135783 238eaa a6f8ec 4da7be",
        "ffac77 392256 853f78 ffd487 eb7e79",
        "162457 040e2d 0c3455 50cddc 213e75",
    )
    if s.overcast and not s.paper:
        far = mix(far, deep, 0.46)
    for y in range(h):
        d.line((0, y, w, y), mix(far, deep, min(1, ((y * 32 // h) / 30))))
    # Bands of gently disturbed water frame open channels.
    u = max(1, min(w // 80, h // 50))
    for _ in range(w * h // (30 * u * u)):
        a, b = rng.randrange(w), rng.randrange(h)
        c = rng.choice((ripple, ripple, cloud, shine))
        if s.paper and rng.randrange(3):
            continue
        if not s.paper:
            c = mix(mix(far, deep, b / h), c, 0.56)
        d.line((a, b, a + rng.randint(1, 4 * u), b), c)
        if rng.randrange(5) == 0:
            d.line((a - u, b + u, a + u, b + u), c)


def _grass(s: Scene) -> list[RGB]:
    # Sunlit ground, shaded grass, leaf highlight, crown, trunk, flowers.
    day = {
        "spring": "96ce57 549c56 ffcdce fa7297 394258 fff2ab",
        "summer": "99cd44 4c9c49 a8ed52 279346 144944 fff08a",
        "autumn": "deb747 ad732f ffc750 e6532c 703143 fff8c6",
        "winter": "e6ffff 9dc9de ffffff 49869a 223650 df694b",
    }[s.season]
    colours = _colours(s, ".#.##.", day)
    if s.paper:
        return colours
    shadow = (12, 21, 65) if s.phase == "night" else (116, 35, 82)
    factor = {"day": 0, "twilight": 0.35, "night": 0.69}[s.phase]
    return [mix(c, shadow, factor) for c in colours]


_COAST = (
    (-32, 0),
    (-29, -2),
    (-29, -3),
    (-20, -7),
    (-17, -7),
    (-14, -10),
    (-7, -13),
    (0, -16),
    (10, -11),
    (14, -11),
    (22, -6),
    (26, -5),
    (32, -1),
    (32, 1),
    (25, 5),
    (20, 5),
    (17, 8),
    (3, 15),
    (-2, 15),
    (-7, 12),
    (-13, 11),
    (-17, 8),
    (-23, 7),
    (-23, 5),
    (-32, 1),
)


def _terrace(d: Draw, s: Scene, site: _Land, rng: Random) -> None:
    grass, shade, _, _, _, flower = _grass(s)
    edge, light, soil, rock, shadow, surf = _colours(
        s,
        "##.##.",
        "31754d ffd274 ab6548 763c48 114158 c9fff1",
        "893657 ef965d 8b4051 462849 32173b ffbd94",
        "1b3056 92516d 522f59 201d47 060e2b 3286a6",
    )
    outline = [site.point(x, y) for x, y in _COAST]
    u = site.unit
    for depth, tint in (
        (site.height + 3 * u, shadow),
        (site.height + u, surf),
        (site.height, rock),
        (site.height * 2 // 3, soil),
        (u, light),
        (0, grass),
    ):
        border = [(x, y + depth) for x, y in outline]
        d.polygon(border, tint, INK if s.paper else None)
    # Break up the cliff face with alternating strata.
    front = outline[13:]
    for (x, y), (a, b) in pairwise(front):
        if x <= a:
            continue
        for i in range(a, x):
            j = b + (i - a) * (y - b) // (x - a)
            if (i // u) % 5 < 2 and site.height > 2 * u:
                d.line((i, j + 2 * u, i, j + site.height), rock if (i // u) % 5 == 1 else soil)
            d.line((i, j, i, j + u - 1), edge if i > site.x else shade)
    for _ in range(site.radius * 2):
        x, y = rng.randint(-13, 13), rng.randint(-13, 13)
        a, b = site.point(x - y, (x + y) // 2)
        d.line((a, b, a + rng.randrange(u), b), rng.choice((shade, shade, flower, grass)))
    # Footpaths follow the two 2:1 axes.
    for side in (-1, 1):
        a, b = site.point(-13, side * 7)
        x, y = site.point(13, -side * 7)
        for i in range(u + 1):
            d.line((a, b + i, x, y + i), light if i else shade)


def _bridge(d: Draw, s: Scene, first: Point, last: Point, u: int) -> None:
    dark, wood, rail = _colours(
        s, "#..", "643743 ca8248 f8c273", "462441 a65849 fbbb62", "0c1036 593257 9a6681"
    )
    x, y = first
    dx, dy = last[0] - x, last[1] - y
    n = max(abs(dx), abs(dy), 1)
    # A low rail with pilings, and individual cross-planks.
    for j in range(n + 1):
        a = x + j * dx // n
        b = y + j * dy // n
        shift = 2 * u if dx >= 0 else -2 * u
        if abs(dx) >= abs(dy):
            points = (a - shift, b + 2 * u, a + shift, b - 2 * u)
        else:
            points = (a - 3 * u, b + shift // 2, a + 3 * u, b - shift // 2)
        for k in range(u):
            p, q, r, t = points
            d.line((p, q + u + k, r, t + u + k), dark)
            d.line((p, q + k, r, t + k), rail if j % (2 * u) == 0 else wood)
    for j in range(0, n + 1, 5 * u):
        a = x + j * dx // n
        b = y + j * dy // n
        for side in (-1, 1):
            p = a + side * (2 * u if abs(dx) >= abs(dy) else 3 * u)
            q = b - side * (2 * u if abs(dx) >= abs(dy) else u) * (1 if dx >= 0 else -1)
            d.line((p, q - 2 * u, p, q + u), dark, width=u)
            d.line((p, q - 2 * u, p + u - 1, q - 2 * u), rail)


def _landings(d: Draw, s: Scene) -> None:
    cove, orchard, ridge = _places(s)
    u = ridge.unit
    if s.width >= s.height:
        _bridge(d, s, ridge.point(-16, 8), cove.point(15, -7), u)
        _bridge(d, s, ridge.point(16, 8), orchard.point(-15, -7), u)
    else:
        _bridge(d, s, ridge.point(10, 10), orchard.point(-7, -13), u)
        _bridge(d, s, orchard.point(-7, 12), cove.point(8, -12), u)
    if cove.radius >= 20:
        _bridge(d, s, cove.point(12, 8), cove.point(27, 16), u)


def _crags(d: Draw, s: Scene, site: _Land) -> None:
    pale, sun, shale, dark = _colours(
        s,
        "..##",
        "fff9e3 a1aab7 646584 39395d",
        "fff0c3 df8e88 82476b 432956",
        "afeaff 606796 383667 171b49",
    )
    for a, b, r in ((9, -6, 9), (-8, -6, 10), (0, -6, 14)):
        peak = site.point(a, b - r)
        left = site.point(a - r, b)
        foot = site.point(a, b + r // 3)
        right = site.point(a + r, b)
        d.polygon((left, peak, right, foot), sun, dark)
        d.polygon((peak, right, foot), shale)
        d.polygon((peak, site.point(a + 3, b - r // 3), foot), dark)
        d.polygon(
            (
                peak,
                site.point(a - r // 2, b - r // 2),
                site.point(a - 2, b - r // 2 - 1),
                site.point(a, b - r // 3),
                site.point(a + 1, b - r // 2 - 1),
                site.point(a + r // 2, b - r // 2),
            ),
            pale,
            dark if s.paper else None,
        )


def _fields(d: Draw, s: Scene, site: _Land) -> None:
    soil, seed, grain = _colours(
        s, "#..", "884334 fbbc31 fff289", "713346 f49440 ffd083", "48284a a05451 c38768"
    )
    for a, b in ((-14, -1), (-4, 6), (14, 1)):
        patch = [site.point(a + i, b + j) for i, j in ((-10, 0), (0, -5), (10, 0), (0, 5))]
        d.polygon(patch, soil)
        for i in range(0, 10, 2):
            d.line([site.point(a - 10 + i, b + i // 2), site.point(a + i, b - 5 + i // 2)], seed)
            for j in range(1, 10, 3):
                x, y = site.point(a - 10 + i + j, b + (i - j) // 2)
                d.line((x, y - site.unit, x, y), WHITE if s.season == "winter" else grain)


def _tree(d: Draw, s: Scene, site: _Land, pos: Point, size: int) -> None:
    _, shade, light, leaf, bark, _ = _grass(s)
    x, y = pos
    r = max(1, size // 3)
    d.ellipse((x - r, y - r // 2, x + r + 1, y), shade)
    d.line((x, y, x, y - size), bark, width=max(1, r // 2))
    if site.place == 2:
        if not s.paper:
            light, leaf = mix(light, (20, 141, 107), 0.4), mix(leaf, (5, 46, 58), 0.5)
        for i in range(3):
            a = y - size + i * r // 2
            b = a + r + r // 2
            span = max(1, r * (2 + i) // 4)
            d.polygon([(x, a), (x + span, b), (x, b + r // 3), (x - span, b)], bark)
            d.polygon([(x, a), (x - span, b), (x, b)], leaf)
            d.line((x, a, x - span, b - 1), light)
    else:
        y -= r * 2
        d.ellipse((x - r, y - r, x + r, y + r), bark)
        d.ellipse((x - r, y - r, x + r // 2, y + r // 2), leaf)
        d.line((x - r + 1, y - r // 2, x, y - r + 1), light)
        if r > 2:
            for a, b in ((-1, -1), (0, 0), (1, -1)):
                d.line(
                    (
                        x + a * r // 2,
                        y + b * r // 2,
                        x + a * r // 2 + site.unit - 1,
                        y + b * r // 2,
                    ),
                    light if a or site.place != 1 else INK if s.paper else (255, 70, 48),
                )


def _house(d: Draw, s: Scene, site: _Land, pos: Point, index: int, *, occupied: bool) -> None:
    wall, side, dark, tile, lip, glass, light = _colours(
        s,
        ".####..",
        "fff0bd d29168 663645 e34738 ff9253 27435a fff494",
        "ffca89 ae5c59 58203d c6333e fe8044 442448 ffff91",
        "96719b 503a6a 1c193a 8c264f c74550 1c2148 ffc643",
    )
    if (index + site.place) % 3 == 1 and not s.paper:
        tile, lip = mix(tile, (8, 103, 149), 0.85), mix(lip, (107, 200, 210), 0.77)
    if s.season == "winter" and not s.paper:
        lip = mix(wall, (219, 250, 255), 0.78)
    x, y = pos
    u = site.unit
    r = max(2, site.radius * 5 // 32)
    n = r + u if index % 4 == 0 else r
    # A gable facing south-west and a longer east-facing eave.
    d.polygon(
        [
            (x - r, y - r // 2),
            (x - r, y - n),
            (x - r // 2, y - n - r // 2),
            (x, y - n + r // 2),
            (x, y),
        ],
        wall,
        dark,
    )
    d.polygon([(x, y), (x, y - n + r // 2), (x + r, y - n), (x + r, y - r // 2)], side, dark)
    d.polygon(
        [
            (x - r // 2, y - n - r // 2),
            (x + r // 2, y - n - r),
            (x + r + u, y - n),
            (x, y - n + r // 2),
        ],
        tile,
        dark,
    )
    for j in range(u):
        b = y - n + j
        d.line((x - r - u, b, x - r // 2, b - r // 2, x, b + r // 2), lip)
        d.line((x - r // 2, b - r // 2, x + r // 2, b - r), lip)
    if r >= 7:
        for j in range(2 * u, r, 2 * u):
            a = x - r // 2 + j // 2
            b = y - n - r // 2 + j
            d.line((a, b, a + r, b - r // 2), mix(tile, lip, 0.35) if not s.paper else tile)
        d.line((x + 3 * u, y - n // 2 - u, x + 3 * u, y - n // 2), glass, width=u)
    d.line((x - r // 2, y - r // 3, x - r // 2, y - n // 2), dark, width=u)
    d.rectangle(
        (x + u, y - n // 2, x + 2 * u - 1, y - n // 2 + u - 1),
        light if occupied and s.phase != "day" else glass,
    )
    d.line((x + u, y - n - r // 2, x + u, y - n - r), dark, width=u)


def _lighthouse(d: Draw, s: Scene, site: _Land, tick: int) -> None:
    x, y = site.point(-18, 1)
    u = site.unit
    brick, lit, wall, dark, light = _colours(
        s,
        "#..#.",
        "ec4932 ffa275 fff6dc 433551 fffbad",
        "da3140 ff9e64 ffdcb3 422444 fffd9c",
        "982b51 ec5363 aeb0d6 1e1c44 ffeb76",
    )
    if site.radius < 20:
        d.rectangle((x - 1, y - 8, x + 1, y), wall)
        d.rectangle((x - 1, y - 5, x + 1, y - 4), brick)
        d.line((x - 2, y - 7, x + 2, y - 7), dark)
        d.rectangle((x - 1, y - 9, x + 1, y - 8), light)
        d.polygon([(x - 2, y - 10), (x, y - 11), (x + 2, y - 10)], brick)
        return
    for i in range(3):
        r = (4 - i) * u
        a = y - 4 * u
        d.polygon(
            [(x - r, y), (x - r + u, a), (x + r - u, a), (x + r, y)],
            brick if i == 1 else wall,
            dark,
        )
        d.line((x - r + u, y - u, x - r + u, a), lit if i == 1 else wall)
        y = a
    d.rectangle((x - 3 * u, y - 4 * u, x + 3 * u, y), dark)
    d.rectangle((x - 2 * u, y - 3 * u, x + 2 * u, y - u), light)
    d.polygon([(x - 4 * u, y - 4 * u), (x, y - 7 * u), (x + 4 * u, y - 4 * u)], brick, dark)
    d.rectangle((x - u, y + 9 * u, x + u, y + 12 * u), dark)
    d.line((x - 4 * u, y, x + 4 * u, y), dark, width=u)
    d.point((x, y + 5 * u), dark)
    a = x + (tick % 24 - 12) * u // 6
    d.line((a, y - 3 * u, a, y - u), wall if not s.paper else INK, width=u)


def _mill(d: Draw, s: Scene, site: _Land, tick: int) -> None:
    x, y = site.point(15, 0)
    u = site.unit
    wall, dark, red, sail = _colours(
        s,
        ".##.",
        "fee197 603145 f04833 ffffe5",
        "ffc487 55234a de3440 fff7be",
        "947394 15183a b03859 e3e6fd",
    )
    if site.radius < 20:
        d.rectangle((x - 2, y - 5, x + 2, y), wall)
        d.polygon([(x - 3, y - 5), (x, y - 8), (x + 3, y - 5)], red)
        y -= 4
        a, b = ((4, 0), (4, 2), (3, 3), (2, 4))[(tick // 3) % 4]
        for _ in range(4):
            d.line((x, y, x + a, y + b), sail if not s.paper else dark)
            a, b = -b, a
        d.point((x, y), red)
        return
    d.polygon(
        [(x - 5 * u, y), (x - 3 * u, y - 10 * u), (x + 3 * u, y - 10 * u), (x + 5 * u, y)],
        wall,
        dark,
    )
    d.polygon([(x - 5 * u, y - 10 * u), (x, y - 14 * u), (x + 5 * u, y - 10 * u)], red, dark)
    d.rectangle((x - u, y - 3 * u, x + u, y), dark)
    y -= 8 * u
    # One quadrant of a 32-position wheel. Rotate the four spars together.
    a, b = ((9, 0), (9, 2), (8, 3), (7, 5), (6, 6), (5, 7), (3, 8), (2, 9))[(tick // 3 + 2) % 8]
    for _ in range(4):
        d.line((x, y, x + a * u, y + b * u), dark)
        d.polygon(
            [
                (x + a * u // 3, y + b * u // 3),
                (x + a * u, y + b * u),
                (x + a * u - b * u // 4, y + b * u + a * u // 4),
                (x + a * u // 3 - b * u // 4, y + b * u // 3 + a * u // 4),
            ],
            sail,
            dark if s.paper else None,
        )
        a, b = -b, a
    d.rectangle((x - u, y - u, x + u, y + u), red)


# Lots are occupied in order. A cottage replaces any trees on its own lot.
_LOTS = (
    ((-6, -3), (8, 3), (6, -6), (-7, 7), (19, 0), (0, -11), (0, 10), (16, -4)),
    ((-7, -4), (-18, 1), (1, -9), (-6, 7), (11, -5), (-14, 5), (3, 10), (-17, -5)),
    ((-15, 1), (14, 1), (-6, 5), (7, 5), (-19, -4), (18, -4), (22, 3), (-22, 3)),
)


def _settle(d: Draw, s: Scene, site: _Land, counts: Trio) -> None:
    houses, trees, residents = counts
    rng = Random(s.seed + site.place)
    lots = _LOTS[site.place]
    if site.place == 2:
        _crags(d, s, site)
    if site.place == 1:
        _fields(d, s, site)
    occupied = sorted(enumerate(lots), key=lambda item: item[1][1])
    for j, (a, b) in occupied:
        pos = site.point(a, b)
        if j < houses:
            _house(d, s, site, pos, j, occupied=bool(residents))
        elif (j * 31 + site.place * 7) % 100 < trees:
            _tree(d, s, site, pos, site.radius * rng.randint(9, 14) // 32)
    edges = (
        (-24, -2),
        (23, -1),
        (-13, -7),
        (15, -6),
        (-15, 7),
        (22, 3),
        (-22, 3),
        (7, 11),
        (-7, 11),
    )
    for j, (a, b) in enumerate(edges):
        if j * 10 >= trees or any(abs(x - a) + 2 * abs(y - b) < 6 for x, y in lots[:houses]):
            continue
        _tree(d, s, site, site.point(a, b), site.radius * rng.randint(7, 12) // 32)


@lru_cache(maxsize=6)
def _landscape(s: Scene, houses: Trio, trees: Trio, people: Trio) -> Image.Image:
    image = Image.new("RGB", (s.width, s.height))
    d = ImageDraw.Draw(image)
    rng = Random(s.seed)
    _water(d, s, rng)
    cove, orchard, ridge = _places(s)
    for site in (ridge, orchard, cove):
        _terrace(d, s, site, rng)
        i = site.place
        _settle(d, s, site, (houses[i], trees[i], people[i]))
    _landings(d, s)
    return image


def _spring(d: Draw, s: Scene, site: _Land, tick: int) -> None:
    x, y = site.point(0, 15)
    u = site.unit
    clear, splash, blue = _colours(
        s, "#.#", "29cfed ffffe5 166491", "949eef fff8bc 613d95", "218ecd a6f5ff 0c487b"
    )
    pts = [site.point(a, b) for a, b in ((0, -1), (3, 5), (0, 8), (0, 15))]
    width = 2 * u if site.radius >= 20 else 1
    for j in range(-width, width + 1):
        c = blue if j == width else clear
        d.line([(a + j, b) for a, b in pts], c)
        d.line((x + j, y, x + j, y + site.height), c)
    for i in range(4):
        b = y + (tick + i * 3) % max(1, site.height)
        a = x + (i - 2) * u
        d.line((a, b, a, b + u), splash)
    b = y + site.height
    r = (4 + tick // 4 % 3) * u if site.radius >= 20 else 2
    d.ellipse((x - r, b - u, x + r, b + 2 * u), clear, splash)


def _skiff(d: Draw, s: Scene, site: _Land, tick: int) -> None:
    u = site.unit
    dark, hull, sail, foam = _colours(
        s,
        "##..",
        "3a2444 c44f23 fff0b5 d9fff9",
        "321840 c84738 ffd47b ffffba",
        "100d2b a03d43 b1d6ff 6cebfa",
    )
    t = tick % 320
    x, y = site.point(-17 + min(t, 320 - t) * 38 // 160, 20)
    y = min(y + u * (tick // 7 % 2), s.height - 1 - u)
    if site.radius < 20:
        d.line((x - 3, y - 1, x + 3, y - 1), hull)
        d.line((x - 2, y, x + 2, y), dark)
        d.polygon([(x, y - 6), (x, y - 2), (x - 3, y - 2)], sail)
        return
    d.line((x - 7 * u, y + u, x + 6 * u, y + u), foam)
    d.polygon(
        [(x - 6 * u, y - 2 * u), (x + 6 * u, y - 2 * u), (x + 3 * u, y), (x - 4 * u, y)], hull, dark
    )
    d.polygon(
        [(x, y - 3 * u), (x, y - 9 * u), (x - 5 * u, y - 3 * u)], sail, dark if s.paper else None
    )
    d.line((x, y - 10 * u, x, y - 2 * u), dark)
    d.polygon([(x + u, y - 8 * u), (x + 4 * u, y - 3 * u), (x + u, y - 3 * u)], hull)


def _walkers(d: Draw, s: Scene, site: _Land, n: int, tick: int) -> None:
    u = site.unit
    shades = _colours(s, "#.#.#..", "301832 ffce8e f94651 43dfef 6b3bb0 fff387 fffff8")
    count = min(n, 2 if site.radius < 20 else 5)
    for i in range(count):
        t = (tick // (3 + i % 2) + 80 * i // count) % 80
        a = min(t, 80 - t) - 20
        x, y = site.point(a, (abs(a) // 2 if i % 2 == 0 else a // 2) + 1)
        colour = shades[2 + (i + site.place) % 4]
        if site.radius < 20:
            d.line((x, y - 2, x, y), shades[0])
            d.point((x, y - 1), colour)
            d.point((x, y - 2), shades[1])
            continue
        step = u if (tick // 2 + i) % 2 else 0
        d.ellipse((x - 2 * u, y - u // 2, x + 2 * u, y + u), shades[0])
        for j in range(u):
            d.line((x - u + j, y - 2 * u, x - u - step + j, y), shades[0])
            d.line((x + u - j, y - 2 * u, x + step - j, y), shades[0])
        d.rectangle((x - u, y - 4 * u, x + u, y - 2 * u), colour, INK if s.paper else None)
        d.rectangle((x - u, y - 6 * u, x + u, y - 4 * u), shades[0])
        dx = -u if t > 40 else u
        d.rectangle((x + min(0, dx), y - 5 * u, x + max(0, dx), y - 4 * u), shades[1])
        d.line(
            (x - u, y - 6 * u, x + u + dx, y - 6 * u), shades[5] if i % 2 else shades[0], width=u
        )


def _wildlife(d: Draw, s: Scene, animals: Trio, tick: int) -> None:
    _, orchard, ridge = _places(s)
    u = ridge.unit
    rabbits, foxes, birds = animals
    dark, cream, russet = _colours(s, "#.#", "341939 fff4d9 eb5722")
    for i in range(min((rabbits + 5) // 6, 1 if ridge.radius < 20 else 3)):
        t = tick + i * 41
        x, y = orchard.point(-10 + min(t % 80, 80 - t % 80) // 2, 9)
        if s.phase != "night":
            y -= u if t % 24 < 4 else 0
            d.line((x - u, y, x - u, y - 4 * u), cream, width=u)
            d.line((x + u, y - u, x + u, y - 3 * u), cream, width=u)
        d.ellipse((x - 2 * u, y - 2 * u, x + u, y + u), cream, dark if s.paper else None)
        d.line((x - u, y - u, x - 1, y - u), dark)
        d.point((x + u + 1, y), cream)
    for i in range(min((foxes + 3) // 4, 2)):
        t = (tick + 48 * i) % 96
        x, y = ridge.point(13 + min(t, 96 - t) // 6, 4)
        d.ellipse((x - 2 * u, y - 2 * u, x + 2 * u, y), russet, dark if s.paper else None)
        d.polygon([(x - u, y - u), (x + u, y - 3 * u), (x + 3 * u, y - u)], russet)
        d.line((x - u, y, x + u, y), cream, width=u)
        d.point((x + 2 * u, y - u), dark)
        if s.phase != "day":
            d.line((x - 2 * u, y - u, x - 4 * u, y - 3 * u), russet)
            d.point((x + 2 * u, y - u), cream)
    for i in range(min((birds + 2) // 3, 7)):
        x = (tick * s.width // 180 - i * 6 * u) % (s.width + 10 * u) - 5 * u
        y = s.height // 8 + (i % 3) * 3 * u
        wing = y + (u if (tick + i) % 6 < 3 else -u)
        d.line(
            (x - 2 * u, wing, x, y, x + 2 * u, wing), dark if s.paper or s.phase == "day" else cream
        )


def _smoke(d: Draw, s: Scene, site: _Land, tick: int) -> None:
    u = site.unit
    a, b = site.point(*_LOTS[site.place][0])
    b -= site.radius * 10 // 32 + u
    for offset in (0, 8, 16):
        age = (tick + offset + site.place * 4) % 24
        x = a + u + age * age * u // 92
        y = b - age * u // 3
        r = u * age // 18
        if s.paper:
            d.ellipse((x - r, y - r, x + r, y + r), WHITE, INK)
        else:
            tint = mix((255, 248, 221), s.paint.trim, age / 40)
            d.ellipse((x - r, y - r, x + r, y + r), tint)


def _shimmer(d: Draw, s: Scene, tick: int) -> None:
    # Ripples along the foreground and warm lights in the trees at dusk.
    cove, orchard, ridge = _places(s)
    u = cove.unit
    for i in range(8):
        a = (tick + 19 * i) % 64
        x = (i * 83 + tick // 4) % s.width
        y = s.height * (94 + i % 6) // 100
        if a < 24:
            d.line((x, y, x + u * min(a, 24 - a) // 3, y), s.paint.neon)
    if s.phase != "day" and s.season != "winter":
        for site in (cove, orchard, ridge):
            for i in range(5):
                age = (tick + i * 17 + site.place * 5) % 48
                if age < 14:
                    a, b = site.point(9 * i - 18, ((7 * i + 3) % 10) - 12)
                    d.line((a, b - age * u // 5, a + u - 1, b - age * u // 5), s.paint.lamp)


def _weather(d: Draw, s: Scene, rain: str, tick: int) -> None:
    w, h = s.width, s.height
    if s.storm and tick % 160 < 4:
        x = w * 3 // 4
        d.line(
            (x, 0, x - h // 12, h // 9, x - h // 24, h // 9, x - h // 8, h // 4),
            INK if s.paper else WHITE,
        )
    if not rain:
        return
    snow = rain == "snow"
    colour = INK if s.paper else WHITE if snow else (178, 215, 244)
    for i in range(w * h // 142):
        x = (i * 73 + i * i % 29 - tick // 2) % w
        y = (i * 117 + tick * (1 if snow else 3)) % h
        d.line((x, y, x if snow else x - 1, y if snow else y + 2), colour)


def paint(  # noqa: PLR0917 - parameters mirror the state snapshot
    s: Scene, tick: int, houses: Trio, trees: Trio, population: Trio, wildlife: Trio, rain: str
) -> Image.Image:
    """Return a fresh RGB frame, with a single still pose on ink displays."""
    if s.paper:
        tick = 0
    image = _landscape(s, houses, trees, population).copy()
    d = ImageDraw.Draw(image)
    cove, orchard, ridge = _places(s)
    if not s.paper:
        _shimmer(d, s, tick)
    _spring(d, s, ridge, tick)
    _lighthouse(d, s, cove, tick)
    _mill(d, s, orchard, tick)
    if population[0]:
        _skiff(d, s, cove, tick)
    for site, n in zip((cove, orchard, ridge), population, strict=True):
        if n and houses[site.place] and site.radius >= 24:
            _smoke(d, s, site, tick)
        _walkers(d, s, site, n, tick)
    _wildlife(d, s, wildlife, tick)
    _weather(d, s, rain, tick)
    return image
