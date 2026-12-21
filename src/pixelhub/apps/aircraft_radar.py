"""The aircraft app's ``radar`` view: a scope centred on home with range rings, a north
marker and every aircraft in range, labelled without overlaps, beside a nearest list.

Colour screens add a slow sweep (a soft wedge turning once a minute); paper is
static. ``draw_matrix`` is the LED-matrix variant: a small scope and the nearest
few as text.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_hires import Scene, altitude, distance, plane_glyph
from pixelhub.apps.aircraft_status import accent
from pixelhub.providers.geo import KM_PER_NM, compass_point
from pixelhub.render import Align
from pixelhub.sdk import load_font
from pixelhub.sdk.charts import Polar, polar_grid
from pixelhub.sdk.hires import Metrics, cap, draw_text, width_of
from pixelhub.sdk.labels import LabelRequest, place_labels
from pixelhub.sdk.panels import HCell, HCol, panel, stack, table
from pixelhub.sdk.screen import FAINT, LABEL, TEXT, Rect, fit_text
from pixelhub.sdk.vector import Pen, mix, polar

if TYPE_CHECKING:
    from pixelhub.apps.aircraft_sky import Sky
    from pixelhub.render import RGB, Canvas

SWEEP_TRAIL = 50.0
"""Degrees of fading trail behind the sweep line."""
SWEEP: RGB = (95, 211, 138)


def ring_steps(radius: float) -> list[float]:
    """Up to three rings at round distances inside ``radius``, then the radius itself
    (all in the units shown)."""
    step = radius / 3
    nice = next((n for n in (0.5, 1, 2, 2.5, 5, 10, 15, 20, 25, 50) if n >= step * 0.85), step)
    rings = [nice * i for i in (1, 2, 3) if nice * i < radius * 0.97]
    return [*rings, radius]


def _rings(scene: Scene) -> list[tuple[float, str]]:
    """(fraction of the radius, label) for each ring, in the owner's units."""
    per_km = 1 / KM_PER_NM if scene.units == "imperial" else 1.0
    unit = "nm" if scene.units == "imperial" else "km"
    radius = scene.radius_km * per_km
    steps = ring_steps(radius)
    return [(d / radius, f"{d:g} {unit}" if d == steps[-1] else f"{d:g}") for d in steps]


