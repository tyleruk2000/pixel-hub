"""Signed port arrows point toward or away from one common energy bus."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PIL import ImageDraw

from pixelhub.render import Align, Canvas, load_font
from pixelhub.sdk import DataState, Freshness, RenderContext, RenderProfile
from pixelhub.sdk.hires import cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.screen import ACCENT, CAUTION, FAINT, GOOD, LABEL, TEXT, Rect, draw_frame

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.apps.energy import Flow
    from pixelhub.render import RGB

TINY = 96
SHORT = 48
NARROW = 300
TWO_DECIMALS_BELOW = 10
KW = 1000
MW = 1000000


def _power(value: float | None, *, compact: bool = False) -> str:
    if value is None:
        return "--"
    watts = abs(value)
    if watts >= MW * KW:
        return ">999MW"
    if watts >= KW:
        factor, unit = (MW, "MW") if watts >= MW else (KW, "kW")
        amount = f"{watts / factor:.{2 if watts / factor < TWO_DECIMALS_BELOW else 1}f}".rstrip(
            "0"
        ).rstrip(".")
    else:
        amount = "<1" if 0 < watts < 1 else f"{watts:.0f}"
        unit = "W"
    return amount + ("" if compact else " ") + unit


def _lead(
    canvas: Canvas, port: int, bus: int, y: int, power: float | None, *, ink: RGB, muted: RGB
) -> None:
    painter = ImageDraw.Draw(canvas.image)
    radius = max(2, min(9, abs(port - bus) // 4))
    stroke = max(1, radius // 3)
    painter.line((port, y, bus, y), fill=ink if power else muted, width=stroke)
    if not power:
        return
    dx = radius if (power > 0) == (bus > port) else -radius
    cx = (bus + port) // 2
    painter.polygon(((cx + dx, y), (cx - dx, y - radius), (cx - dx, y + radius)), fill=ink)


def _matrix(canvas: Canvas, ctx: RenderContext, flow: Flow, data: Freshness) -> None:
    compact = canvas.width < TINY or canvas.height < SHORT
    pct = "--" if flow.battery_percent is None else f"{flow.battery_percent:.0f}%"
    body = draw_frame(
        canvas,
        ctx,
        title="ENERGY" if compact else "ENERGY FLOW",
        context="" if compact else f"SOC {pct}",
        footer="INSTANT POWER",
        data=data,
    )
    cx = body.x + body.width // 2
    canvas.vline(cx, body.y + body.height // 4, body.height // 2 + 1, LABEL)
    span = 7 if compact else 14
    left, right = body.columns([body.width // 2 - span, 0], gap=span * 2)
    rows = [left.rows(2), right.rows(2)]
    names = ["SOLAR", "LOAD", "GRID", "BATT"]
    if compact and flow.battery_percent is not None:
        names[-1] = "B " + pct
    label = load_font("4x6")
    for i, (name, number, ink) in enumerate(
        zip(names, flow.ports, (CAUTION, ACCENT, LABEL, GOOD), strict=True)
    ):
        box = rows[i % 2][i // 2]
        x = box.x + box.width // 2
        y = box.y + box.height // 2
        _lead(canvas, box.x if i % 2 else box.right, cx, y, number, ink=ink, muted=FAINT)
        canvas.text(x, y - (6 if compact else 9), name, label, ink, align=Align.CENTER)
        power = _power(number, compact=True)
        font = load_font("6x10") if not compact else label
        if font.text_width(power) > box.width:
            font = label
        canvas.text(x, y, power, font, TEXT, align=Align.CENTER)


def _boxes(body: Rect) -> tuple[int, list[Rect]]:
    if body.height > body.width:
        gutter = body.width // 5
        return body.x, Rect(body.x + gutter, body.y, body.width - gutter, body.height).rows(4)
    span = body.width // 9
    left, right = body.columns([body.width // 2 - span, 0], gap=span * 2)
    a, b = left.rows(2)
    c, d = right.rows(2)
    return body.x + body.width // 2, [a, c, b, d]


def draw(
    canvas: Canvas, ctx: RenderContext, flow: Flow, updated: datetime | None, source: str
) -> None:
    data = Freshness(DataState.OK if updated else DataState.WAITING, simulated=flow.simulated)
    if ctx.profile is RenderProfile.MATRIX:
        _matrix(canvas, ctx, flow, data)
        return
    style = style_for(ctx)
    grid = "GRID" if not flow.grid_w else ("GRID IMPORT" if flow.grid_w > 0 else "GRID EXPORT")
    pct = "--" if flow.battery_percent is None else f"{flow.battery_percent:.0f}%"
    names = ("SOLAR", "LOAD", grid, "BATTERY  " + pct)
    inks = (style.caution, style.accent, style.muted, style.good)
    narrow = canvas.width < NARROW
    title_sim = narrow and flow.simulated
    body = draw_page(
        canvas,
        ctx,
        style,
        title=("SIM " if title_sim else "") + "Energy flow",
        data=Freshness(data.state, simulated=flow.simulated and not title_sim),
        footer=""
        if narrow
        else {
            "victron": "VICTRON",
            "homeassistant": "HOME ASSISTANT",
            "simulated": "POWER  /  INSTANTANEOUS",
        }[source],
        updated=updated,
    )
    bus, boxes = _boxes(body)
    top = boxes[0].y + boxes[0].height // 2
    bottom = boxes[-1].y + boxes[-1].height // 2
    canvas.vline(bus, top, bottom - top + 1, style.muted)
    for box, name, power, ink in zip(boxes, names, flow.ports, inks, strict=True):
        y = box.y + box.height // 2
        x = box.x + box.width // 2
        _lead(
            canvas, box.x if box.x > bus else box.right, bus, y, power, ink=ink, muted=style.border
        )
        label = min(box.height // 4, max(10, box.width // 10))
        size = min(round(box.height * 0.44), box.width // 4)
        draw_fitted(
            canvas,
            style,
            x,
            y - max(3, box.height // 8),
            name,
            size=label,
            width=box.width - 2,
            color=ink,
            align=Align.CENTER,
            weight="semibold",
        )
        draw_fitted(
            canvas,
            style,
            x,
            y + cap(size) + max(1, box.height // 25),
            _power(power),
            size=size,
            width=box.width - 2,
            align=Align.CENTER,
            weight="semibold",
        )
    apply_burn_in_shift(canvas, ctx)
