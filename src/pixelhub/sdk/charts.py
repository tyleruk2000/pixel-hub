"""Charts and instruments for high-resolution pages: line/area and bar charts, an arc
gauge, a compass rose and a polar plot (radar scopes, sky domes). Each draws in
both styles: smooth lines and soft fills on colour, solid strokes and 1-bit
patterns on paper.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.render import Align
from pixelhub.sdk.hires import Metrics, Style, cap, draw_label, draw_text
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen, mix, polar

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.vector import Point

COMPASS_POINTS = ("N", "E", "S", "W")


@dataclass(frozen=True, slots=True)
class Scale:
    """Maps values to y within ``rect`` (``lo`` at the bottom) and indices to x."""

    rect: Rect
    lo: float
    hi: float
    count: int

    def x(self, i: float) -> float:
        if self.count <= 1:
            return self.rect.x + self.rect.width / 2
        return self.rect.x + i * (self.rect.width - 1) / (self.count - 1)

    def y(self, value: float) -> float:
        span = (self.hi - self.lo) or 1.0
        return self.rect.bottom - 1 - (value - self.lo) * (self.rect.height - 1) / span


def value_range(values: Sequence[float | None], *, pad: float = 0.0) -> tuple[float, float]:
    known = [v for v in values if v is not None]
    if not known:
        return (0.0, 1.0)
    lo, hi = min(known), max(known)
    if hi - lo < 1e-9:  # noqa: PLR2004
        lo, hi = lo - 1, hi + 1
    return lo - pad, hi + pad


def line_chart(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    values: Sequence[float | None],
    *,
    color: RGB | None = None,
    lo: float | None = None,
    hi: float | None = None,
    area: bool = True,
    width: float = 2.0,
) -> Scale:
    """A line through ``values`` across ``rect`` (``None`` breaks it), optionally with the
    area under it (a soft tint on colour, dots on paper). Returns the scale for labels."""
    auto = value_range(values)
    scale = Scale(rect, auto[0] if lo is None else lo, auto[1] if hi is None else hi, len(values))
    ink = color or style.accent
    runs: list[list[Point]] = [[]]
    for i, v in enumerate(values):
        if v is None:
            runs.append([])
        else:
            runs[-1].append((scale.x(i), scale.y(v)))
    with Pen(canvas, style, rect.inset(-int(width) - 1, -int(width) - 1)) as pen:
        for run in runs:
            if area and len(run) > 1:
                base = rect.bottom - 1
                shape = [(run[0][0], base), *run, (run[-1][0], base)]
                if style.eink:
                    pen.polygon(shape, fill=style.text, pattern=Pattern.DOTS)
                else:
                    pen.shaded(shape, mix(style.panel, ink, 0.32), mix(style.panel, ink, 0.04))
            pen.line(run, ink, width)
    return scale


def bar_chart(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    values: Sequence[float | None],
    *,
    hi: float | None = None,
    color: RGB | None = None,
    gap: float = 0.3,
    pattern: Pattern = Pattern.CHECKER,
) -> None:
    """Vertical bars from the bottom of ``rect``; ``gap`` is the share of each slot left
    empty. Paper fills bars with ``pattern`` and outlines them."""
    if not values:
        return
    top = hi if hi is not None else max([v for v in values if v is not None] or [1.0])
    slot = rect.width / len(values)
    ink = color or style.accent
    with Pen(canvas, style, rect) as pen:
        for i, v in enumerate(values):
            if v is None or v <= 0:
                continue
            h = max(1, round(rect.height * min(1.0, v / (top or 1.0))))
            x0 = round(rect.x + i * slot + slot * gap / 2)
            x1 = round(rect.x + (i + 1) * slot - slot * gap / 2)
            bar = Rect(x0, rect.bottom - h, max(1, x1 - x0), h)
            if style.eink:
                pen.rect(bar, fill=style.text, outline=style.text, pattern=pattern)
            else:
                pen.rect(bar, fill=ink, radius=min(2.0, bar.width / 3))


def gauge(
    canvas: Canvas,
    style: Style,
    cx: float,
    cy: float,
    r: float,
    *,
    fraction: float | None,
    color: RGB | None = None,
    width: float | None = None,
    sweep: float = 240.0,
) -> None:
    """An arc gauge: a track over ``sweep`` degrees (centred on north) and the filled part
    up to ``fraction``. ``None`` draws the track only."""
    w = width or max(3.0, r / 6)
    start = -sweep / 2
    with Pen(
        canvas,
        style,
        Rect(int(cx - r - w), int(cy - r - w), int(2 * (r + w)) + 2, int(2 * (r + w)) + 2),
    ) as pen:
        if style.eink:
            pen.arc(cx, cy, r, start + 360, start + sweep + 360, color=style.text, width=1.0)
            pen.arc(
                cx, cy, r - w + 1, start + 360, start + sweep + 360, color=style.text, width=1.0
            )
        else:
            pen.arc(cx, cy, r - w / 2, start + 360, start + sweep + 360, color=style.faint, width=w)
        if fraction is not None and fraction > 0:
            end = start + sweep * max(0.0, min(1.0, fraction))
            ink = style.text if style.eink else color or style.accent
            pen.arc(cx, cy, r - w / 2, start + 360, end + 360, color=ink, width=w)


def compass_rose(
    canvas: Canvas,
    style: Style,
    cx: float,
    cy: float,
    r: float,
    *,
    direction_from: float | None = None,
    color: RGB | None = None,
    labels: bool = True,
) -> None:
    """A ring with ticks and N/E/S/W, and an arrow pointing where the wind blows to
    (``direction_from`` is where it comes from, as reported). ``None``: no arrow."""
    m = Metrics.of(canvas.width, canvas.height)
    box = Rect(int(cx - r - 2), int(cy - r - 2), int(2 * r) + 5, int(2 * r) + 5)
    ink = color or style.accent
    with Pen(canvas, style, box) as pen:
        pen.circle(
            cx,
            cy,
            r,
            outline=style.border if not style.eink else style.text,
            width=1.0 if not style.eink else 1.5,
        )
        for deg in range(0, 360, 30):
            inner = r * (0.82 if deg % 90 == 0 else 0.9)
            pen.line(
                [polar(cx, cy, inner, deg), polar(cx, cy, r, deg)],
                style.muted,
                1.0 if deg % 90 else 1.5,
            )
        if direction_from is not None:
            to = direction_from + 180.0
            tip = polar(cx, cy, r * 0.62, to)
            tail = polar(cx, cy, r * 0.62, direction_from)
            left = polar(*tip, r * 0.3, to + 155)
            right = polar(*tip, r * 0.3, to - 155)
            pen.line([tail, tip], ink, max(2.0, r / 14))
            pen.polygon([tip, left, right], fill=ink)
            pen.circle(
                *tail, max(2.0, r / 12), fill=style.background, outline=ink, width=max(1.5, r / 24)
            )
    if labels:
        size = max(m.label_for(style) if style.eink else m.small, round(r * 0.2))
        if r < size * 2.2:
            return
        for i, name in enumerate(COMPASS_POINTS):
            x, y = polar(cx, cy, r * 0.62, i * 90)
            if direction_from is not None:
                continue
            draw_text(
                canvas,
                style,
                round(x),
                round(y + cap(size) / 2),
                name,
                size=size,
                color=style.muted,
                align=Align.CENTER,
            )


@dataclass(frozen=True, slots=True)
class Polar:
    """A polar plot: bearing clockwise from north, ``fraction`` 0 (centre) to 1 (edge)."""

    cx: float
    cy: float
    r: float

    def xy(self, bearing: float, fraction: float) -> Point:
        return polar(self.cx, self.cy, self.r * fraction, bearing)

    @classmethod
    def fit(cls, rect: Rect, *, inset: int = 0) -> Polar:
        r = min(rect.width, rect.height) / 2 - inset
        return cls(rect.x + rect.width / 2, rect.y + rect.height / 2, max(4.0, r))


def polar_grid(
    canvas: Canvas,
    style: Style,
    plot: Polar,
    rings: Sequence[tuple[float, str]],
    *,
    spokes: int = 8,
    north: bool = True,
    fill: bool = True,
) -> None:
    """Range rings at ``(fraction, label)``, spokes, and a north marker. Labels sit on the
    rings at the lower right, out of the way of north."""
    m = Metrics.of(canvas.width, canvas.height)
    box = Rect(
        int(plot.cx - plot.r - 3),
        int(plot.cy - plot.r - 3),
        int(2 * plot.r) + 7,
        int(2 * plot.r) + 7,
    )
    ring_ink = style.text if style.eink else style.border
    with Pen(canvas, style, box) as pen:
        if fill and not style.eink:
            pen.circle(plot.cx, plot.cy, plot.r, fill=style.panel)
        for i in range(spokes):
            bearing = i * 360 / spokes
            if style.eink:
                pen.dashed(plot.xy(bearing, 0.06), plot.xy(bearing, 1.0), ring_ink, dash=2, gap=5)
            else:
                pen.line([plot.xy(bearing, 0.04), plot.xy(bearing, 1.0)], ring_ink, 1.0)
        for fraction, _ in rings:
            outer = math.isclose(fraction, 1.0)
            pen.circle(
                plot.cx,
                plot.cy,
                plot.r * fraction,
                outline=ring_ink,
                width=1.5 if outer else 1.0,
            )
        if north:
            top = plot.xy(0, 1.0)
            s = max(5.0, plot.r / 14)
            pen.polygon(
                [
                    (top[0], top[1] - s * 1.6),
                    (top[0] - s, top[1] + s * 0.2),
                    (top[0] + s, top[1] + s * 0.2),
                ],
                fill=style.text if style.eink else style.muted,
            )
    size = m.label_for(style) if style.eink else m.small
    last = -1.0
    for fraction, label in sorted(rings):
        if not label or (fraction - last) * plot.r < size * 1.4:
            continue
        last = fraction
        x, y = plot.xy(160, fraction)
        draw_text(
            canvas,
            style,
            round(x) + 3,
            round(y) + cap(size) + 2,
            label,
            size=size,
            color=style.muted,
        )
    if north:
        x, y = plot.xy(0, 1.0)
        nx = round(x) + round(max(5.0, plot.r / 14)) + 4
        draw_label(
            canvas, style, nx, round(y) + cap(size) // 2 - 2, "N", size=size, color=style.text
        )
