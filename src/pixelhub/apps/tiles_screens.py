"""Drawing tiles: a grid of cells, each a small label and its value in one of six
styles (value, sparkline, gauge, ring, indicator, text). Integer coordinates and
bitmap fonts only; colour carries the threshold level; missing data is ``--``."""

from __future__ import annotations

from collections.abc import Sequence

from PIL import ImageDraw

from pixelhub.apps.tiles_model import Level, Reading
from pixelhub.render import RGB, Align, BitmapFont, Canvas, load_font
from pixelhub.sdk.data import DataState
from pixelhub.sdk.screen import (
    ACCENT,
    ALERT,
    CAUTION,
    FAINT,
    GOOD,
    LABEL,
    STALE,
    TEXT,
    WIDE_MARGIN_MIN_WIDTH,
    Rect,
    fit_text,
    frame_layout,
)
from pixelhub.sdk.widgets import MISSING, draw_progress, draw_sparkline

VALUE_FONTS = ("9x18B", "7x13B", "6x10", "5x8", "4x6")
LEVEL_COLOR: dict[Level, RGB] = {"none": TEXT, "good": GOOD, "caution": CAUTION, "alert": ALERT}
SMALL_SCREEN_TILES = 2


def chunk_size(width: int, height: int) -> int:
    """Tiles per screen: a page is split into screens of this many on small displays."""
    if width < WIDE_MARGIN_MIN_WIDTH or frame_layout(width, height).compact:
        return SMALL_SCREEN_TILES
    return 6


def grid(body: Rect, count: int) -> list[Rect]:
    """Cells for ``count`` tiles, 1 px apart: one, a row of 2-3, or two rows of 2-3."""
    if count <= 0:
        return []
    columns = count if count <= 3 else (2 if count == 4 else 3)  # noqa: PLR2004
    rows = 1 if count <= 3 else 2  # noqa: PLR2004
    cells: list[Rect] = []
    for row in body.rows(rows, gap=1):
        width = (row.width - (columns - 1)) // columns
        cells.extend(row.columns([width] * (columns - 1) + [0], gap=1))
    return cells[:count]


def _separators(canvas: Canvas, body: Rect, cells: Sequence[Rect]) -> None:
    for cell in cells:
        if cell.right < body.right:
            canvas.vline(cell.right, cell.y + 1, cell.height - 2, FAINT)
        if cell.bottom < body.bottom:
            canvas.hline(cell.x + 1, cell.bottom, cell.width - 2, FAINT)


def draw_tiles(canvas: Canvas, body: Rect, readings: Sequence[Reading]) -> None:
    """Cells, separators and every tile; values on one screen share one font size."""
    cells = [cell.inset(1, 0) for cell in grid(body, len(readings))]
    _separators(canvas, body, grid(body, len(readings)))
    layouts = [_layout(cell, reading) for cell, reading in zip(cells, readings, strict=True)]
    smallest = 0
    for (_, value_rect, _), reading in zip(layouts, readings, strict=True):
        if reading.kind == "text":
            continue
        font = _fit_value(_shown(reading), _unit(reading), value_rect.width, value_rect.height)
        smallest = max(smallest, VALUE_FONTS.index(font.name) if font.name in VALUE_FONTS else 0)
    fonts = VALUE_FONTS[smallest:]
    for cell, layout, reading in zip(cells, layouts, readings, strict=True):
        draw_cell(canvas, cell, reading, layout, fonts)


def _shown(reading: Reading) -> str:
    return reading.text if reading.text is not None else MISSING


def _unit(reading: Reading) -> str:
    return reading.unit if reading.kind != "indicator" else "XX"  # room for the dot


