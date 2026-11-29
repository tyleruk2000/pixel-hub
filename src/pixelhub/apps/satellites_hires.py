"""The satellites app's native page for e-paper and colour screens: one page with
the world map and the ground track of the first satellite, the next pass as a sky
plot (zenith in the middle, north up) with when and where to look, and the passes
coming up as a list. Paper counts down in whole minutes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pixelhub.apps.passes import Pass, position_at
from pixelhub.apps.world_map import world_map
from pixelhub.providers.geo import compass_point
from pixelhub.render import Align
from pixelhub.sdk.charts import Polar, polar_grid
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_label, draw_text
from pixelhub.sdk.mapping import Equirect, draw_land, land_outline
from pixelhub.sdk.page import clock_text, section_label
from pixelhub.sdk.panels import HCell, HCol, panel, stack, table
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen, mix

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.apps.satellite_forecast import Forecast
    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.context import RenderContext
    from pixelhub.sdk.panels import Cell

LAND: RGB = (44, 60, 52)
OCEAN: RGB = (12, 20, 30)
TRACK: RGB = (95, 211, 138)
SAT: RGB = (255, 176, 0)
VISIBLE: RGB = (255, 214, 120)
MAP = world_map(124, 46)
MAP_ASPECT = MAP.width / MAP.height
LIST_ROWS = 6


@dataclass(frozen=True, slots=True)
class SatView:
    ctx: RenderContext
    forecast: Forecast
    names: dict[int, str]
    home: tuple[float, float] | None
    map_name: str
    paper: bool


def until(seconds: float, *, paper: bool) -> str:
    """``in 1 h 23 min``; paper rounds up to whole minutes, screens show seconds under an hour."""
    s = max(0, int(seconds))
    if paper:
        s = math.ceil(s / 60) * 60
    days, rest = divmod(s, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min" if paper else f"{minutes}:{secs:02d}"


def draw(canvas: Canvas, style: Style, body: Rect, view: SatView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    rest: Rect | None
    if m.tall:
        map_h = round(body.width / MAP_ASPECT) + m.em * 2
        top, nxt, rest = stack(body, [map_h, 1.0, 1.0], gap=m.gap * 2)
    else:
        left, right = stack(body, [0.6, 0.4], gap=m.gap * 2, vertical=False)
        top, rest = stack(left, [1.0, 1.0], gap=m.gap * 2) if not m.wide else (left, None)
        nxt = right
    _map(canvas, style, _box(canvas, style, top, view.map_name), view)
    _next(canvas, style, _box(canvas, style, nxt, "Next pass"), view)
    if rest is not None:
        _list(canvas, style, _box(canvas, style, rest, "Coming up"), view)


def _box(canvas: Canvas, style: Style, rect: Rect, title: str) -> Rect:
    if not style.eink:
        return panel(canvas, style, rect, title=title)
    y = section_label(canvas, style, rect.x, rect.y, title, width=rect.width)
    return Rect(rect.x, y, rect.width, rect.bottom - y)


def _map(canvas: Canvas, style: Style, box: Rect, view: SatView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    caption = cap(m.label_for(style) if style.eink else m.small) + m.gap
    rect = Rect(box.x, box.y, box.width, box.height - caption)
    width = min(rect.width, round(rect.height * MAP_ASPECT))
    height = round(width / MAP_ASPECT)
    area = Rect(
        rect.x + (rect.width - width) // 2, rect.y + (rect.height - height) // 2, width, height
    )
    dpp = MAP.degrees_per_pixel
    proj = Equirect(area, MAP.top_latitude, MAP.top_latitude - MAP.height * dpp)
    if style.eink:
        draw_land(canvas, area, MAP.land, style.text, pattern=Pattern.DOTS)
        canvas.image.paste(
            style.text, (area.x, area.y), land_outline(MAP.land, area.width, area.height)
        )
        canvas.rect(area.x, area.y, area.width, area.height, style.text)
    else:
        canvas.rect(area.x, area.y, area.width, area.height, OCEAN, filled=True)
        draw_land(canvas, area, MAP.land, LAND)
    now = view.ctx.now
    track = view.forecast.track
    with Pen(canvas, style, area) as pen:
        past = [proj.xy(p.latitude, p.longitude) for p in track if p.at <= now]
        future = [proj.xy(p.latitude, p.longitude) for p in track if p.at >= now]
        for points, faded in ((past, True), (future, False)):
            run: list[tuple[float, float]] = []
            for point in points:
                if run and abs(point[0] - run[-1][0]) > area.width / 2:  # wrapped round the map
                    _track(pen, style, run, faded=faded)
                    run = []
                run.append(point)
            _track(pen, style, run, faded=faded)
        if view.home is not None:
            hx, hy = proj.xy(*view.home)
            pen.circle(hx, hy, 4, outline=style.text, width=2)
            pen.dot(hx, hy, 1.5, style.text)
        here = position_at(track, now)
        if here is not None:
            sx, sy = proj.xy(here.latitude, here.longitude)
            pen.circle(sx, sy, 6, fill=style.background if style.eink else mix(OCEAN, SAT, 0.3))
            pen.circle(sx, sy, 4, fill=style.text if style.eink else SAT)
    if here := position_at(track, now):
        label = m.label_for(style) if style.eink else m.small
        ns, ew = ("N" if here.latitude >= 0 else "S"), ("E" if here.longitude >= 0 else "W")
        where = f"{abs(here.latitude):.0f}°{ns} {abs(here.longitude):.0f}°{ew}"
        text = f"{where} · {here.altitude_km:,.0f} km up"
        draw_fitted(
            canvas, style, area.x, box.bottom, text, width=area.width, size=label, color=style.muted
        )


def _track(pen: Pen, style: Style, run: list[tuple[float, float]], *, faded: bool) -> None:
    if len(run) < 2:  # noqa: PLR2004
        return
    if style.eink:
        if faded:
            for a, b in zip(run[::2], run[1::2], strict=False):
                pen.line([a, b], style.text, 1.5)
        else:
            pen.line(run, style.text, 2.5)
    else:
        pen.line(run, mix(OCEAN, TRACK, 0.45) if faded else TRACK, 2)


def _next(canvas: Canvas, style: Style, rect: Rect, view: SatView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    now = view.ctx.now
    upcoming = [p for p in view.forecast.passes if p.set >= now]
    if view.home is None or not upcoming:
        message = "Set your location" if view.home is None else "No passes in the next 48 h"
        draw_text(
            canvas, style, rect.x, rect.y + cap(m.em) + m.gap, message, size=m.em, color=style.muted
        )
        return
    p = upcoming[0]
    in_pass = p.rise <= now <= p.set
    side = rect.width > rect.height * 1.3
    label = m.label_for(style) if style.eink else m.small
    big = round(m.em * 1.5)
    text_h = cap(label) + cap(big) + 3 * (cap(m.em) + m.gap) + m.gap * 2
    if side:
        dome, info = stack(
            rect, [min(rect.height, rect.width // 2), 1.0], gap=m.gap * 2, vertical=False
        )
    else:
        dome, info = stack(rect, [1.0, text_h], gap=m.gap)
    plot = Polar.fit(dome, inset=max(6, label))
    _dome(canvas, style, plot, p, now)
    name = view.names.get(p.norad_id, str(p.norad_id))
    y = info.y + cap(label)
    draw_label(
        canvas,
        style,
        info.x,
        y,
        f"{name} · {'in pass, sets' if in_pass else 'rises'} in",
        size=label,
    )
    y += m.gap + cap(big)
    left = (p.set if in_pass else p.rise) - now
    draw_fitted(
        canvas,
        style,
        info.x,
        y,
        until(left.total_seconds(), paper=view.paper),
        width=info.width,
        size=big,
        weight="semibold",
        color=(style.good if in_pass else style.text),
    )
    lines = [
        f"Rises {clock_text(p.rise, view.ctx)} in the {compass_point(p.rise_azimuth)}",
        f"Highest {round(p.max_elevation)}° at {clock_text(p.peak, view.ctx)}",
        f"Sets {clock_text(p.set, view.ctx)} in the {compass_point(p.set_azimuth)}",
    ]
    if p.visible:
        lines.append("Visible to the eye")
    for line in lines:
        y += m.gap + cap(m.em)
        if y > info.bottom:
            break
        draw_fitted(
            canvas,
            style,
            info.x,
            y,
            line,
            width=info.width,
            size=m.em,
            color=style.muted if not style.eink else style.text,
        )


def _dome(canvas: Canvas, style: Style, plot: Polar, p: Pass, now: datetime) -> None:
    """The sky: horizon outside, zenith in the middle; the pass from rise to set."""
    polar_grid(canvas, style, plot, [(1 / 3, "60°"), (2 / 3, "30°"), (1.0, "")], spokes=4)

    def at(azimuth: float, elevation: float) -> tuple[float, float]:
        return plot.xy(azimuth, (90.0 - max(0.0, elevation)) / 90.0)

    points = [at(s.azimuth, s.elevation) for s in p.track]
    with Pen(
        canvas,
        style,
        Rect(
            round(plot.cx - plot.r - 4),
            round(plot.cy - plot.r - 4),
            round(2 * plot.r + 9),
            round(2 * plot.r + 9),
        ),
    ) as pen:
        ink = style.text if style.eink else (VISIBLE if p.visible else TRACK)
        pen.line(points, ink, 3 if style.eink else 2.5)
        if points:
            pen.circle(
                *points[0],
                5,
                fill=style.background if style.eink else style.panel,
                outline=ink,
                width=2,
            )
            end = points[-1]
            before = points[-2] if len(points) > 1 else points[0]
            angle = math.degrees(math.atan2(end[0] - before[0], before[1] - end[1]))
            tip = end
            wing = 8.0
            left = (
                tip[0] - wing * math.sin(math.radians(angle - 25)),
                tip[1] + wing * math.cos(math.radians(angle - 25)),
            )
            right = (
                tip[0] - wing * math.sin(math.radians(angle + 25)),
                tip[1] + wing * math.cos(math.radians(angle + 25)),
            )
            pen.polygon([tip, left, right], fill=ink)
        here = p.where(now)
        if here is not None:
            sx, sy = at(here.azimuth, here.elevation)
            pen.circle(sx, sy, 6, fill=style.text if style.eink else SAT)


def _list(canvas: Canvas, style: Style, rect: Rect, view: SatView) -> None:
    m = Metrics.of(canvas.width, canvas.height)
    now = view.ctx.now
    upcoming = [p for p in view.forecast.passes if p.set >= now][:LIST_ROWS]
    if not upcoming:
        return
    size = m.label_for(style) if style.eink else round(m.em * 0.85)
    rows: list[list[Cell]] = []
    for p in upcoming:
        name = view.names.get(p.norad_id, str(p.norad_id))
        minutes = round((p.set - p.rise).total_seconds() / 60)
        rows.append(
            [
                HCell(name, "strong"),
                clock_text(p.rise, view.ctx),
                HCell(f"{round(p.max_elevation)}°", "good" if p.max_elevation >= 45 else "normal"),  # noqa: PLR2004
                f"{minutes} min",
            ]
        )
    columns = [
        HCol(1.0, title="Satellite"),
        HCol(round(size * 3.4), Align.RIGHT, "Rises"),
        HCol(round(size * 2.8), Align.RIGHT, "Max"),
        HCol(round(size * 3.8), Align.RIGHT, "For"),
    ]
    table(canvas, style, rect, columns, rows, size=size)
