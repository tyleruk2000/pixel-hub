"""Original riverside silhouettes. All coordinates belong to the full panorama."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import ImageDraw

    from pixelhub.apps.living_city.art import Scene

DIAL_DETAIL_RADIUS = 6
INK = (0, 0, 0)
WHITE = (255, 255, 255)


def _wheel(s: Scene) -> tuple[int, int, int]:
    radius = max(3, min(s.height // 5, s.width // 5))
    return s.width * 77 // 100, s.shore - radius - s.height // 10, radius


def westminster(d: ImageDraw.ImageDraw, s: Scene) -> None:
    p, w, h = s.paint, s.width, s.height
    x, y, r = _wheel(s)
    rim = INK if s.paper else p.lamp
    d.ellipse((x - r, y - r, x + r, y + r), outline=rim, width=max(1, r // 18))
    d.line((x - r // 2, s.shore, x, y, x + r // 2, s.shore), fill=p.shade, width=max(1, r // 9))
    for i in range(8):
        angle = math.tau * i / 8
        d.line(
            (x, y, x + round(r * math.cos(angle)), y + round(r * math.sin(angle))),
            fill=INK if s.paper else p.trim,
        )

    # Westminster Hall, lit lancet windows, stepped turrets and pinnacles.
    x = w * 31 // 100
    r = max(2, min(h // 13, w // 10))
    top = max(h // 4, s.shore - 6 * r)
    roof = s.shore - h // 4
    gold = WHITE if s.paper else (244, 174, 87)
    stone = INK if s.paper else (102, 60, 65)
    for a in range(0, x, 2 * r):
        d.rectangle((a, roof, a + 2 * r, s.shore), fill=p.shade)
        d.line((a, roof, a + 2 * r, roof), fill=gold)
        d.rectangle((a, roof - r // 2, a + r // 3, s.shore), fill=stone)
        d.line((a, roof - r, a, s.shore), fill=gold)
        for b in (a + r, a + r + r // 2):
            for offset in (1, h // 10):
                d.line(
                    (b, roof + offset, b, roof + offset + h // 16),
                    fill=p.lamp,
                    width=max(1, r // 4),
                )
        d.line((a, roof + h // 12, a + 2 * r, roof + h // 12), fill=gold)

    # The dial reads hub time. Reserve room for a gilded belfry and pointed roof.
    y = top + r
    d.rectangle((x - r, top, x + r, s.shore), fill=stone)
    d.polygon([(x - r, top - 1), (x, top - 2 * r), (x + r, top - 1)], fill=p.shade)
    d.line((x, top - 2 * r - 1, x, top - 2 * r), fill=INK if s.paper else gold)
    for a in range(x - r, x + r + 1, max(1, r // 2)):
        d.line(
            (a, y + r + 1, a, s.shore),
            fill=gold if a in (x - r, x + r) else p.shade,
            width=max(1, r // 5),
        )
    for b in (top - 1, y + r + 1, y + 2 * r):
        d.line((x - r - 1, b, x + r + 1, b), fill=gold)
    d.ellipse((x - r, top, x + r, y + r), fill=WHITE if s.paper else (255, 236, 166))
    if r >= DIAL_DETAIL_RADIUS:
        for index in range(12):
            angle = math.tau * index / 12
            d.point(
                (x + round(math.cos(angle) * (r - 1)), y + round(math.sin(angle) * (r - 1))),
                fill=p.shade,
            )
    for period, length in ((720, r * 0.55), (60, r * 0.9)):
        angle = math.tau * s.clock_minutes / period
        d.line(
            (x, y, x + round(math.sin(angle) * length), y - round(math.cos(angle) * length)),
            fill=p.shade,
            width=max(1, r // 6),
        )


def london_motion(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    x, y, r = _wheel(s)
    for i in range(16):
        angle = math.tau * (i / 16 + (tick % 640) / 640)
        a, b = x + round(r * math.cos(angle)), y + round(r * math.sin(angle))
        u = r // 14
        d.rectangle((a - u, b - u, a + u, b + u), fill=INK if s.paper else s.paint.neon)
    # A red double-decker across the embankment.
    u = max(1, s.height // 58)
    x = s.width // 2 if s.paper else (tick + s.width // 2) % (s.width + 11 * u) - 10 * u
    y = s.shore - s.height // 16 - 1
    red = INK if s.paper else (234, 38, 48)
    if s.paper:
        d.rectangle((x - u, y - 7 * u, x + 11 * u, y + u), fill=WHITE)
    d.rectangle((x, y - 6 * u + 1, x + 10 * u, y), fill=red)
    for i in range(4):
        for j in (2, 4):
            a, b = x + (1 + 2 * i) * u, y - j * u
            d.rectangle((a, b, a + u - 1, b + u - 1), fill=s.paint.lamp)
    for a in (x + 2 * u, x + 8 * u):
        d.ellipse((a - u, y - u, a + u, y + u), fill=INK)
    d.point((x + 10 * u, y - u), fill=WHITE)


def fuji(d: ImageDraw.ImageDraw, s: Scene) -> None:
    """Distant volcanic cone with a broken snow line."""
    x, y, h = s.width * 71 // 100, s.height * 35 // 100, s.height
    u = max(1, h // 22)
    d.polygon(
        [
            (x - 14 * u, s.shore),
            (x - 6 * u, y + 5 * u),
            (x - u, y),
            (x + u, y),
            (x + 7 * u, y + 6 * u),
            (x + 15 * u, s.shore),
        ],
        fill=s.paint.far,
        outline=INK if s.paper else None,
    )
    d.polygon(
        [
            (x - u, y),
            (x + u, y),
            (x + 7 * u, y + 6 * u),
            (x + 15 * u, s.shore),
            (x - 2 * u, s.shore),
        ],
        fill=s.paint.wall,
    )
    d.polygon(
        [
            (x - u, y),
            (x + u, y),
            (x + 5 * u, y + 4 * u),
            (x + u, y + 2 * u),
            (x, y + 4 * u),
            (x - u, y + 2 * u),
            (x - 5 * u, y + 4 * u),
        ],
        fill=WHITE if not s.paper else INK,
    )


def tokyo(d: ImageDraw.ImageDraw, s: Scene) -> None:
    p, h, w = s.paint, s.height, s.width
    # Projecting shop signs with lanterns and luminous bars.
    u = max(1, h // 74)
    tower_x = w * 32 // 100
    for i, x in enumerate(range(2 * u, w, 9 * u)):
        if abs(x + 2 * u - tower_x) < h // 9:
            continue
        y = s.shore - min(h // 3, (12 + (i * 7) % 10) * u)
        light = (p.sign, p.neon, p.lamp)[i % 3]
        d.rectangle((x - u, y - u, x + 5 * u, s.shore), fill=p.shade)
        d.rectangle((x, y, x + 4 * u, y + 9 * u), outline=light, width=u)
        if i % 3 == 0:
            d.ellipse((x + u, y + 2 * u, x + 3 * u, y + 5 * u), fill=light)
            d.line((x + 2 * u, y + 5 * u, x + 2 * u, y + 7 * u), fill=light, width=u)
            continue
        for j in (2, 6):
            d.line((x + u, y + (j + 1) * u, x + 3 * u, y + (j + 1) * u), fill=light, width=u)
            if (i + j) % 3:
                d.line((x + 2 * u, y + j * u, x + 2 * u, y + (j + 2) * u), fill=light, width=u)
    # A tapered lattice tower with twin observation decks.
    x, y = tower_x, max(8, h // 6)
    red = INK if s.paper else (255, 79, 44)
    light = WHITE if s.paper else (255, 221, 146)
    d.line((x, y, x, s.shore), fill=red, width=u)
    last = 0
    top = y
    for i in range(1, 9):
        r = max(1, min(w // 6, (i * i * h) // 350))
        bottom = y + (s.shore - y) * i // 8
        for side in (-1, 1):
            d.line((x + side * last, top, x + side * r, bottom), fill=red, width=u + 1)
            d.line(
                (x - side * last, top, x + side * r, bottom),
                fill=light if i % 2 else red,
                width=u,
            )
        if i in (3, 5):
            d.rectangle((x - r - u, bottom - u, x + r + u, bottom + u), fill=p.shade)
            d.line((x - r - u, bottom, x + r + u, bottom), fill=light, width=u)
        last, top = r, bottom


def express(d: ImageDraw.ImageDraw, s: Scene, tick: int) -> None:
    u = max(1, s.height // 52)
    y = s.shore - s.height // 16 - 1
    x = s.width * 3 // 4 if s.paper else (tick * 2 + s.width // 2) % (s.width + 42 * u)
    d.polygon(
        [(x - 42 * u, y), (x - 42 * u, y - 3 * u), (x - 6 * u, y - 3 * u), (x, y)], fill=WHITE
    )
    for i in range(12):
        a = x - (8 + i * 3) * u
        d.rectangle((a, y - 2 * u, a + 2 * u - 1, y - u - 1), fill=s.paint.shade)
    d.line((x - 42 * u, y, x, y), fill=INK if s.paper else s.paint.neon, width=u)