def _layout(rect: Rect, reading: Reading) -> tuple[bool, Rect, Rect]:
    """(label shown?, value rectangle, the rest of the cell: plot or bar)."""
    has_label = bool(reading.label) and rect.height >= 16  # noqa: PLR2004
    top = 7 if has_label else 0
    area = Rect(rect.x, rect.y + top, rect.width, max(0, rect.height - top))
    if reading.kind == "sparkline":
        plot = max(4, area.height // 2 - 1)
        return (
            has_label,
            Rect(area.x, area.y, area.width, area.height - plot - 1),
            Rect(area.x, area.bottom - plot, area.width, plot),
        )
    if reading.kind == "ring" and reading.fraction is not None and area.width >= 18:  # noqa: PLR2004
        size = min(area.height, area.width * 2 // 5)
        dial, value = area.columns([size, 0], gap=2)
        return has_label, value, dial
    if reading.kind == "gauge":
        bar = 2 if area.height >= 12 else 1  # noqa: PLR2004
        return (
            has_label,
            Rect(area.x, area.y, area.width, area.height - bar - 1),
            Rect(area.x, area.bottom - bar, area.width, bar),
        )
    return has_label, area, Rect(area.x, area.bottom, area.width, 0)


def value_color(reading: Reading) -> RGB:
    if reading.state is DataState.STALE:
        return LABEL
    if reading.text is None or reading.state > DataState.STALE:
        return FAINT
    if reading.color is not None:
        return reading.color
    return LEVEL_COLOR[reading.level]


def _fit_value(
    text: str, unit: str, width: int, height: int, fonts: Sequence[str] = VALUE_FONTS
) -> BitmapFont:
    """The largest font whose digits (ink, not line height) fit with the unit."""
    tiny = load_font("4x6")
    unit_width = tiny.text_width(unit) + 1 if unit else 0
    for name in fonts:
        font = load_font(name)
        if font.text_width(text) + unit_width <= width and _ink(font)[1] <= height:
            return font
    return load_font(fonts[-1])


def _ink(font: BitmapFont) -> tuple[int, int]:
    """Top offset and height of digits in ``font`` (fonts carry space above caps)."""
    box = font.ink_box("0123456789")
    return (box.top, box.height) if box else (0, font.line_height)


def draw_value(
    canvas: Canvas,
    rect: Rect,
    text: str,
    unit: str,
    color: RGB,
    *,
    fonts: Sequence[str] = VALUE_FONTS,
) -> None:
    """Value and unit centred in ``rect``, in the largest of ``fonts`` that fits."""
    font = _fit_value(text, unit, rect.width, rect.height, fonts)
    tiny = load_font("4x6")
    top, ink = _ink(font)
    unit_width = tiny.text_width(unit) + 1 if unit else 0
    total = font.text_width(text) + unit_width
    x = rect.x + max(0, (rect.width - total) // 2)
    y = rect.y + max(0, (rect.height - ink) // 2) - top
    x += canvas.text(x, y, fit_text(text, font, rect.width), font, color)
    if unit:
        unit_top, unit_ink = _ink(tiny)
        canvas.text(x + 1, y + top + ink - unit_ink - unit_top, unit, tiny, LABEL)


def draw_cell(
    canvas: Canvas,
    rect: Rect,
    reading: Reading,
    layout: tuple[bool, Rect, Rect] | None = None,
    fonts: Sequence[str] = VALUE_FONTS,
) -> None:
    if rect.width <= 0 or rect.height <= 0:
        return
    has_label, value_rect, extra = layout or _layout(rect, reading)
    if has_label:
        tiny = load_font("4x6")
        canvas.text(rect.x, rect.y, fit_text(reading.label.upper(), tiny, rect.width), tiny, LABEL)
    text = _shown(reading)
    color = value_color(reading)
    if reading.kind == "text":
        _draw_text(
            canvas,
            Rect(value_rect.x, value_rect.y, value_rect.width, value_rect.height),
            text,
            color,
        )
        return
    if reading.kind == "indicator":
        _draw_indicator(canvas, value_rect, text, color, fonts)
        return
    if reading.kind == "ring":
        _draw_ring(canvas, extra, value_rect, reading, color, fonts=fonts)
        return
    draw_value(canvas, value_rect, text, reading.unit, color, fonts=fonts)
    live = reading.state is DataState.OK
    if reading.kind == "sparkline":
        values = list(reading.history)
        if len(values) >= 2:  # noqa: PLR2004
            draw_sparkline(canvas, extra, values[-extra.width :], ACCENT if live else STALE)
        else:
            canvas.hline(extra.x, extra.bottom - 1, extra.width, FAINT)
    elif reading.kind == "gauge":
        fill = LEVEL_COLOR[reading.level] if reading.level != "none" else ACCENT
        fraction = reading.fraction if reading.state <= DataState.STALE else None
        draw_progress(canvas, extra, fraction, fill if live else STALE)


def _draw_ring(
    canvas: Canvas, dial: Rect, area: Rect, reading: Reading, color: RGB, *, fonts: Sequence[str]
) -> None:
    if dial.height and reading.fraction is not None:
        size = dial.width
        top = dial.y + (dial.height - size) // 2
        box = dial.x, top, dial.right - 1, top + size - 1
        stroke = max(2, size // 8)
        ink = ACCENT if reading.level == "none" else color
        painter = ImageDraw.Draw(canvas.image)
        painter.ellipse(box, outline=FAINT, width=stroke)
        if reading.fraction:
            painter.arc(
                box,
                -90,
                -90 + 360 * reading.fraction,
                fill=ink if reading.state is DataState.OK else STALE,
                width=stroke,
            )
    # Never truncate significant digits or let a long unit bleed into the next cell.
    text = _shown(reading)
    tiny = load_font("4x6")
    if tiny.text_width(text) > area.width:
        text = MISSING
    unit = (
        reading.unit
        if text != MISSING and tiny.text_width(text + reading.unit) + 1 <= area.width
        else ""
    )
    draw_value(canvas, area, text, unit, color, fonts=fonts)


def _draw_indicator(
    canvas: Canvas, area: Rect, text: str, color: RGB, fonts: Sequence[str]
) -> None:
    """A lit square and the state; the square goes when the text needs the room."""
    font = _fit_value(text, "", max(1, area.width - 8), area.height, fonts)
    top, ink = _ink(font)
    size = 5 if ink >= 7 else 3  # noqa: PLR2004
    dot = size + 3
    if font.text_width(text) + dot > area.width:
        font = _fit_value(text, "", area.width, area.height, VALUE_FONTS)
        top, ink = _ink(font)
        dot = 0
    total = dot + font.text_width(text)
    x = area.x + max(0, (area.width - total) // 2)
    y = area.y + max(0, (area.height - ink) // 2)
    if dot:
        canvas.rect(x, y + (ink - size) // 2, size, size, color, filled=True)
    canvas.text(x + dot, y - top, fit_text(text, font, area.width - dot), font, color)


def wrap(text: str, font: BitmapFont, width: int, lines: int) -> list[str]:
    words = text.split()
    out: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if font.text_width(candidate) <= width or not current:
            current = candidate
            continue
        out.append(current)
        current = word
        if len(out) == lines:
            break
    if current and len(out) < lines:
        out.append(current)
    return [fit_text(line, font, width) for line in out[:lines]]


def _draw_text(canvas: Canvas, area: Rect, text: str, color: RGB) -> None:
    for name in ("6x10", "5x8", "4x6"):
        font = load_font(name)
        lines = max(1, area.height // font.line_height)
        wrapped = wrap(text.upper(), font, area.width, lines)
        if " ".join(wrapped).replace("  ", " ") == " ".join(text.upper().split()) or name == "4x6":
            break
    height = len(wrapped) * font.line_height
    y = area.y + max(0, (area.height - height) // 2)
    for line in wrapped:
        canvas.text(area.x + area.width // 2, y, line, font, color, align=Align.CENTER)
        y += font.line_height
