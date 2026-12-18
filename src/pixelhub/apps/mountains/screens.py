"""The matrix alternates two forecast cards. Native pages keep the region in sight."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PIL import ImageDraw

from pixelhub.apps.mountains.model import KM_PER_MILE, MountainsConfig, View
from pixelhub.render import Align, Canvas, load_font
from pixelhub.sdk import DataState, Freshness, RenderContext, RenderProfile
from pixelhub.sdk.hires import Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice
from pixelhub.sdk.screen import (
    ACCENT,
    CAUTION,
    LABEL,
    TEXT,
    Rect,
    draw_frame,
    draw_notice,
    fit_text,
)
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from pixelhub.render import RGB

COMPACT_WIDTH = 96
COMPACT_HEIGHT = 48
NARROW = 300
SMALL_HEIGHT = 160
FT_PER_M = 3.28084
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _unit(value: float | None, suffix: str, factor: float = 1.0, offset: float = 0) -> str:
    return "--" if value is None else f"{round(value * factor + offset)}{suffix}"


@dataclass(frozen=True, slots=True)
class Readings:
    temperature: str
    chill: str
    altitude: str
    freezing: str
    wind: str
    gust: str
    precip: str
    window: str
    level: str
    until: str

    @classmethod
    def of(cls, view: View, c: MountainsConfig, ctx: RenderContext) -> Readings:
        imperial = ctx.preferences.units == "imperial"
        temp = ("F", 1.8, 32) if imperial else ("C", 1.0, 0)
        speed = ("mph", 1 / KM_PER_MILE) if imperial else ("km/h", 1.0)
        height = ("ft", FT_PER_M) if imperial else ("m", 1.0)
        w = view.weather
        span = w.window
        b = view.bulletin
        match = "--"
        if span:
            hours = int((span.end - span.start).total_seconds() // 3600)
            match = f"{span.start:%d} {MONTHS[span.start.month - 1]} {span.start:%H}Z +{hours}h"
        return cls(
            _unit(w.temperature_c, *temp),
            _unit(w.chill_c, *temp),
            _unit(c.elevation_m, *height),
            _unit(w.freezing_level_m, *height),
            _unit(w.wind_kmh, *speed),
            _unit(w.gust_kmh, *speed),
            _unit(w.precipitation_percent, "%"),
            match,
            f"{b.level}/5" if b else "--",
            f"{b.end:%d} {MONTHS[b.end.month - 1]} {b.end:%H:%M}Z" if b else "--",
        )


def _matrix(
    canvas: Canvas, ctx: RenderContext, c: MountainsConfig, view: View, r: Readings
) -> None:
    compact = canvas.width < COMPACT_WIDTH or canvas.height < COMPACT_HEIGHT
    second = page_index(ctx.now, 10, 2) == 1
    zone = c.avalanche_zone
    regional = zone != "off" and second
    title = "WX MATCH EST" if compact and second else "EST " + c.name.upper()
    body = draw_frame(
        canvas,
        ctx,
        title=title,
        context=r.altitude,
        rule=CAUTION if regional else ACCENT,
        footer="AINEVA / CHECK BULLETIN" if regional else "OPEN-METEO.COM",
        data=Freshness(
            DataState.OK if view.updated else DataState.WAITING, simulated=view.simulated
        ),
    )
    if not view.simulated and c.latitude is None and zone == "off":
        draw_notice(canvas, body, "SET SUMMIT", ["IN APPS"])
        return
    if not second:
        lines = [
            f"{r.temperature} CHL {r.chill}" if compact else f"{r.temperature}  CHILL {r.chill}",
            f"WIND {r.wind}",
            f"GUST {r.gust}",
            f"FREEZE {r.freezing}",
        ]
    elif regional:
        lines = [
            r.window if compact else "MATCH " + r.window,
            zone,
            f"AV MAX {r.level}",
            "TO " + (r.until.replace(":", "") if compact else r.until),
        ]
    else:
        lines = ["NEXT MATCH", r.window, f"PRECIP {r.precip}", f"MIN {c.min_hours}h"]
    if not compact:
        if second and regional:
            lines[1] = "AINEVA  " + zone
        elif not second:
            lines[1] += "   POP " + r.precip
    for row, line, ink in zip(
        body.rows(4), lines, (TEXT, LABEL, CAUTION if regional else TEXT, ACCENT), strict=True
    ):
        font = load_font("4x6" if compact else "5x8")
        if font.text_width(line) > row.width:
            font = load_font("4x6")
        canvas.text(
            row.x + row.width // 2,
            row.y + (row.height - font.line_height) // 2,
            fit_text(line, font, row.width),
            font,
            ink,
            align=Align.CENTER,
        )


def _peak(canvas: Canvas, style: Style, rect: Rect) -> None:
    """An original summit silhouette as a section mark, independent of the data."""
    painter = ImageDraw.Draw(canvas.image)

    def points(*coords: tuple[float, float]) -> list[tuple[int, int]]:
        return [
            (rect.x + round(rect.width * x), rect.y + round(rect.height * y)) for x, y in coords
        ]

    stroke = max(1, rect.width // 55)
    painter.line(
        points((0, 0.85), (0.25, 0.45), (0.35, 0.56), (0.61, 0.08), (1, 0.85)),
        fill=style.accent,
        width=stroke,
    )
    painter.line(points((0.35, 0.56), (0.23, 0.85)), fill=style.accent, width=stroke)
    painter.line(
        points((0.44, 0.39), (0.53, 0.46), (0.6, 0.35), (0.68, 0.47), (0.76, 0.39)),
        fill=style.text,
        width=stroke,
    )
    painter.line(points((0, 0.85), (1, 0.85)), fill=style.muted, width=stroke)


def _hero(canvas: Canvas, style: Style, rect: Rect, r: Readings) -> None:
    peak_w = min(rect.width * 2 // 3, rect.height)
    peak_h = min(peak_w // 2, rect.height // 3)
    x = rect.x + rect.width // 2
    _peak(canvas, style, Rect(x - peak_w // 2, rect.y, peak_w, peak_h))
    size = max(6, min(rect.width // 2, rect.height // 2))
    draw_fitted(
        canvas,
        style,
        x,
        rect.y + peak_h + cap(size) + max(0, rect.height // 2 - cap(size)) // 4,
        r.temperature,
        size=size,
        width=rect.width,
        weight="semibold",
        align=Align.CENTER,
    )
    draw_fitted(
        canvas,
        style,
        x,
        rect.bottom - rect.height // 18,
        "CHILL EST  " + r.chill,
        size=max(6, rect.height // 7),
        width=rect.width,
        align=Align.CENTER,
        color=style.muted,
    )


def _row(canvas: Canvas, style: Style, rect: Rect, label: str, value: str, *, ink: RGB) -> None:
    size = max(7, min(round(rect.height * 0.62), rect.width // 10))
    tag = max(7, min(round(size * 0.85), rect.width // 14))
    y = rect.y + rect.height // 2
    draw_fitted(
        canvas,
        style,
        rect.x,
        y + cap(tag) // 2,
        label,
        width=rect.width * 42 // 100,
        size=tag,
        min_size=6,
        weight="semibold",
        color=ink,
    )
    draw_fitted(
        canvas,
        style,
        rect.right,
        y + cap(size) // 2,
        value,
        width=rect.width * 56 // 100,
        size=size,
        min_size=6,
        weight="semibold",
        align=Align.RIGHT,
    )
    canvas.hline(rect.x, rect.bottom - 1, rect.width, style.border)


def _native(
    canvas: Canvas, ctx: RenderContext, c: MountainsConfig, view: View, r: Readings
) -> None:
    style = style_for(ctx)
    narrow = canvas.width < NARROW
    small = canvas.height < SMALL_HEIGHT
    zone = c.avalanche_zone
    title = ("SIM " if narrow and view.simulated else "") + "EST " + c.name
    body = draw_page(
        canvas,
        ctx,
        style,
        title=title,
        context="" if narrow else r.altitude,
        footer="" if narrow else ("Open-Meteo.com · AINEVA" if zone != "off" else "Open-Meteo.com"),
        data=Freshness(
            DataState.OK if view.updated else DataState.WAITING,
            simulated=view.simulated and not narrow,
        ),
        updated=view.updated,
    )
    if not view.simulated and c.latitude is None and zone == "off":
        draw_page_notice(
            canvas, style, body, "Set summit", ["Enter coordinates and elevation in Apps."]
        )
        return
    rows = [
        ("WIND", r.wind),
        ("GUST", r.gust),
        ("FREEZING", r.freezing),
        ("PRECIP", r.precip),
        ("WX MATCH", r.window),
    ]
    if zone != "off":
        label = "AV MAX " if narrow else "AVALANCHE MAX "
        rows.extend([(label + r.level, zone), ("VALID TO", r.until)])
    if small:
        rows.insert(0, ("AIR / CHILL", f"{r.temperature} / {r.chill}"))
        columns = body.columns([body.width // 2 - 4, 0], gap=8)
        boxes = [box for col in columns for box in col.rows((len(rows) + 1) // 2)]
    else:
        if body.height > body.width:
            h = min(body.width, body.height // 3)
            hero = Rect(body.x, body.y, body.width, h)
            info = Rect(body.x, hero.bottom, body.width, body.height - h)
        else:
            hero, info = body.columns([body.width * 34 // 100, 0], gap=body.width // 18)
        _hero(canvas, style, hero, r)
        boxes = info.rows(len(rows))
    for rect, (label, value) in zip(boxes, rows, strict=False):
        _row(
            canvas,
            style,
            rect,
            label,
            value,
            ink=style.caution if label.startswith("AV") else style.muted,
        )
    apply_burn_in_shift(canvas, ctx)


def draw(canvas: Canvas, ctx: RenderContext, c: MountainsConfig, view: View) -> None:
    readings = Readings.of(view, c, ctx)
    if ctx.profile is RenderProfile.MATRIX:
        _matrix(canvas, ctx, c, view, readings)
    else:
        _native(canvas, ctx, c, view, readings)
