"""The aircraft app's ``split_flap`` view: a departures-hall board for the aircraft
overhead. Flight, destination and origin in big flap cells, then the readings as
flap rows; fields pack into rows on a shared cell grid, wrapping on narrow screens.
On colour screens changed values flip (see ``sdk.flaps``); paper is static.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_hires import Scene, altitude, distance, speed
from pixelhub.sdk.flaps import draw_flaps
from pixelhub.sdk.hires import Metrics, cap, draw_label
from pixelhub.sdk.screen import Rect

if TYPE_CHECKING:
    from pixelhub.apps.aircraft_sky import Sighting
    from pixelhub.render import Canvas
    from pixelhub.sdk.flaps import FlapBoard

CELL_ASPECT = 0.74
"""Cell width / height."""


@dataclass(frozen=True, slots=True)
class Field:
    label: str
    text: str
    cells: int
    """Cells it needs (its longest sensible value)."""


def fields(scene: Scene, s: Sighting) -> list[Field]:
    a = s.aircraft
    route = s.route
    out = [Field("Flight", s.label, 8)]
    if route is not None:
        out.append(Field("To", (route.destination.city or route.destination.code), 12))
        out.append(Field("From", (route.origin.city or route.origin.code), 12))
    alt = altitude(s, scene.units)
    unit = "FT" if scene.units == "imperial" else "M"
    out.append(
        Field(
            "Altitude",
            f"{alt.replace(',', '')} {unit}" if alt and alt != "Ground" else (alt or "--"),
            8,
        )
    )
    out.append(Field("Speed", f"{speed(s, coarse=scene.coarse) or '--'} KT", 6))
    out.append(
        Field("Distance", distance(s.distance_km, scene.units, coarse=scene.coarse).upper(), 7)
    )
    out.append(Field("Type", a.type_code or "--", 4))
    if a.registration:
        out.append(Field("Reg", a.registration, 7))
    return out


def pack(items: list[Field], columns: int) -> list[list[tuple[Field, int]]]:
    """Fields into rows of at most ``columns`` cells (one cell of gap between fields);
    the last field of a row takes what is left. Each item gets at least its text."""
    rows: list[list[tuple[Field, int]]] = []
    row: list[tuple[Field, int]] = []
    used = 0
    for f in items:
        need = min(columns, max(f.cells, len(f.text)) if len(f.text) <= columns else columns)
        extra = 1 if row else 0
        if row and used + extra + need > columns:
            rows.append(row)
            row, used, extra = [], 0, 0
        row.append((f, need))
        used += extra + need
    if row:
        rows.append(row)
    for r in rows:
        spare = columns - (sum(n for _, n in r) + len(r) - 1)
        f, n = r[-1]
        r[-1] = (f, n + max(0, spare))
    return rows


def draw_board(canvas: Canvas, scene: Scene, body: Rect, s: Sighting, board: FlapBoard) -> bool:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    items = fields(scene, s)
    label = m.label_for(style) if style.eink else m.small
    gap = max(2, m.em // 8)
    columns, rows, cell_h = _grid(body, items, label, gap, m.gap)
    cell_w = round(cell_h * CELL_ASPECT)
    pitch = cell_w + gap
    total = columns * pitch - gap
    x0 = body.x + (body.width - total) // 2
    row_h = cap(label) + m.gap // 2 + cell_h
    block = len(rows) * row_h + (len(rows) - 1) * m.gap
    y = body.y + max(0, (body.height - block) // 2)
    moving = False
    for r, row in enumerate(rows):
        x = x0
        for f, n in row:
            draw_label(canvas, style, x, y + cap(label), f.label, size=label)
            rect = Rect(x, y + cap(label) + m.gap // 2, n * pitch - gap, cell_h)
            moving = (
                draw_flaps(
                    canvas,
                    style,
                    rect,
                    f.text,
                    cells=n,
                    board=board,
                    key=(r, f.label),
                    now=scene.ctx.now,
                    gap=gap,
                )
                or moving
            )
            x += (n + 1) * pitch
        y += row_h + m.gap
    return moving


def _grid(
    body: Rect, items: list[Field], label: int, gap: int, row_gap: int
) -> tuple[int, list[list[tuple[Field, int]]], int]:
    """The largest cell height whose packed rows fit ``body``."""
    for cell_h in range(min(body.height, 96), 11, -1):
        pitch = round(cell_h * CELL_ASPECT) + gap
        columns = (body.width + gap) // pitch
        if columns < 8:  # noqa: PLR2004
            continue
        rows = pack(items, columns)
        height = len(rows) * (cap(label) + row_gap // 2 + cell_h) + (len(rows) - 1) * row_gap
        if height <= body.height:
            return columns, rows, cell_h
    columns = max(8, (body.width + gap) // (round(12 * CELL_ASPECT) + gap))
    return columns, pack(items, columns), 12
