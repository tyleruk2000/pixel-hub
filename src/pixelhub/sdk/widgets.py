"""Small drawing widgets for information screens. Each draws inside a ``Rect``.

All are deterministic: no randomness, no clock reads (pass ``ctx.now`` where time
matters), integer coordinates.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PIL import Image

from pixelhub.render import RGB, Align, Bitmap, BitmapFont, Canvas
from pixelhub.sdk.screen import BAND, FAINT, LABEL, TEXT, Rect, fit_text

if TYPE_CHECKING:
    from datetime import datetime

MISSING = "--"
"""What a missing value shows. Never invent data."""


# -- text rows -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Row:
    """One key/value row; ``value=None`` renders ``--``."""

    label: str
    value: str | None
    color: RGB | None = None
    """Value colour; default primary text (or dim for a missing value)."""


def draw_rows(
    canvas: Canvas,
    rect: Rect,
    rows: Sequence[Row],
    *,
    label_font: BitmapFont,
    value_font: BitmapFont,
    row_height: int | None = None,
    label_width: int | None = None,
    gap: int = 3,
    label_color: RGB = LABEL,
) -> int:
    """Labels in one dim column, values left-aligned in the next, baselines shared.

    Returns how many rows fitted. ``label_width`` defaults to the widest label.
    """
    height = row_height or max(label_font.line_height, value_font.line_height) + 1
    width = label_width
    if width is None:
        width = max((label_font.text_width(r.label) for r in rows), default=0)
    value_x = rect.x + width + gap
    shown = 0
    for i, row in enumerate(rows):
        y = rect.y + i * height
        if y + max(label_font.line_height, value_font.line_height) > rect.bottom:
            break
        baseline = y + value_font.ascent
        canvas.text(rect.x, baseline - label_font.ascent, row.label, label_font, label_color)
        text = MISSING if row.value is None else row.value
        color = row.color or (FAINT if row.value is None else TEXT)
        text = fit_text(text, value_font, rect.right - value_x)
        canvas.text(value_x, y, text, value_font, color)
        shown += 1
    return shown


# -- tables --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Column:
    width: int
    """Pixels; 0 takes the remaining width."""
    align: Align = Align.LEFT


@dataclass(frozen=True, slots=True)
class Cell:
    text: str | None
    color: RGB | None = None


def page_index(now: datetime, seconds: float, count: int) -> int:
    """Which of ``count`` pages to show at ``now`` when flipping every ``seconds``."""
    if count <= 1:
        return 0
    return int(now.timestamp() // seconds) % count


def draw_table(
    canvas: Canvas,
    rect: Rect,
    columns: Sequence[Column],
    rows: Sequence[Sequence[str | Cell | None]],
    *,
    font: BitmapFont,
    row_height: int | None = None,
    page: int = 0,
    header: Sequence[str] | None = None,
    gap: int = 2,
    band: RGB | None = BAND,
    color: RGB = TEXT,
) -> int:
    """A table paged (never scrolled) to fit ``rect``, alternate rows on a faint band.

    With more than one page, a column of page dots sits at the right edge. Returns
    the number of pages, so callers can flip with ``page_index``.
    """
    height = row_height or font.line_height + 2
    top = rect.y
    if header is not None:
        top += height
    per_page = max(1, (rect.bottom - top) // height)
    pages = max(1, math.ceil(len(rows) / per_page))
    page %= pages
    width = rect.width - (3 if pages > 1 else 0)
    cells = Rect(rect.x, rect.y, width, rect.height).columns([c.width for c in columns], gap)
    inset = (height - font.line_height + 1) // 2

    def draw_cells(y: int, values: Sequence[str | Cell | None], ink: RGB) -> None:
        for column, cell, value in zip(columns, cells, values, strict=False):
            item = value if isinstance(value, Cell) else Cell(value)
            text = MISSING if item.text is None else item.text
            text = fit_text(text, font, cell.width)
            fg = item.color or (FAINT if item.text is None else ink)
            x = {
                Align.LEFT: cell.x,
                Align.CENTER: cell.x + cell.width // 2,
                Align.RIGHT: cell.right,
            }
            canvas.text(x[column.align], y + inset, text, font, fg, align=column.align)

    if header is not None:
        draw_cells(rect.y, header, LABEL)
    for i, row in enumerate(rows[page * per_page : (page + 1) * per_page]):
        y = top + i * height
        if band is not None and i % 2 == 1:
            canvas.rect(rect.x, y, width, height, band, filled=True)
        draw_cells(y, row, color)
    if pages > 1:
        draw_page_dots(canvas, rect.right - 1, top, pages, page)
    return pages


def draw_page_dots(canvas: Canvas, x: int, y: int, pages: int, page: int) -> None:
    """A vertical column of page dots; the current page is lit."""
    for i in range(pages):
        canvas.pixel(x, y + i * 2, TEXT if i == page else FAINT)


# -- bars, plots and arrows ----------------------------------------------------------------


def draw_progress(
    canvas: Canvas,
    rect: Rect,
    fraction: float | None,
    color: RGB,
    *,
    track: RGB = FAINT,
) -> None:
    """A horizontal bar 1-2 px tall; ``None`` (unknown) draws only the track."""
    canvas.rect(rect.x, rect.y, rect.width, rect.height, track, filled=True)
    if fraction is not None:
        filled = round(max(0.0, min(1.0, fraction)) * rect.width)
        canvas.rect(rect.x, rect.y, filled, rect.height, color, filled=True)


def _scale_y(value: float, lo: float, hi: float, rect: Rect) -> int:
    span = hi - lo or 1.0
    ratio = (value - lo) / span
    return rect.bottom - 1 - round(max(0.0, min(1.0, ratio)) * (rect.height - 1))


def draw_sparkline(
    canvas: Canvas,
    rect: Rect,
    values: Sequence[float | None],
    color: RGB,
    *,
    lo: float | None = None,
    hi: float | None = None,
) -> None:
    """A thin connected line, one sample per column step; ``None`` breaks the line."""
    known = [v for v in values if v is not None]
    if not known or rect.width < 2 or rect.height < 1:  # noqa: PLR2004
        return
    low = min(known) if lo is None else lo
    high = max(known) if hi is None else hi
    count = len(values)
    step = (rect.width - 1) / max(1, count - 1)
    previous: tuple[int, int] | None = None
    for i, value in enumerate(values):
        if value is None:
            previous = None
            continue
        x = rect.x + round(i * step)
        y = _scale_y(value, low, high, rect)
        if previous is not None:
            _line(canvas, previous, (x, y), color)
        else:
            canvas.pixel(x, y, color)
        previous = (x, y)


def draw_bars(
    canvas: Canvas,
    rect: Rect,
    values: Sequence[float | None],
    colors: Sequence[RGB] | RGB,
    *,
    hi: float,
    lo: float = 0.0,
    gap: int = 1,
    track: RGB | None = None,
) -> None:
    """Vertical bars filling ``rect`` evenly; ``None`` leaves an empty slot."""
    count = len(values)
    if count == 0:
        return
    palette = _palette(colors, count)
    width = max(1, (rect.width - gap * (count - 1)) // count)
    for i, value in enumerate(values):
        x = rect.x + i * (width + gap)
        if track is not None:
            canvas.rect(x, rect.y, width, rect.height, track, filled=True)
        if value is None:
            continue
        top = _scale_y(value, lo, hi, rect)
        canvas.rect(x, top, width, rect.bottom - top, palette[i], filled=True)


def _palette(colors: Sequence[RGB] | RGB, count: int) -> list[RGB]:
    if len(colors) == 3 and all(isinstance(c, int) for c in colors):  # noqa: PLR2004
        single: RGB = colors  # type: ignore[assignment]
        return [single] * count
    return [c for c in colors if not isinstance(c, int)]


def _line(canvas: Canvas, start: tuple[int, int], end: tuple[int, int], color: RGB) -> None:
    """Bresenham line, both ends included."""
    (x0, y0), (x1, y1) = start, end
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        canvas.pixel(x0, y0, color)
        if x0 == x1 and y0 == y1:
            return
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def _polar(cx: int, cy: int, radius: float, degrees: float) -> tuple[int, int]:
    """Compass bearing (0 = up/north, clockwise) to pixel coordinates."""
    rad = math.radians(degrees)
    return cx + round(radius * math.sin(rad)), cy - round(radius * math.cos(rad))


def draw_compass(
    canvas: Canvas,
    cx: int,
    cy: int,
    radius: int,
    direction_from: float | None,
    *,
    color: RGB,
    ring: RGB | None = FAINT,
) -> None:
    """A wind arrow on a dotted compass ring, centred on (cx, cy).

    ``direction_from`` is the meteorological direction (where the wind comes from,
    degrees true); the arrow points downwind, the way the air moves. ``None``
    (calm or variable) draws a centre dot only. North is marked by a brighter tick.
    """
    if ring is not None:
        for bearing in range(0, 360, 45):
            canvas.pixel(*_polar(cx, cy, radius, bearing), LABEL if bearing == 0 else ring)
    if direction_from is None:
        canvas.pixel(cx, cy, color)
        return
    to = (direction_from + 180.0) % 360.0
    length = radius - 1
    head = _polar(cx, cy, length, to)
    tail = _polar(cx, cy, length, direction_from)
    _line(canvas, tail, head, color)
    barb = max(2.0, length * 0.6)
    for side in (-35.0, 35.0):
        bx, by = (
            head[0] - barb * math.sin(math.radians(to + side)),
            head[1] + barb * math.cos(math.radians(to + side)),
        )
        _line(canvas, head, (round(bx), round(by)), color)


# -- pixel art -----------------------------------------------------------------------------


class PixelArt:
    """A small multi-colour sprite written as text, e.g.::

        SUN = PixelArt(["..y..", ".yyy.", "yyyyy", ".yyy.", "..y.."], {"y": (255, 200, 0)})

    ``.`` and space are transparent; every other character must be in ``palette``.
    One colour layer is kept as a 1-bit ``Bitmap`` per character, so drawing is a
    few blits.
    """

    __slots__ = ("_layers", "height", "width")

    def __init__(self, rows: Sequence[str], palette: Mapping[str, RGB]) -> None:
        if not rows or not rows[0]:
            raise ValueError("pixel art needs at least one non-empty row")
        self.width = len(rows[0])
        self.height = len(rows)
        if any(len(row) != self.width for row in rows):
            raise ValueError("pixel art rows must all have the same length")
        used = {ch for row in rows for ch in row} - {".", " "}
        unknown = sorted(used - set(palette))
        if unknown:
            raise ValueError(f"pixel art uses characters missing from the palette: {unknown}")
        self._layers: list[tuple[Bitmap, RGB]] = []
        for ch in sorted(used):
            mask = Image.new("1", (self.width, self.height), 0)
            mask.putdata([1 if c == ch else 0 for row in rows for c in row])
            self._layers.append((Bitmap(mask), palette[ch]))

    @classmethod
    def mono(cls, rows: Sequence[str], color: RGB, on: str = "#") -> PixelArt:
        """One-colour art from ``#``/``.`` rows."""
        return cls([row.replace(on, "x") for row in rows], {"x": color})

    def draw(self, canvas: Canvas, x: int, y: int, scale: int = 1) -> None:
        for bitmap, color in self._layers:
            canvas.blit(bitmap, x, y, color, scale)
