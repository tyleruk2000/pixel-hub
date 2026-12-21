"""Screensavers at display resolution. Paper holds a print of the first scene."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from pixelhub.apps.animations.fields import PALETTES
from pixelhub.apps.animations.life import GENERATIONS_PER_SECOND, GRID
from pixelhub.apps.animations.motion import BOUNCE_COLORS, FIREWORK_COLORS, _bounce_axis
from pixelhub.apps.animations.noise import unit
from pixelhub.render.color import scale
from pixelhub.sdk import Align, Rect
from pixelhub.sdk.hires import Metrics, cap, draw_text, fit_size, style_for, width_of
from pixelhub.sdk.page import draw_page
from pixelhub.sdk.vector import Pen, mix

if TYPE_CHECKING:
    from pixelhub.apps.animations import AnimationsConfig, Scene
    from pixelhub.apps.animations.life import Life
    from pixelhub.sdk import Canvas, RenderContext
    from pixelhub.sdk.hires import Style


def native_frame(
    canvas: Canvas,
    ctx: RenderContext,
    config: AnimationsConfig,
    scene: Scene,
    t: float,
    *,
    life: Life,
) -> None:
    style = style_for(ctx)
    m = Metrics.of(canvas.width, canvas.height)
    area = Rect(0, 0, canvas.width, canvas.height)
    if style.eink:
        area = draw_page(canvas, ctx, style, title=scene.title(), context="Still frame")
    if scene == "bounce":
        size = fit_size(config.wordmark, area.width * 2 // 3, max_size=m.em * 4, weight="semibold")
        x, hx = _bounce_axis(t * m.em * 3, area.width - width_of(config.wordmark, size, "semibold"))
        y, hy = _bounce_axis(t * m.em * 2, area.height - size)
        if style.eink:
            x = (area.width - width_of(config.wordmark, size, "semibold")) // 2
            y = (area.height - cap(size)) // 2
            if config.clock == "center":
                y = area.height // 8
                size = min(size, area.height // 5)
                x = (area.width - width_of(config.wordmark, size, "semibold")) // 2
        tone = BOUNCE_COLORS[(hx + hy) % len(BOUNCE_COLORS)]
        draw_text(
            canvas,
            style,
            area.x + x,
            area.y + y + cap(size),
            config.wordmark,
            size=size,
            weight="semibold",
            color=style.signal(tone),
        )
    elif scene == "rain":
        _rain(canvas, style, area, t, m.em)
    elif scene == "life":
        _life(canvas, style, area, t, life=life)
    else:
        with Pen(canvas, style, area) as pen:
            if scene == "plasma":
                _waves(pen, area, t, config.palette)
            elif scene == "fireworks":
                _sparks(pen, area, t)
            else:
                _stars(pen, area, t)
    if config.clock != "none":
        local = ctx.preferences.localize(ctx.now)
        text = f"{local:%H:%M}"
        if (config.hour_format or ctx.preferences.hour_format) == 12:  # noqa: PLR2004
            text = f"{local.hour % 12 or 12}:{local:%M} {'am' if local.hour < 12 else 'pm'}"  # noqa: PLR2004
        center = config.clock == "center"
        size = fit_size(
            text, area.width - 4 * m.gap, max_size=m.em * (6 if center else 2), weight="semibold"
        )
        w = width_of(text, size, "semibold")
        x = area.x + (area.width - w) // 2 if center else area.right - w - 2 * m.gap
        y = area.y + (area.height + cap(size)) // 2 if center else area.bottom - 2 * m.gap
        canvas.rect(
            x - m.gap,
            y - cap(size) - m.gap,
            w + 2 * m.gap,
            cap(size) + 2 * m.gap,
            style.background,
            filled=True,
        )
        draw_text(
            canvas,
            style,
            x + w // 2,
            y,
            text,
            size=size,
            weight="semibold",
            align=Align.CENTER,
            color=style.signal(config.clock_color),
        )


def _stars(pen: Pen, area: Rect, t: float) -> None:
    cx, cy = area.x + area.width / 2, area.y + area.height / 2
    reach = math.hypot(area.width, area.height) / 2
    for i in range(260):
        angle = math.tau * unit(i, 1)
        depth = (unit(i, 2) + t * (0.04 + unit(i, 3) * 0.12)) % 1
        r = reach * depth**1.6
        dx, dy = math.cos(angle), math.sin(angle)
        tail = r * (1.0 - 0.12 * depth)
        ink = pen.style.signal(mix(pen.style.faint, (191, 222, 255), depth))
        if pen.style.eink:
            pen.line(
                [(cx + dx * tail, cy + dy * tail), (cx + dx * r, cy + dy * r)], ink, 1 + 2 * depth
            )
            continue
        # Pillow's wide-line clipping rounds edge intersections differently
        # across platforms. Use round samples on the supersampled grid so
        # even a trail crossing x=0 has deterministic subpixel coverage.
        steps = max(1, math.ceil((r - tail) * 2))
        radius = round((0.5 + depth) * pen.ss) / pen.ss
        for step in range(steps + 1):
            distance = tail + (r - tail) * step / steps
            pen.dot(cx + dx * distance, cy + dy * distance, radius, ink)


def _waves(pen: Pen, area: Rect, t: float, palette: str) -> None:
    colours = PALETTES[palette]
    for i in range(42):
        phase = math.sin(t * 0.4 + i * 0.13)
        line = [
            (
                area.x + area.width * j / 40,
                area.y
                + area.height
                * (
                    0.14
                    + 0.017 * i
                    + 0.11 * math.sin(j * 0.20 + phase * 2 + i * 0.07)
                    + 0.03 * math.cos(j * 0.35 + t)
                ),
            )
            for j in range(41)
        ]
        p = (i / 12 + t / 4) % len(colours)
        tone = mix(colours[int(p)], colours[(int(p) + 1) % len(colours)], p - int(p))
        pen.line(line, pen.style.signal(tone), 1 if pen.style.eink else 2.5)


def _sparks(pen: Pen, area: Rect, t: float) -> None:
    for k in range(4):
        phase = t / 2.6 + k / 4
        seed = k + int(phase) * 4
        u = phase % 1
        x = area.x + area.width * (0.2 + unit(seed, 1) * 0.6)
        y = area.y + area.height * (0.2 + unit(seed, 2) * 0.48)
        if pen.style.eink:
            # Spread the four bursts along the longest axis on a still print.
            x = area.x + area.width * ((k + 0.5) / 4 if area.width > area.height else 0.5)
            y = area.y + area.height * ((k + 0.5) / 4 if area.height > area.width else 0.42)
            u = 0.25 + k * 0.085
        radius = min(area.width, area.height) * 0.4
        for n in range(38):
            angle = math.tau * unit(seed, n, 3)
            speed = radius * (0.35 + unit(seed, n, 4))
            points = []
            for dt in (0.12, 0.06, 0):
                age = max(0.0, u - dt)
                spread = speed * (1 - math.exp(-3 * age))
                points.append(
                    (x + math.cos(angle) * spread, y + math.sin(angle) * spread + radius * age**2)
                )
            tone = scale(FIREWORK_COLORS[seed % len(FIREWORK_COLORS)], 1 - u)
            pen.line(points, pen.style.signal(tone), 2.0)


def _life(canvas: Canvas, style: Style, area: Rect, t: float, *, life: Life) -> None:
    rows, _ = life.board(int(t * GENERATIONS_PER_SECOND))
    w, h = GRID
    tall = area.height > area.width
    step = max(2, min(area.width // (h if tall else w), area.height // (w if tall else h)))
    x0 = area.x + (area.width - (h if tall else w) * step) // 2
    y0 = area.y + (area.height - (w if tall else h) * step) // 2
    for j, row in enumerate(rows):
        for i in range(w):
            if row & (1 << (w - i - 1)):
                x, y = (j, i) if tall else (i, j)
                canvas.rect(
                    x0 + x * step, y0 + y * step, step - 1, step - 1, style.good, filled=True
                )


def _rain(canvas: Canvas, style: Style, area: Rect, t: float, size: int) -> None:
    step = size * 2
    rows = max(1, area.height // step)
    for i in range(area.width // step):
        head = int(unit(i) * rows + t * (1 + unit(i, 2) * 4))
        for j in range(min(rows, 8)):
            x = area.x + step * i
            y = area.y + step * ((head - j) % rows) + size
            glyph = f"{int(unit(i, head - j) * 16):X}"
            tone = style.text if not j else style.signal(scale(style.good, 1 - j / 9))
            draw_text(canvas, style, x, y, glyph, size=size, weight="semibold", color=tone)
