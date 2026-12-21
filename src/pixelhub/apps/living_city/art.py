"""River lights. Original pixel landscapes on a common, wall-clock animation timeline."""

# ruff: noqa: PLR2004, S311  # Pixel geometry and reproducible decorative noise.
from __future__ import annotations

import math
from dataclasses import dataclass
from random import Random

from PIL import Image, ImageDraw

from pixelhub.apps.living_city import landmarks
from pixelhub.sdk import RGB


@dataclass(frozen=True)
class Paint:
    zenith: RGB
    haze: RGB
    far: RGB
    wall: RGB
    shade: RGB
    trim: RGB
    lamp: RGB
    neon: RGB
    sign: RGB


NIGHT = Paint(
    (6, 6, 31),
    (153, 55, 151),
    (72, 42, 121),
    (32, 32, 82),
    (8, 12, 37),
    (43, 79, 148),
    (255, 187, 82),
    (37, 233, 245),
    (255, 51, 126),
)
DUSK = Paint(
    (35, 26, 108),
    (255, 141, 86),
    (165, 64, 118),
    (71, 43, 107),
    (23, 21, 63),
    (166, 67, 141),
    (255, 220, 116),
    (89, 222, 243),
    (255, 90, 119),
)
DAY = Paint(
    (20, 94, 161),
    (255, 226, 176),
    (95, 141, 167),
    (42, 87, 120),
    (15, 44, 74),
    (114, 183, 199),
    (255, 219, 128),
    (162, 241, 233),
    (246, 89, 66),
)
INK: RGB = (0, 0, 0)
WHITE: RGB = (255, 255, 255)
PAPER = Paint(WHITE, WHITE, WHITE, INK, INK, WHITE, WHITE, WHITE, WHITE)
PAINT = {"night": NIGHT, "twilight": DUSK, "day": DAY}


def mix(a: RGB, b: RGB, n: float) -> RGB:
    return (
        round(a[0] + (b[0] - a[0]) * n),
        round(a[1] + (b[1] - a[1]) * n),
        round(a[2] + (b[2] - a[2]) * n),
    )


@dataclass(frozen=True)
class Scene:
    width: int
    height: int
    phase: str
    moon: int
    district: str
    paper: bool
    overcast: bool
    seed: int
    season: str = "summer"
    storm: bool = False
    clock_minutes: int = 0
    layer: str = "none"

    @property
    def shore(self) -> int:
        return self.height * 4 // 5

    @property
    def paint(self) -> Paint:
        return PAPER if self.paper else PAINT[self.phase]


