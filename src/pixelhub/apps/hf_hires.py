"""The HF conditions app's native page for e-paper and colour screens.

Solar flux, the K and A indices as gauges, the NOAA R/S/G scales, the band
estimate table (day and night, the current one marked; labelled an estimate) and
the last 24 hours of Kp as bars. The app prepares an ``HfView``; nothing here
fetches or estimates anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.render import Align
from pixelhub.sdk.charts import bar_chart, gauge
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_label, draw_text
from pixelhub.sdk.page import section_label
from pixelhub.sdk.panels import HCell, HCol, panel, stack, table
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen

if TYPE_CHECKING:
    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.panels import Cell, Emphasis

LEVEL_WORDS = ("Poor", "Fair", "Good")
LEVEL_EMPHASIS: tuple[Emphasis, ...] = ("alert", "caution", "good")


@dataclass(frozen=True, slots=True)
class Reading:
    label: str
    value: float | None
    text: str
    colour: RGB
    span: tuple[float, float]
    """Gauge range."""


@dataclass(frozen=True, slots=True)
class HfView:
    readings: tuple[Reading, ...]
    scales: tuple[tuple[str, int | None, RGB], ...]
    """``("R", 0, green)``: the NOAA scales."""
    bands: tuple[tuple[str, int | None, int | None], ...]
    """Band, day level, night level (0 poor, 1 fair, 2 good, None unknown)."""
    daytime: bool | None
    kp_history: tuple[tuple[float, RGB], ...]
    geomagnetic: str | None
    xray: str | None


def draw(canvas: Canvas, style: Style, body: Rect, view: HfView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    if m.tall:
        gauges, bands, kp = stack(body, [0.3, 0.38, 0.32], gap=m.gap * 2)
    elif m.wide:
        gauges, bands, kp = stack(body, [0.36, 0.34, 0.3], gap=m.gap * 3, vertical=False)
    else:
        top, bands = stack(body, [0.5, 0.5], gap=m.gap * 2)
        gauges, kp = stack(top, [0.6, 0.4], gap=m.gap * 2, vertical=False)
    _gauges(canvas, style, _box(canvas, style, gauges, "Space weather"), view)
    _bands(canvas, style, _box(canvas, style, bands, "HF bands · estimate"), view)
    _kp(canvas, style, _box(canvas, style, kp, "Kp · last 24 hours"), view)


def _box(canvas: Canvas, style: Style, rect: Rect, title: str) -> Rect:
    if not style.eink:
        return panel(canvas, style, rect, title=title)
    y = section_label(canvas, style, rect.x, rect.y, title, width=rect.width)
    return Rect(rect.x, y, rect.width, rect.bottom - y)


def _gauges(canvas: Canvas, style: Style, rect: Rect, view: HfView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    label = m.label_for(style) if style.eink else m.small
    chips_h = cap(label) + m.gap * 2 + 4
    area, chips = stack(rect, [1.0, chips_h], gap=m.gap)
    cells = stack(area, [1.0] * len(view.readings), gap=m.gap, vertical=False)
    for r, cell in zip(view.readings, cells, strict=True):
        radius = min(cell.width / 2, (cell.height - cap(label) - m.gap) / 1.55) - 2
        cx, cy = cell.x + cell.width / 2, cell.y + radius + 2
        lo, hi = r.span
        fraction = None if r.value is None else max(0.0, min(1.0, (r.value - lo) / (hi - lo)))
        gauge(
            canvas,
            style,
            cx,
            cy,
            radius,
            fraction=fraction,
            color=r.colour,
            width=max(4.0, radius / 5),
        )
        size = max(label, round(radius * 0.55))
        draw_text(
            canvas,
            style,
            round(cx),
            round(cy + cap(size) / 2),
            r.text,
            size=size,
            weight="semibold",
            align=Align.CENTER,
        )
        below = min(cell.bottom, round(cy + radius * 0.85 + m.gap + cap(label)))
        draw_label(canvas, style, round(cx), below, r.label, size=label, align=Align.CENTER)
    x = chips.x
    base = chips.bottom - m.gap // 2
    for letter, level, colour in view.scales:
        text = f"{letter}{level if level is not None else '-'}"
        pad = max(3, label // 3)
        w = canvas.scaled_text_width(text, label, weight="semibold") + 2 * pad
        box = Rect(x, base - cap(label) - pad, w, cap(label) + 2 * pad)
        active = level is not None and level > 0
        with Pen(canvas, style, box.inset(-1, -1)) as pen:
            if style.eink:
                pen.rect(box, fill=style.text if active else None, outline=style.text, width=1.5)
            else:
                pen.rect(box, fill=colour if active else None, outline=colour, width=1.5, radius=2)
        ink = style.background if active else (style.text if style.eink else colour)
        draw_text(canvas, style, x + pad, base, text, size=label, color=ink, weight="semibold")
        x += w + m.gap
    words = " · ".join(
        t
        for t in (
            view.geomagnetic.capitalize() if view.geomagnetic else None,
            f"X-ray {view.xray}" if view.xray else None,
        )
        if t
    )
    if words and x < chips.right - m.em * 3:
        draw_fitted(
            canvas,
            style,
            x + m.gap,
            base,
            words,
            width=chips.right - x - m.gap,
            size=label,
            color=style.muted,
        )


def _bands(canvas: Canvas, style: Style, rect: Rect, view: HfView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.em
    row_h = (rect.height - cap(m.label_for(style)) - m.gap * 2) // max(1, len(view.bands))
    size = max(m.label_for(style), min(size, int(row_h / 1.6)))
    day_title = "Day · now" if view.daytime is True else "Day"
    night_title = "Night · now" if view.daytime is False else "Night"
    rows: list[list[Cell]] = []
    for band, day, night in view.bands:
        rows.append([f"{band} m", _level(day), _level(night)])
    table(
        canvas,
        style,
        rect,
        [
            HCol(1.0, title="Band"),
            HCol(1.0, Align.CENTER, day_title),
            HCol(1.0, Align.CENTER, night_title),
        ],
        rows,
        size=size,
        row_height=max(round(size * 1.3), min(round(size * 1.75), row_h)),
    )


def _level(level: int | None) -> HCell:
    if level is None:
        return HCell(None)
    return HCell(LEVEL_WORDS[level], LEVEL_EMPHASIS[level] if level != 2 else "good")  # noqa: PLR2004


def _kp(canvas: Canvas, style: Style, rect: Rect, view: HfView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    label = m.label_for(style) if style.eink else m.small
    plot = Rect(rect.x, rect.y + m.gap, rect.width, rect.height - cap(label) - m.gap * 2)
    with Pen(canvas, style, plot.inset(-2, -2)) as pen:
        for level in (5, 9):
            y = plot.bottom - 1 - level / 9 * (plot.height - 1)
            pen.dashed(
                (plot.x, y),
                (plot.right, y),
                style.text if style.eink else style.faint,
                width=1,
                dash=2,
                gap=4,
            )
        pen.line(
            [(plot.x, plot.bottom), (plot.right, plot.bottom)],
            style.text if style.eink else style.muted,
            1,
        )
    values = [kp for kp, _ in view.kp_history]
    if values:
        slot = Rect(plot.x, plot.y, plot.width, plot.height)
        for i, (kp, colour) in enumerate(view.kp_history):
            one: list[float | None] = [None] * len(values)
            one[i] = kp
            pattern = Pattern.CHECKER if kp < 5 else Pattern.SOLID  # noqa: PLR2004
            bar_chart(canvas, style, slot, one, hi=9.0, color=colour, gap=0.25, pattern=pattern)
    draw_text(canvas, style, plot.x, rect.bottom, "\u221224 h", size=label, color=style.muted)
    draw_text(
        canvas,
        style,
        plot.right,
        rect.bottom,
        "now",
        size=label,
        color=style.muted,
        align=Align.RIGHT,
    )
    draw_text(
        canvas,
        style,
        plot.x + plot.width // 2,
        rect.bottom,
        "storm ≥ 5",
        size=label,
        color=style.muted,
        align=Align.CENTER,
    )