def draw_scope(canvas: Canvas, scene: Scene, rect: Rect, *, labels: bool = True) -> Polar:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small
    plot = Polar.fit(rect, inset=max(4, size // 2 + 2))
    polar_grid(canvas, style, plot, _rings(scene))
    if not style.eink:
        _sweep(canvas, scene, plot)
    with Pen(
        canvas,
        style,
        Rect(
            round(plot.cx - plot.r - 2),
            round(plot.cy - plot.r - 2),
            round(plot.r * 2 + 5),
            round(plot.r * 2 + 5),
        ),
    ) as pen:
        for s in scene.sky.beyond[:24]:  # farther out: a tick on the edge where they are
            a, b = plot.xy(s.bearing, 0.96), plot.xy(s.bearing, 1.04)
            pen.line([a, b], style.muted, 2)
        pen.circle(plot.cx, plot.cy, max(3.0, plot.r / 40), fill=style.text)
        pen.circle(plot.cx, plot.cy, max(6.0, plot.r / 18), outline=style.text, width=1.5)
        for i, s in reversed(list(enumerate(scene.sky.in_range))):
            x, y = plot.xy(s.bearing, min(1.0, s.distance_km / scene.radius_km))
            glyph = plot.r / (12 if i == 0 else 16)
            heading = s.aircraft.track_deg if s.aircraft.track_deg is not None else 0.0
            ink = style.text if style.eink or i else style.accent  # the nearest in amber
            if s.aircraft.emergency and not style.eink:
                ink = style.alert
            plane_glyph(pen, x, y, glyph, heading, color=ink)
    if labels:
        _labels(canvas, scene, plot, rect)
    return plot


def _sweep(canvas: Canvas, scene: Scene, plot: Polar) -> None:
    now = scene.ctx.now
    angle = (now.second + now.microsecond / 1e6) * 6.0
    steps = 14
    with Pen(
        canvas,
        scene.style,
        Rect(
            round(plot.cx - plot.r - 1),
            round(plot.cy - plot.r - 1),
            round(plot.r * 2 + 3),
            round(plot.r * 2 + 3),
        ),
    ) as pen:
        for k in range(steps):
            a0 = angle - SWEEP_TRAIL * (k + 1) / steps
            a1 = angle - SWEEP_TRAIL * k / steps
            shade = mix(scene.style.panel, SWEEP, 0.1 * (1 - k / steps))
            pts = [(plot.cx, plot.cy), *(plot.xy(a0 + (a1 - a0) * j / 4, 1.0) for j in range(5))]
            pen.polygon(pts, fill=shade)
        pen.line([(plot.cx, plot.cy), plot.xy(angle, 1.0)], mix(scene.style.panel, SWEEP, 0.4), 1.0)


def _labels(canvas: Canvas, scene: Scene, plot: Polar, rect: Rect) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    size = m.label_for(style) if style.eink else m.small
    small = size if style.eink else max(9, round(size * 0.9))
    requests = []
    texts = []
    for s in scene.sky.in_range:
        x, y = plot.xy(s.bearing, min(1.0, s.distance_km / scene.radius_km))
        alt = altitude(s, scene.units)
        lines = [s.label, alt or ""]
        width = max(width_of(lines[0], size, "semibold"), width_of(lines[1], small)) + 4
        height = cap(size) + (cap(small) + m.gap // 2 if alt else 0) + 4
        requests.append(LabelRequest(x, y, width, height))
        texts.append(lines)
    hub = Rect(
        round(plot.cx - plot.r / 18),
        round(plot.cy - plot.r / 18),
        round(plot.r / 9),
        round(plot.r / 9),
    )
    glyphs = [
        Rect(
            round(r.x - plot.r / 16), round(r.y - plot.r / 16), round(plot.r / 8), round(plot.r / 8)
        )
        for r in requests
    ]
    boxes = place_labels(requests, rect, gap=round(plot.r / 16) + 3, obstacles=[hub, *glyphs])
    for (name, alt), box in zip(texts, boxes, strict=True):
        if box is None:
            continue
        if style.eink:
            canvas.rect(box.x, box.y, box.width, box.height, style.background, filled=True)
        y = box.y + 2 + cap(size)
        draw_text(canvas, style, box.x + 2, y, name, size=size, weight="semibold")
        if alt:
            draw_text(
                canvas,
                style,
                box.x + 2,
                y + m.gap // 2 + cap(small),
                alt,
                size=small,
                color=style.muted,
            )


def _number(km: float, scene: Scene) -> str:
    return distance(km, scene.units, coarse=scene.coarse).split(" ")[0]


def draw_radar(canvas: Canvas, scene: Scene, body: Rect) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    if m.tall:
        side = min(body.width, body.height * 3 // 5)
        scope, rest = stack(body, [side, 1.0], gap=m.gap)
    else:
        side = min(body.height, body.width * 3 // 5)
        scope, rest = stack(body, [side, 1.0], gap=m.gap * 2, vertical=False)
    draw_scope(canvas, scene, scope)
    if not scene.sky.in_range:
        detail = scene.last_seen
        size = m.em
        draw_text(
            canvas,
            style,
            rest.x,
            rest.y + cap(round(size * 1.4)),
            "Sky is clear",
            size=round(size * 1.4),
            weight="semibold",
        )
        draw_text(
            canvas,
            style,
            rest.x,
            rest.y + cap(round(size * 1.4)) + m.gap + cap(size) + m.gap,
            detail,
            size=size,
            color=style.muted,
        )
        return
    inner = panel(canvas, style, rest, title="Nearest") if not style.eink else rest
    rows = []
    for i, s in enumerate(scene.sky.in_range):
        alt = altitude(s, scene.units)
        rows.append(
            [
                HCell(s.label, "strong" if i == 0 else "normal"),
                alt,
                f"{_number(s.distance_km, scene)} {compass_point(s.bearing)}",
            ]
        )
    unit = "ft" if scene.units == "imperial" else "m"
    dist_unit = "nm" if scene.units == "imperial" else "km"
    size = m.label_for(style) if style.eink else round(m.em * 0.85)
    table(
        canvas,
        style,
        inner,
        [
            HCol(0.4, title="Flight"),
            HCol(0.3, Align.RIGHT, f"Alt {unit}"),
            HCol(0.3, Align.RIGHT, dist_unit),
        ],
        rows,
        size=size,
    )


# -- the LED matrix variant ----------------------------------------------------------------


def draw_matrix(canvas: Canvas, body: Rect, sky: Sky, radius_km: float, units: str) -> None:
    """A small scope on the left and the nearest aircraft on the right (128x64 and up)."""
    r = min(body.height // 2 - 1, body.width // 4)
    cx, cy = body.x + r + 1, body.y + body.height // 2
    for deg in range(0, 360, 8):
        rad = math.radians(deg)
        canvas.pixel(cx + round(r * math.sin(rad)), cy - round(r * math.cos(rad)), FAINT)
    for deg in range(0, 360, 20):
        rad = math.radians(deg)
        canvas.pixel(cx + round(r / 2 * math.sin(rad)), cy - round(r / 2 * math.cos(rad)), FAINT)
    canvas.pixel(cx, cy - r - 2, LABEL)
    canvas.pixel(cx, cy, TEXT)
    for i, s in reversed(list(enumerate(sky.in_range))):
        x, y = polar(cx, cy, r * min(1.0, s.distance_km / radius_km), s.bearing)
        color = accent(s)
        px, py = round(x), round(y)
        canvas.rect(
            px - (1 if i == 0 else 0),
            py - (1 if i == 0 else 0),
            3 if i == 0 else 2,
            3 if i == 0 else 2,
            color,
            filled=True,
        )
    tiny = load_font("4x6")
    x = cx + r + 4
    if x >= body.right - 12:
        return
    room = body.right - x
    rows = max(1, body.height // 8)
    for i, s in enumerate(sky.in_range[:rows]):
        y = body.y + i * 8
        dist = distance(s.distance_km, units, coarse=False).split(" ")[0]  # type: ignore[arg-type]
        canvas.text(body.right, y + 1, dist, tiny, LABEL, align=Align.RIGHT)
        name = fit_text(s.label, tiny, room - tiny.text_width(dist) - 3)
        canvas.text(x, y + 1, name, tiny, TEXT if i == 0 else LABEL)
        canvas.rect(x - 3, y + 2, 2, 2, accent(s), filled=True)
    if not sky.in_range:
        canvas.text(x, body.y + body.height // 2 - 3, fit_text("CLEAR", tiny, room), tiny, LABEL)