def sky(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h, p = s.width, s.height, s.paint
    for y in range(s.shore):
        t = (y // max(1, h // 44) * max(1, h // 44) / s.shore) ** 1.45
        d.line((0, y, w, y), fill=mix(p.zenith, p.haze, t))
    if s.phase != "day" and not s.paper and not s.storm:
        for _ in range(w * h // 550):
            x, y = rng.randrange(w), rng.randrange(max(1, h // 2))
            col = rng.choice((p.trim, p.far, (184, 184, 250)))
            d.point((x, y), fill=col)
            if rng.randrange(18) == 0:
                d.line((x - 1, y, x + 1, y), fill=p.trim)
                d.line((x, y - 1, x, y + 1), fill=p.trim)
                d.point((x, y), fill=WHITE)
    if not s.storm:
        disc(d, s)
    # Clouds are drawn as offset, hard-edged ribbons lit from below.
    for _ in range(w // 8 if s.overcast else max(2, w // 32)):
        x, y = rng.randrange(w), rng.randint(h // 10, h // 2)
        n = rng.randint(2, max(3, h // 12))
        shade = mix(p.haze, p.zenith, 0.65 if s.overcast else 0.41)
        for _ in range(4):
            d.line((x - n, y, x + n, y), fill=shade, width=max(1, n // 4))
            y += max(1, n // 5)
            x += rng.randint(-n, n)
        d.line((x - n, y, x + n * 2, y), fill=p.haze if not s.paper else INK)


def disc(d: ImageDraw.ImageDraw, s: Scene) -> None:
    w, h, p = s.width, s.height, s.paint
    r = max(2, min(h // 10, w // 9))
    x, y = w * 67 // 100, h * (26 if s.phase == "night" else 34) // 100
    if s.district in ("london", "tokyo"):
        x = w * 52 // 100
        y = h * 26 // 100
        r = min(r, max(2, w // 11))
    night = s.phase == "night"
    light = INK if s.paper else (232, 240, 255) if night else (255, 239, 161)
    if not s.paper:
        for k in range(6, 0, -1):
            radius = r + k * max(1, r // 7)
            for dy in range(-radius, radius + 1):
                dx = math.isqrt(radius * radius - dy * dy)
                bg = mix(p.zenith, p.haze, (max(0, y + dy) / s.shore) ** 1.45)
                d.line((x - dx, y + dy, x + dx, y + dy), fill=mix(bg, light, (7 - k) * 0.034))
    for dy in range(-r, r + 1):
        dx = math.isqrt(r * r - dy * dy)
        if night:
            span = round(dx * math.cos(math.radians(s.moon)))
            left, right = (span, dx) if s.moon < 180 else (-dx, -span)
            if left >= right:
                continue
        else:
            left, right = -dx, dx
        if s.phase == "twilight" and dy > 0 and dy % 4 == 0:
            continue
        d.line((x + left, y + dy, x + right, y + dy), fill=light)


def peaks(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h, p = s.width, s.height, s.paint
    for layer in range(3):
        y = h * (40 + 13 * layer) // 100
        col = (p.far, p.trim, p.wall)[layer]
        for x in range(0, w + h // 2, max(6, h // 3)):
            top = y - rng.randint(0, h // 5)
            base = top + h // 3
            d.polygon(
                [
                    (x - h // 2, base),
                    (x, top),
                    (x + h // 2, base),
                    (x + h // 2, h),
                    (x - h // 2, h),
                ],
                fill=col,
                outline=INK if s.paper else None,
            )
            d.polygon(
                [(x, top), (x + h // 2, base), (x + h // 6, base), (x + h // 12, top + h // 8)],
                fill=p.shade if layer else p.wall,
            )
            d.polygon(
                [
                    (x, top),
                    (x - h // 8, top + h // 12),
                    (x - h // 22, top + h // 17),
                    (x, top + h // 12),
                    (x + h // 30, top + h // 24),
                    (x + h // 11, top + h // 16),
                ],
                fill=WHITE if not s.paper else INK,
            )


def towers(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    w, h, p = s.width, s.height, s.paint
    for layer in range(3):
        x = 0
        while x < w:
            size = rng.randint(max(3, h // 24), max(5, h // 8)) + layer
            depth = (25, 39, 19)[layer] if s.district == "skyline" else (12, 19, 10)[layer]
            top = s.shore - rng.randint(max(2, h * depth // 245), max(4, h * depth // 100))
            if layer == 1 and s.district == "skyline" and x < w * 0.42 and x + size >= w * 0.27:
                top = max(h // 5, top - h // 5)
            wall = (p.far, p.wall, p.shade)[layer]
            d.rectangle((x, top, x + size, s.shore), fill=wall, outline=INK if s.paper else None)
            d.rectangle((x + 1, top - 1, x + size // 2, top), fill=wall)
            if layer:
                d.rectangle((x + size * 2 // 3, top, x + size, s.shore), fill=p.shade)
                d.line((x, top, x, s.shore), fill=p.trim)
                colour = rng.choice((p.lamp, p.neon, p.sign, p.trim))
                if rng.randrange(3) == 0:
                    d.line((x, top, x + size // 2, top), fill=colour)
                    d.line(
                        (x + size - 1, top, x + size - 1, top + (s.shore - top) // 2), fill=colour
                    )
                stride = max(2, h // 55)
                for y in range(top + 2, s.shore - 1, stride):
                    for u in range(x + 2, x + size - 1, stride):
                        if rng.randrange(5) < 2:
                            d.line(
                                (u, y, u + max(0, stride - 3), y),
                                fill=rng.choice((colour, p.trim, p.lamp)),
                            )
            x += size + 1


def spire(d: ImageDraw.ImageDraw, s: Scene) -> None:
    h, p = s.height, s.paint
    x = s.width // 4
    unit = max(1, min(h // 26, s.width // 25))
    y = h // 6
    d.line((x, y, x, s.shore), fill=p.shade, width=max(1, unit // 2))
    d.point((x, y), fill=p.sign if not s.paper else INK)
    for i in range(1, 5):
        a = x - i * unit // 2
        b = x + i * unit // 2
        y += unit * (3 if i == 1 else 1)
        d.rectangle((a, y, b, s.shore), fill=p.shade)
        d.line((a, y, b, y), fill=p.neon)
        d.line((a, y, a, s.shore), fill=p.trim)
    for u in (-unit, 0, unit):
        d.line((x + u, y + 1, x + u, s.shore - 1), fill=p.neon if u else p.sign)
    for v in range(y + unit, s.shore, max(3, unit)):
        d.line((a + 1, v, b - 1, v), fill=p.wall)
    if s.width > 90:
        # Observation deck, twin rings and needle on the opposite bank.
        x = s.width * 87 // 100
        y = h // 3
        d.line((x, h // 5, x, s.shore), fill=p.shade, width=max(1, unit // 2))
        for sign in [-1, 1]:
            d.line((x, y, x + sign * unit, s.shore), fill=p.shade, width=max(1, unit // 2))
        for _ in range(2):
            d.rectangle((x - unit * 2, y, x + unit * 2, y + unit), fill=p.shade)
            d.line((x - unit * 2, y, x + unit * 2, y), fill=p.sign)
            d.line((x - unit, y + unit, x + unit, y + unit), fill=p.lamp)
            y += unit * 2


def bridge(d: ImageDraw.ImageDraw, s: Scene) -> None:
    w, h, p = s.width, s.height, s.paint
    y = s.shore - h // 16
    span = max(6, w * 3 // 10)
    x = w * 11 // 20
    rise = max(3, h // 6)
    for dx in range(-span, span + 1):
        a = y - 1 - round((1 - (dx / span) ** 2) * rise)
        d.line((x + dx, a, x + dx, a + max(1, h // 65)), fill=p.shade)
        d.point((x + dx, a), fill=p.sign)
        if dx % max(3, h // 25) == 0:
            d.line((x + dx, a + 1, x + dx, y), fill=p.trim)
    d.rectangle((0, y, w, y + max(1, h // 40)), fill=p.shade)
    d.line((0, y, w, y), fill=p.trim)
    for u in range(0, w, max(6, h // 6)):
        d.rectangle((u, y + 1, u + max(1, h // 30), s.shore), fill=p.shade)
        d.point((u, y), fill=p.lamp)


def viaduct(d: ImageDraw.ImageDraw, s: Scene) -> None:
    y = s.shore - s.height // 16
    p = s.paint
    u = max(1, s.height // 48)
    d.rectangle((0, y, s.width, y + u), fill=p.shade)
    d.line((0, y, s.width, y), fill=p.trim)
    for x in range(0, s.width, 12 * u):
        d.rectangle((x, y + u, x + 2 * u, s.shore), fill=p.shade)
        d.line((x, y, x + u, y), fill=p.lamp)


LEAVES = {
    "spring": ((160, 61, 110), (255, 167, 186)),
    "summer": ((13, 73, 75), (62, 171, 130)),
    "autumn": ((151, 49, 41), (255, 153, 50)),
    "winter": ((58, 81, 115), (181, 219, 240)),
}


def trees(d: ImageDraw.ImageDraw, s: Scene) -> None:
    # Near-bank trees frame both ends of the panorama. Bare in winter, no implied snow.
    u = max(1, min(s.width // 28, s.height // 30))
    shade = s.paint.shade
    leaf, tip = (INK, WHITE) if s.paper else LEAVES[s.season]
    for side in (-1, 1):
        x = 2 * u if side == 1 else s.width - 2 * u - 1
        y = s.height - (7 if side == 1 else 6) * u
        for i, j in ((-2, 1), (3, 2), (1, 0)):
            a, b = x + side * i * u, y + j * u
            if s.season == "winter":
                d.line((a, b, a, b - u), fill=leaf, width=max(1, u // 2))
                d.line((a, b, a + side * u, b - u), fill=leaf)
                d.point((a, b - u), fill=tip)
            else:
                d.ellipse((a - 2 * u, b - u, a + 2 * u, b + u), fill=leaf)
                d.ellipse((a - u, b - 2 * u, a + u, b + u), fill=leaf)
                # Petals, dense shade and broken leaves remain distinct in a single ink.
                if s.season == "spring":
                    d.ellipse((a - u, b - u, a + u, b + u), fill=tip)
                elif s.season == "summer":
                    d.ellipse((a - 2 * u, b - u, a + 2 * u, b + 2 * u), fill=leaf)
                for k, v in ((-1, -1), (1, 0), (0, -2)):
                    d.line(
                        (a + k * u, b + v * u, a + (k + 1) * u - 1, b + v * u),
                        fill=tip,
                        width=max(1, u // 2),
                    )
            d.line((x, y + 4 * u, a, b), fill=shade, width=max(1, u // 2))
        d.line((x, y + 2 * u, x, s.height), fill=shade, width=u)
        d.polygon(
            [
                (x - side * 2 * u, s.height - 2 * u),
                (x + side * 6 * u, s.height - 1),
                (x - side * 2 * u, s.height),
            ],
            fill=shade,
        )


def sky_event(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    # A small isolated fork, never a full-screen flash. One repeat per 15 seconds.
    if s.storm:
        if tick % 120 < 5:
            x, y = s.width // 2, s.height // 8
            u = max(1, s.height // 32)
            colour = INK if s.paper else (248, 236, 255)
            d.line(
                (x, y, x - 3 * u, y + 5 * u, x, y + 4 * u, x - 4 * u, y + 11 * u),
                fill=colour,
                width=u,
            )
            d.line(
                (x - u, y + 5 * u, x + 2 * u, y + 6 * u, x + 3 * u, y + 9 * u),
                fill=colour,
                width=max(1, u // 2),
            )
        return
    if s.overcast or s.paper:
        return
    # Decorative motion shares the hub timeline across every panel.
    age = tick % 960
    if s.phase == "night" and age < 20:
        x = s.width * (35 + age * 2) // 100
        y = s.height * (8 + age) // 100
        d.line((x - s.height // 8, y - s.height // 24, x, y), fill=s.paint.neon)
        d.point((x, y), fill=WHITE)
    elif s.phase == "day" and age < 96:
        u = max(1, s.height // 80)
        for i in range(3):
            x = age * (s.width + 18 * u) // 96 - i * 7 * u
            y = s.height // 5 + (0, -3, 3)[i] * u
            wing = y + (u if (tick + i) % 6 < 3 else -u)
            d.line((x - 2 * u, wing, x, y, x + 2 * u, wing), fill=s.paint.shade, width=u)


def waterfront(d: ImageDraw.ImageDraw, s: Scene, rng: Random) -> None:
    if s.district in ("harbour", "summit"):
        peaks(d, s, rng)
    elif s.district == "tokyo":
        landmarks.fuji(d, s)
    towers(d, s, rng)
    if s.district == "skyline":
        spire(d, s)
    elif s.district == "london":
        landmarks.westminster(d, s)
    elif s.district == "tokyo":
        landmarks.tokyo(d, s)
    if s.district == "summit":
        for x in range(0, s.width, 3):
            y = s.shore - rng.randint(2, s.height // 6)
            for _ in range(3):
                dx = max(1, (s.shore - y) // 5)
                d.polygon([(x, y), (x - dx, y + dx * 2), (x + dx, y + dx * 2)], fill=s.paint.shade)
                y += dx
    elif s.district in ("london", "tokyo"):
        viaduct(d, s)
    else:
        bridge(d, s)


def backdrop(s: Scene) -> Image.Image:
    rng = Random(s.seed)
    img = Image.new("RGB", (s.width, s.height))
    d = ImageDraw.Draw(img)
    sky(d, s, Random(s.seed))
    waterfront(d, s, rng)
    p = s.paint
    for y in range(s.shore, s.height):
        d.line(
            (0, y, s.width, y),
            fill=mix(p.wall, p.shade, (y - s.shore) / (s.height - s.shore))
            if not s.paper
            else WHITE,
        )
    # Reflect the actual buildings in staggered bands. Dark troughs separate the ripples.
    depth = s.height - s.shore
    reflected = img.crop((0, 0, s.width, s.shore)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    reflected = reflected.resize((s.width, depth), Image.Resampling.NEAREST)
    for dy in range(0, depth, 2 if s.paper else 1):
        wobble = max(1, dy // 5)
        row = reflected.crop((0, dy, s.width, dy + 1))
        if not s.paper:
            strength = (0.56 if dy % 2 == 0 else 0.2) * (1 - dy / depth)
            row = Image.blend(Image.new("RGB", row.size, p.shade), row, strength)
        img.paste(row, (rng.randint(-wobble, wobble), s.shore + dy))
    for _ in range(s.width // 4):
        x = rng.randrange(s.width)
        length = rng.randint(1, max(2, s.height // 18))
        tint = rng.choice((p.lamp, p.neon, p.sign, p.trim))
        for y in range(s.shore, min(s.height, s.shore + length * 4), 2):
            dx = rng.randint(-2, 2)
            width = rng.randrange(max(1, length - (y - s.shore) // 4))
            colour = INK if s.paper else mix(tint, p.shade, (y - s.shore) / (length * 4))
            d.line((x + dx, y, x + dx + width, y), fill=colour)
    return img


def transport(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h, p = s.width, s.height, s.paint
    if s.district == "skyline":
        u = max(1, h // 46)
        front = tick % (w + 35 * u)
        y = s.shore - h // 16 - 1
        for car in range(4):
            x = front - car * 9 * u
            d.rectangle((x - 8 * u, y - 2 * u, x, y), fill=p.shade)
            d.line((x - 8 * u, y - 2 * u, x, y - 2 * u), fill=p.sign)
            for i in range(4):
                d.line((x - (i * 2 + 1) * u, y - u, x - i * 2 * u - 1, y - u), fill=p.lamp)
        d.point((front, y), fill=WHITE)
    elif s.district == "london":
        landmarks.london_motion(d, s, tick)
    elif s.district == "tokyo":
        landmarks.express(d, s, tick)
    elif s.district == "harbour":
        x = (tick // 3) % (w + 20) - 10
        y = s.shore + h // 11
        u = max(2, h // 16)
        d.polygon([(x, y), (x, y - u * 2), (x + u, y)], fill=p.lamp)
        d.polygon([(x - 1, y), (x - 1, y - u), (x - u, y)], fill=p.neon)
        d.line((x - u, y + 1, x + u, y + 1), fill=p.shade, width=2)


def shoreline(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    w, h, p = s.width, s.height, s.paint
    if not s.paper:
        for i in range(w // 3):
            x = (i * 41 + tick // 3) % w
            y = s.shore + (i * 13 + tick // 7) % (h - s.shore)
            d.line((x, y, x + i % 4, y), fill=p.wall if i % 4 else p.trim)
    trees(d, s)


def ridge_face(d: ImageDraw.ImageDraw, points: list[tuple[int, int]], fill: RGB) -> None:
    """Rasterise mountain facets crossing the left border with integer intersections.

    Near x=0 Pillow's clipping can round differently on CPUs with fused multiply-add.
    Only the handful of shapes touching the edge need the scanline path.
    """
    if min(x for x, _ in points) >= 0:
        d.polygon(points, fill=fill)
        return
    if max(x for x, _ in points) < 0:
        return
    rows: dict[int, list[int]] = {}
    for start, end in zip(points, [*points[1:], points[0]], strict=True):
        x, y = start
        u, v = end
        if y > v:
            x, y, u, v = u, v, x, y
        for row in range(y, v):
            column = x + ((row - y) * (u - x) + (v - y) // 2) // (v - y)
            rows.setdefault(row, []).append(column)
    for y, xs in rows.items():
        xs.sort()
        for x, u in zip(xs[::2], xs[1::2], strict=True):
            d.line((x, y, u, y), fill=fill)
    d.line([*points, points[0]], fill=fill)
