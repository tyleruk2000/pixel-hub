"""The frame shown in place of an app whose render or start-up failed."""

from __future__ import annotations

from pixelhub.render import Align, Bitmap, Canvas, load_font
from pixelhub.render.color import RED, scale

_WARNING = Bitmap.from_rows(
    [
        "...#...",
        "..#.#..",
        "..#.#..",
        ".#.#.#.",
        ".#...#.",
        "#..#..#",
        "#######",
    ]
)
_BORDER = scale(RED, 0.5)
_LABEL = scale(RED, 0.6)


def render_error_card(width: int, height: int, app_id: str) -> Canvas:
    """A dim red frame with a warning sign, ``ERROR`` and the app id, as space allows."""
    canvas = Canvas(width, height)
    canvas.rect(0, 0, width, height, _BORDER)
    title, label = load_font("5x8"), load_font("tom-thumb")
    rows: list[int] = [_WARNING.height + 2, title.line_height]
    if label.text_width(app_id) <= width - 4:
        rows.append(label.line_height)
    while sum(rows) > height - 2 and len(rows) > 1:
        rows.pop()
    y = (height - sum(rows)) // 2
    canvas.blit(_WARNING, (width - _WARNING.width) // 2, y, RED)
    y += rows[0]
    if len(rows) > 1:
        canvas.text(width // 2, y, "ERROR", title, RED, align=Align.CENTER)
        y += rows[1]
    if len(rows) > 2:  # noqa: PLR2004
        canvas.text(width // 2, y, app_id, label, _LABEL, align=Align.CENTER)
    return canvas
