"""Animations of a few moving things: a bouncing wordmark and fireworks.

Positions are closed-form functions of ``t`` (no integration step), so any frame can
be drawn on its own.
"""

from __future__ import annotations

import math

from pixelhub.apps.animations.noise import unit
from pixelhub.sdk import RGB, Canvas, load_font

BOUNCE_COLORS: tuple[RGB, ...] = (
    (255, 176, 0),
    (60, 200, 255),
    (255, 80, 140),
    (80, 230, 120),
    (180, 120, 255),
    (255, 120, 40),
    (230, 230, 230),
)
BOUNCE_SPEED = (17.0, 11.0)
"""Pixels per second; different, so the path does not repeat quickly."""


def _bounce_axis(distance: float, span: int) -> tuple[int, int]:
    """Position along a 0..span segment after travelling ``distance``, and edge hits."""
    if span <= 0:
        return 0, int(distance)
    hits, rest = divmod(distance, span)
    position = rest if int(hits) % 2 == 0 else span - rest
    return round(position), int(hits)


def bounce(canvas: Canvas, t: float, text: str) -> None:
    """``text`` drifting diagonally, changing colour every time it touches an edge."""
    font = load_font("7x13B" if canvas.width >= 96 else "6x10")  # noqa: PLR2004
    box = font.ink_box(text)
    if box is None:
        return
    x, hits_x = _bounce_axis(t * BOUNCE_SPEED[0], canvas.width - box.width)
    y, hits_y = _bounce_axis(t * BOUNCE_SPEED[1], canvas.height - box.height)
    color = BOUNCE_COLORS[(hits_x + hits_y) % len(BOUNCE_COLORS)]
    canvas.text(x - box.left, y - box.top, text, font, color)


FIREWORK_COLORS: tuple[RGB, ...] = (
    (255, 90, 70),
    (255, 200, 60),
    (90, 200, 255),
    (140, 255, 120),
    (230, 120, 255),
    (255, 255, 255),
)
LAUNCH_EVERY = 0.9
"""Mean seconds between launches."""
RISE = 1.1
"""Seconds from launch to burst."""
BURN = 2.2
"""Seconds a burst stays lit."""
FLASH: RGB = (255, 250, 230)
FLASH_SECONDS = 0.12
"""Sparks start white-hot for this long."""
GRAVITY = 14.0
DRAG = 1.6


def _dim(color: RGB, level: float) -> RGB:
    return (round(color[0] * level), round(color[1] * level), round(color[2] * level))


def fireworks(canvas: Canvas, t: float) -> None:
    w, h = canvas.width, canvas.height
    size = min(w, h) / 64
    newest = math.floor(t / LAUNCH_EVERY)
    oldest = math.floor((t - RISE - BURN) / LAUNCH_EVERY) - 1
    for k in range(oldest, newest + 1):
        launched = k * LAUNCH_EVERY + 0.6 * unit(k, 1)
        age = t - launched
        if not 0 <= age < RISE + BURN:
            continue
        x0 = w * (0.15 + 0.7 * unit(k, 2))
        apex_y = h * (0.15 + 0.3 * unit(k, 3))
        color = FIREWORK_COLORS[int(unit(k, 4) * len(FIREWORK_COLORS))]
        if age < RISE:
            u = age / RISE
            y = h - (h - apex_y) * (1 - (1 - u) ** 2)
            canvas.pixel(round(x0), round(y), (255, 230, 180))
            canvas.pixel(round(x0), round(y) + 1, (120, 80, 40))
            continue
        _burst(canvas, k, origin=(x0, apex_y), tau=age - RISE, color=color, size=size)


def _burst(
    canvas: Canvas,
    k: int,
    *,
    origin: tuple[float, float],
    tau: float,
    color: RGB,
    size: float,
) -> None:
    """Sparks flying out with drag and falling under gravity, fading as they burn."""
    x0, y0 = origin
    sparks = 22 + int(14 * unit(k, 5))
    fade = (1 - tau / BURN) ** 0.8
    for i in range(sparks):
        angle = 2 * math.pi * (i + 0.5 * unit(k, i, 6)) / sparks
        speed = size * (6 + 34 * unit(k, i, 7) ** 0.7)  # a filled burst, densest at the rim
        for lag, dim in ((0.0, 1.0), (0.09, 0.35)):
            s = max(0.0, tau - lag)
            spread = (1 - math.exp(-DRAG * s)) / DRAG
            x = x0 + math.cos(angle) * speed * spread
            y = y0 + math.sin(angle) * speed * spread + 0.5 * GRAVITY * size * s * s
            twinkle = 0.6 + 0.4 * unit(k, i, int(tau * 12))
            level = fade * dim * (twinkle if tau > BURN * 0.5 else 1.0)
            ink = FLASH if tau < FLASH_SECONDS and lag == 0.0 else color
            canvas.pixel(round(x), round(y), _dim(ink, level))
