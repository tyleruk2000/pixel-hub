"""The APRS app's native page: stations heard, a map around home and messages for you."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps import radio_hires
from pixelhub.apps.radio_common import GLYPH_COLORS, age_text, base_call, distance_text
from pixelhub.apps.radio_hires import MapPoint, PageMessage, RadioPage
from pixelhub.render import Align
from pixelhub.sdk.page import draw_page_data_notice
from pixelhub.sdk.panels import HCell, HCol

if TYPE_CHECKING:
    from pixelhub.apps.aprs_screens import AprsView
    from pixelhub.render import Canvas
    from pixelhub.sdk import Freshness, RenderContext
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.panels import Cell
    from pixelhub.sdk.screen import Rect


def draw(
    canvas: Canvas,
    ctx: RenderContext,
    style: Style,
    body: Rect,
    *,
    view: AprsView | None,
    data: Freshness,
) -> None:
    if view is None:
        draw_page_data_notice(canvas, style, body, data)
        return
    radio_hires.draw(canvas, style, body, page(view, ctx))


def page(view: AprsView, ctx: RenderContext) -> RadioPage:
    unit = "km" if view.units == "metric" else "mi"
    tracked = {r.callsign for r in view.tracked}
    rows: list[tuple[Cell, ...]] = []
    for row in view.stations[:14]:
        strong = row.callsign in tracked
        rows.append(
            (
                HCell(row.callsign, "strong" if strong else "normal"),
                distance_text(row.fix.km if row.fix else None, view.units),
                row.fix.compass if row.fix else None,
                age_text(row.station.last_heard, ctx.now).lower(),
                HCell(path_words(row.via), "muted"),
            )
        )
    points = tuple(
        MapPoint(r.fix, r.callsign, GLYPH_COLORS[r.glyph], strong=r.callsign in tracked)
        for r in view.stations[:40]
        if r.fix is not None
    )
    half = view.range_km / 2
    messages = tuple(
        PageMessage(
            f"{m.source} → {m.addressee} · {age_text(m.at, ctx.now).lower()}",
            m.text,
            strong=base_call(m.addressee) == view.owner,
        )
        for m in view.messages[:4]
    )
    return RadioPage(
        table_title=f"Stations heard · {len(view.stations)}",
        columns=(
            HCol(1.3, title="Station"),
            HCol(0.6, Align.RIGHT, unit),
            HCol(0.5, Align.CENTER, "Brg"),
            HCol(0.6, Align.RIGHT, "Heard"),
            HCol(1.4, title="Path"),
        ),
        rows=tuple(rows),
        empty_table="No stations heard in range yet",
        map_title=f"Around home · {distance_text(view.range_km, view.units)} {unit}",
        points=points,
        range_km=float(view.range_km),
        ring_labels=(
            f"{distance_text(half, view.units)} {unit}",
            f"{distance_text(view.range_km, view.units)} {unit}",
        ),
        has_home=view.has_home,
        messages_title=f"Messages for {view.owner}",
        messages=messages,
        empty_messages="No messages",
    )


def path_words(via: str) -> str:
    """``VIA M0DIG-1 IG M0IGT-10`` as ``via M0DIG-1 · iGate M0IGT-10``."""
    words = via.split()
    out: list[str] = []
    for key, value in zip(words[::2], [*words[1::2], ""], strict=False):
        if key == "VIA":
            out.append(f"via {value}")
        elif key == "IG":
            out.append(f"iGate {value}")
        else:
            out.append({"NET": "internet", "DIRECT": "direct"}.get(key, key.lower()))
    return " · ".join(out)
