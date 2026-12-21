"""Layout and building blocks for high-resolution pages: stacks, grids, panels, value
tiles and tables, in both styles (see ``hires.Style``).

Paper: no fills, hairline rules, hierarchy from type alone; tables are ruled.
Colour: near-black panels with hairline borders; tables have faint banded rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pixelhub.render import Align
from pixelhub.sdk.hires import (
    Metrics,
    Style,
    cap,
    draw_fitted,
    draw_label,
    draw_text,
    ellipsize,
    fit_size,
    weight_for,
    width_of,
)
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.render import RGB, Canvas
    from pixelhub.render.typeface import Weight

Size = int | float
"""In ``stack``: an int is pixels, a float is a share of what is left."""


def stack(rect: Rect, sizes: Sequence[Size], *, gap: int = 0, vertical: bool = True) -> list[Rect]:
    """Split ``rect`` into a column (``vertical``) or row of parts: fixed pixels or shares."""
    total = rect.height if vertical else rect.width
    fixed = sum(s for s in sizes if isinstance(s, int)) + gap * (len(sizes) - 1)
    shares = sum(s for s in sizes if isinstance(s, float)) or 1.0
    free = max(0, total - fixed)
    out: list[Rect] = []
    pos = rect.y if vertical else rect.x
    for i, s in enumerate(sizes):
        length = s if isinstance(s, int) else int(free * s / shares)
        if i == len(sizes) - 1 and isinstance(s, float):
            length = (rect.bottom if vertical else rect.right) - pos
        out.append(
            Rect(rect.x, pos, rect.width, length)
            if vertical
            else Rect(pos, rect.y, length, rect.height)
        )
        pos += length + gap
    return out


def grid(rect: Rect, columns: int, rows: int, *, gap: int = 0) -> list[Rect]:
    """``columns`` x ``rows`` equal cells, row by row."""
    cells = []
    for row in stack(rect, [1.0] * rows, gap=gap):
        cells.extend(stack(row, [1.0] * columns, gap=gap, vertical=False))
    return cells


def panel(canvas: Canvas, style: Style, rect: Rect, *, title: str | None = None) -> Rect:
    """A card: a near-black panel with a hairline border (colour) or a titled hairline
    section (paper). Returns the inner rectangle."""
    m = Metrics.of(canvas.width, canvas.height)
    pad = max(4, m.gap)
    top = rect.y
    if not style.eink:
        with Pen(canvas, style, rect) as pen:
            pen.rect(rect, fill=style.panel, outline=style.border, radius=max(2, m.em // 6))
        top += pad
    if title:
        size = m.label_for(style) if style.eink else m.small
        draw_label(
            canvas,
            style,
            rect.x + (pad if not style.eink else 0),
            top + cap(size),
            title,
            size=size,
        )
        top += cap(size) + pad
    inset = pad if not style.eink else 0
    return Rect(rect.x + inset, top, rect.width - 2 * inset, rect.bottom - top - inset)


def value_tile(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    label: str,
    value: str | None,
    *,
    unit: str = "",
    sub: str | None = None,
    color: RGB | None = None,
    framed: bool = True,
) -> None:
    """A labelled reading: small label on top, the value as large as fits, optional unit
    and one line beneath. ``None`` shows ``--``."""
    m = Metrics.of(canvas.width, canvas.height)
    inner = panel(canvas, style, rect) if framed else rect
    label_size = m.label_for(style) if style.eink else m.small
    y = inner.y + cap(label_size)
    draw_label(canvas, style, inner.x, y, label, size=label_size)
    sub_size = label_size
    sub_room = (cap(sub_size) + m.gap // 2) if sub else 0
    room_h = inner.bottom - y - m.gap // 2 - sub_room
    text = value if value is not None else "--"
    size = fit_size(text, inner.width, max_size=round(m.em * 3), max_cap=room_h, weight="semibold")
    unit_size = 0
    while unit and size > label_size:
        unit_size = max(label_size, round(size * 0.42))
        used = width_of(text, size, "semibold") + m.gap // 3 + width_of(unit, unit_size)
        if used <= inner.width:
            break
        size -= 1
    base = y + m.gap // 2 + cap(size) + max(0, (room_h - cap(size)) // 3)
    ink = style.text if value is not None else style.faint
    x_end = inner.x + draw_text(
        canvas, style, inner.x, base, text, size=size, color=color or ink, weight="semibold"
    )
    if unit:
        draw_text(canvas, style, x_end + m.gap // 3, base, unit, size=unit_size, color=style.muted)
    if sub:
        shown = ellipsize(sub, sub_size, inner.width, weight_for(style, sub_size, "regular"))
        draw_text(canvas, style, inner.x, inner.bottom, shown, size=sub_size, color=style.muted)


# -- tables ----------------------------------------------------------------------------------

Emphasis = Literal["normal", "strong", "muted", "good", "caution", "alert", "inverse", "struck"]


@dataclass(frozen=True, slots=True)
class HCol:
    """A table column: ``width`` pixels, or a share of what is left (float)."""

    width: Size
    align: Align = Align.LEFT
    title: str = ""


@dataclass(frozen=True, slots=True)
class HCell:
    text: str | None
    emphasis: Emphasis = "normal"


Cell = str | HCell | None


def _cell(value: Cell) -> HCell:
    return value if isinstance(value, HCell) else HCell(value)


def table(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    columns: Sequence[HCol],
    rows: Sequence[Sequence[Cell]],
    *,
    size: int | None = None,
    row_height: int | None = None,
    header: bool = True,
    weights: Sequence[Weight] | None = None,
) -> int:
    """Rows of cells under an optional header: banded (colour) or ruled (paper). Cells
    that do not fit are ellipsized; ``None`` shows ``--``. Returns how many rows fitted.

    Emphasis: ``strong`` (semibold), ``muted``, ``good``/``caution``/``alert`` (colour on
    screens, semibold on paper), ``inverse`` (a filled block: paper's red), ``struck``
    (a line through: cancelled)."""
    m = Metrics.of(canvas.width, canvas.height)
    text_size = size or m.em
    height = row_height or round(text_size * 1.75)
    pad = max(4, m.gap // 2)
    widths = stack(rect, [c.width for c in columns], gap=pad * 2, vertical=False)
    y = rect.y
    if header and any(c.title for c in columns):
        label = m.label_for(style) if style.eink else m.small
        for col, box in zip(columns, widths, strict=True):
            x = _aligned_x(box, col.align)
            draw_label(canvas, style, x, y + cap(label), col.title, size=label, align=col.align)
        y += cap(label) + pad
        canvas.rect(
            rect.x,
            y,
            rect.width,
            1 if not style.eink else 2,
            style.text if style.eink else style.border,
            filled=True,
        )
        y += pad // 2
    fitted = 0
    for r, row in enumerate(rows):
        if y + height > rect.bottom + 1:
            break
        if not style.eink and r % 2 == 1:
            canvas.rect(rect.x - pad, y, rect.width + 2 * pad, height, style.panel, filled=True)
        baseline = y + (height + cap(text_size)) // 2
        for c, (col, box) in enumerate(zip(columns, widths, strict=True)):
            value = _cell(row[c] if c < len(row) else None)
            weight = weights[c] if weights is not None else "regular"
            _draw_cell(
                canvas, style, box, baseline, value, size=text_size, align=col.align, weight=weight
            )
        y += height
        if style.eink and r < len(rows) - 1:
            canvas.hline(rect.x, y - 1, rect.width, style.text)
        fitted += 1
    return fitted


def _aligned_x(box: Rect, align: Align) -> int:
    if align is Align.RIGHT:
        return box.right
    if align is Align.CENTER:
        return box.x + box.width // 2
    return box.x


def _draw_cell(
    canvas: Canvas,
    style: Style,
    box: Rect,
    baseline: int,
    cell: HCell,
    *,
    size: int,
    align: Align,
    weight: Weight,
) -> None:
    text = cell.text if cell.text is not None else "--"
    e = cell.emphasis
    if cell.text is None:
        color: RGB = style.faint
    elif e in {"good", "caution", "alert"}:
        color = style.tone(e)
    elif e == "muted":
        color = style.muted
    else:
        color = style.text
    if e in {"strong", "inverse"} or (style.eink and e in {"caution", "alert"}):
        weight = "semibold"
    shown = ellipsize(text, size, box.width, weight_for(style, size, weight))
    x = _aligned_x(box, align)
    w = width_of(shown, size, weight_for(style, size, weight))
    left = x - (w if align is Align.RIGHT else w // 2 if align is Align.CENTER else 0)
    if e == "inverse":
        pad = max(2, size // 5)
        block = style.text if style.eink else style.alert
        canvas.rect(
            left - pad,
            baseline - cap(size) - pad,
            w + 2 * pad,
            cap(size) + 2 * pad,
            block,
            filled=True,
        )
        color = style.background
    draw_text(canvas, style, x, baseline, shown, size=size, color=color, weight=weight, align=align)
    if e == "struck":
        thick = 2 if style.eink else 1
        canvas.rect(
            left - 1, baseline - cap(size) // 2 - thick // 2, w + 2, thick, color, filled=True
        )


def big_number(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    text: str,
    *,
    max_size: int,
    color: RGB | None = None,
    align: Align = Align.LEFT,
) -> int:
    """``text`` as large as fits ``rect`` (semibold), vertically centred; returns its size."""
    size = fit_size(text, rect.width, max_size=max_size, max_cap=rect.height, weight="semibold")
    baseline = rect.y + (rect.height + cap(size)) // 2
    x = _aligned_x(rect, align)
    draw_fitted(
        canvas,
        style,
        x,
        baseline,
        text,
        width=rect.width,
        size=size,
        color=color,
        weight="semibold",
        align=align,
    )
    return size
