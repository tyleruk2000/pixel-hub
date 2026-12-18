"""The radio apps' native page for e-paper and colour screens: a station/node table, a
map of what was heard around home with range rings, and the latest messages.

Apps build a ``RadioPage`` from their own data; nothing here knows about APRS or
mesh networks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.render import Align
from pixelhub.sdk.charts import Polar, polar_grid
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, width_of
from pixelhub.sdk.labels import LabelRequest, place_labels
from pixelhub.sdk.page import draw_page_notice, section_label
from pixelhub.sdk.panels import HCol, panel, stack, table
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from pixelhub.apps.radio_common import Fix
    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.panels import Cell

MAX_LABELS = 8
NARROW_TABLE_EM = 27
MIN_COLUMNS = 4


@dataclass(frozen=True, slots=True)
class MapPoint:
    fix: Fix
    label: str
    colour: RGB
    strong: bool = False


@dataclass(frozen=True, slots=True)
class PageMessage:
    head: str
    """``SIM2 → M0ABC · 4 min``."""
    text: str | None
    """None: hidden for privacy."""
    strong: bool = False


@dataclass(frozen=True, slots=True)
class RadioPage:
    table_title: str
    columns: tuple[HCol, ...]
    rows: tuple[tuple[Cell, ...], ...]
    empty_table: str
    map_title: str
    points: tuple[MapPoint, ...]
    range_km: float
    ring_labels: tuple[str, str]
    has_home: bool
    messages_title: str
    messages: tuple[PageMessage, ...]
    empty_messages: str


def draw(canvas: Canvas, style: Style, body: Rect, page: RadioPage) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    if m.tall:
        top, plot, msgs = stack(body, [0.42, 0.36, 0.22], gap=m.gap * 2)
    elif m.wide:
        top, plot, msgs = stack(body, [0.44, 0.24, 0.32], gap=m.gap * 3, vertical=False)
    else:
        upper, msgs = stack(body, [0.7, 0.3], gap=m.gap * 2)
        top, plot = stack(upper, [0.6, 0.4], gap=m.gap * 3, vertical=False)
    _table(canvas, style, _box(canvas, style, top, page.table_title), page)
    _map(canvas, style, _box(canvas, style, plot, page.map_title), page)
    _messages(canvas, style, _box(canvas, style, msgs, page.messages_title), page)


def _box(canvas: Canvas, style: Style, rect: Rect, title: str) -> Rect:
    if not style.eink:
        return panel(canvas, style, rect, title=title)
    y = section_label(canvas, style, rect.x, rect.y, title, width=rect.width)
    return Rect(rect.x, y, rect.width, rect.bottom - y)


def _table(canvas: Canvas, style: Style, rect: Rect, page: RadioPage) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    if not page.rows:
        draw_page_notice(canvas, style, rect, page.empty_table)
        return
    size = m.label_for(style) if style.eink else m.small + 1
    columns, rows = list(page.columns), [list(r) for r in page.rows]
    if rect.width < size * NARROW_TABLE_EM and len(columns) > MIN_COLUMNS:
        columns, rows = columns[:-1], [r[:-1] for r in rows]  # drop the path/detail column
    table(
        canvas,
        style,
        rect,
        columns,
        rows,
        size=size,
        row_height=round(size * 1.7),
    )


def _map(canvas: Canvas, style: Style, rect: Rect, page: RadioPage) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    if not page.has_home:
        draw_page_notice(canvas, style, rect, "Set your location", ["Settings → Location"])
        return
    plot = Polar.fit(rect, inset=m.gap)
    polar_grid(canvas, style, plot, [(0.5, page.ring_labels[0]), (1.0, page.ring_labels[1])])
    size = m.label_for(style) if style.eink else m.small
    # Reserve the compass and the two lower-right captions drawn by polar_grid.
    obstacles = [Rect(round(plot.cx) - size, round(plot.cy - plot.r) - size, 4 * size, 2 * size)]
    for fraction, label in zip((0.5, 1.0), page.ring_labels, strict=True):
        x, y = plot.xy(160, fraction)
        obstacles.append(Rect(round(x), round(y), width_of(label, size, "semibold") + 6, size + 4))
    obstacles.append(Rect(round(plot.cx) - 4, round(plot.cy) - 4, 9, 9))
    contacts: list[tuple[MapPoint, float, float]] = []
    with Pen(canvas, style, rect) as pen:
        pen.dot(plot.cx, plot.cy, max(2.0, m.em / 6), style.text)
        for point in sorted(page.points, key=lambda p: p.strong):
            fraction = min(1.0, point.fix.km / page.range_km) if page.range_km > 0 else 1.0
            x, y = plot.xy(point.fix.bearing, fraction)
            radius = max(2.5, m.em / (4 if point.strong else 5.5))
            # Every station is an obstacle, including those below the label limit.
            pad = round(radius) + 1
            obstacles.append(Rect(round(x) - pad, round(y) - pad, 2 * pad + 1, 2 * pad + 1))
            contacts.append((point, x, y))
            colour = style.signal(point.colour)
            if style.eink and not point.strong:
                pen.circle(x, y, radius, outline=style.text, width=1.5)
            else:
                pen.dot(x, y, radius, colour)
    labelled = sorted(contacts, key=lambda item: not item[0].strong)[:MAX_LABELS]
    requests = [
        LabelRequest(x, y, width_of(point.label, size, "semibold") + 6, size + 4)
        for point, x, y in labelled
    ]
    boxes = place_labels(requests, rect, gap=round(m.em / 4) + 3, obstacles=obstacles)
    for (point, _, _), box in zip(labelled, boxes, strict=True):
        if box is None:
            continue
        # Knock out grid lines behind the glyphs, especially on one-bit paper.
        canvas.rect(box.x, box.y, box.width, box.height, style.panel, filled=True)
        draw_text(
            canvas,
            style,
            box.x + 3,
            box.y + cap(size) + 2,
            point.label,
            size=size,
            weight="semibold",
            color=style.text if style.eink or point.strong else style.muted,
        )


def _messages(canvas: Canvas, style: Style, rect: Rect, page: RadioPage) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small + 1
    if not page.messages:
        draw_text(
            canvas,
            style,
            rect.x,
            rect.y + cap(size) + m.gap,
            page.empty_messages,
            size=size,
            color=style.muted,
        )
        return
    line = round(size * 1.5)
    rows = max(1, (rect.height + line - cap(size)) // line)
    two_line = rows >= 2 * min(len(page.messages), 2)
    y = rect.y + cap(size) + m.gap // 2
    for message in page.messages:
        if y > rect.bottom - 2 or (two_line and y + line > rect.bottom - 2):
            break
        text = message.text if message.text is not None else "Text hidden (privacy)"
        ink = style.text if message.strong or style.eink else style.muted
        head_w = width_of(message.head, size, "semibold") + m.gap * 2
        draw_fitted(
            canvas,
            style,
            rect.x,
            y,
            message.head,
            width=rect.width,
            size=size,
            weight="semibold",
            color=ink,
        )
        if two_line:
            y += line
            x, width = rect.x, rect.width
        else:
            x, width = rect.x + head_w, rect.width - head_w
        if width > size * 3:
            draw_fitted(
                canvas,
                style,
                x,
                y,
                text,
                width=width,
                size=size,
                color=style.text if message.text is not None else style.muted,
            )
        y += line + (m.gap // 2 if two_line else 0)


__all__ = ["Align", "HCol", "MapPoint", "PageMessage", "RadioPage", "draw"]
