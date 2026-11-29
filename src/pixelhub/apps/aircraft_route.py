"""The aircraft app's ``route`` view: track-a-flight. The great-circle arc from origin to
destination on a light graticule, flown part solid and the rest dashed, the aircraft
where it is, and home marked "You". Beside it, the endpoints and how far there is
to go. Only for aircraft with a route that fits their position; otherwise the card.

``draw_matrix`` is the LED variant: a bowed arc between the two codes.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PIL import ImageChops, ImageFilter

from pixelhub.apps.aircraft_hires import Scene, altitude, altitude_unit, plane_glyph, tint
from pixelhub.apps.aircraft_status import accent
from pixelhub.apps.world_map import world_map
from pixelhub.providers.geo import KM_PER_NM, distance_km
from pixelhub.render import Align
from pixelhub.sdk import load_font
from pixelhub.sdk.hires import Metrics, cap, draw_fitted, draw_label, draw_text, width_of
from pixelhub.sdk.labels import LabelRequest, place_labels
from pixelhub.sdk.mapping import land_region
from pixelhub.sdk.panels import panel, stack
from pixelhub.sdk.screen import FAINT, LABEL, TEXT, Rect
from pixelhub.sdk.vector import Pattern, Pen, pattern_mask

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.apps.aircraft_sky import Sighting, Units
    from pixelhub.render import Canvas
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.vector import Point

ARC_POINTS = 64
MAP = world_map(124, 46)


def great_circle(
    a: tuple[float, float], b: tuple[float, float], n: int = ARC_POINTS
) -> list[tuple[float, float]]:
    """``n`` + 1 points (lat, lon) along the great circle from ``a`` to ``b``."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    v1 = (math.cos(la1) * math.cos(lo1), math.cos(la1) * math.sin(lo1), math.sin(la1))
    v2 = (math.cos(la2) * math.cos(lo2), math.cos(la2) * math.sin(lo2), math.sin(la2))
    dot = max(-1.0, min(1.0, sum(p * q for p, q in zip(v1, v2, strict=True))))
    omega = math.acos(dot)
    out = []
    for i in range(n + 1):
        t = i / n
        if omega < 1e-9:  # noqa: PLR2004
            w1, w2 = 1 - t, t
        else:
            w1 = math.sin((1 - t) * omega) / math.sin(omega)
            w2 = math.sin(t * omega) / math.sin(omega)
        x, y, z = (w1 * p + w2 * q for p, q in zip(v1, v2, strict=True))
        out.append((math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))))
    return out


@dataclass(frozen=True, slots=True)
class Projection:
    """Local equirectangular projection fitted to a rectangle (keeps the aspect)."""

    lat0: float
    lon0: float
    scale: float
    cx: float
    cy: float
    mx: float
    my: float

    @classmethod
    def fit(cls, points: Sequence[tuple[float, float]], rect: Rect, pad: float) -> Projection:
        lat0 = sum(p[0] for p in points) / len(points)
        lon0 = points[0][1]
        k = math.cos(math.radians(lat0))
        xs = [_wrap(p[1] - lon0) * k for p in points]
        ys = [-p[0] for p in points]
        w = max(1e-6, max(xs) - min(xs))
        h = max(1e-6, max(ys) - min(ys))
        scale = min((rect.width - 2 * pad) / w, (rect.height - 2 * pad) / h)
        return cls(
            lat0,
            lon0,
            scale,
            rect.x + rect.width / 2,
            rect.y + rect.height / 2,
            (max(xs) + min(xs)) / 2,
            (max(ys) + min(ys)) / 2,
        )

    def xy(self, lat: float, lon: float) -> Point:
        x = _wrap(lon - self.lon0) * math.cos(math.radians(self.lat0))
        return self.cx + (x - self.mx) * self.scale, self.cy + (-lat - self.my) * self.scale


def _wrap(delta: float) -> float:
    return (delta + 180.0) % 360.0 - 180.0


def flown_and_left(s: Sighting) -> tuple[float, float] | None:
    route = s.route
    if route is None:
        return None
    a = s.aircraft
    flown = distance_km(route.origin.latitude, route.origin.longitude, a.latitude, a.longitude)
    left = distance_km(
        a.latitude, a.longitude, route.destination.latitude, route.destination.longitude
    )
    return flown, left


def km_text(km: float, units: Units) -> str:
    if units == "imperial":
        return f"{round(km / KM_PER_NM, -1):,.0f} nm"
    return f"{round(km, -1):,.0f} km"


def draw_route(canvas: Canvas, scene: Scene, body: Rect, s: Sighting) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    if m.tall:
        chart, info = stack(body, [0.55, 0.45], gap=m.gap)
    else:
        chart, info = stack(body, [0.62, 0.38], gap=m.gap * 2, vertical=False)
    inner = panel(canvas, style, chart) if not style.eink else chart
    _chart(canvas, scene, inner, s)
    _info(canvas, scene, info, s)


def _chart(canvas: Canvas, scene: Scene, rect: Rect, s: Sighting) -> None:
    route = s.route
    if route is None:
        return
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    a = s.aircraft
    origin = (route.origin.latitude, route.origin.longitude)
    dest = (route.destination.latitude, route.destination.longitude)
    arc = great_circle(origin, dest)
    label = m.label_for(style) if style.eink else m.small
    pad = max(m.em * 1.8, width_of("WWW", round(m.em * 1.2), "semibold") * 0.6)
    proj = Projection.fit([*arc, scene.home, (a.latitude, a.longitude)], rect, pad)
    pts = [proj.xy(*p) for p in arc]
    f = max(0.0, min(1.0, s.progress or 0.0))
    split = max(1, min(len(pts) - 1, round(f * (len(pts) - 1))))
    plane = proj.xy(a.latitude, a.longitude)
    home = proj.xy(*scene.home)
    ink = tint(scene, s)
    _basemap(canvas, style, rect, proj)
    with Pen(canvas, style, rect) as pen:
        _graticule(pen, proj, rect, arc, style.faint if not style.eink else style.text)
        rest = pts[split:]
        for i, (p, q) in enumerate(itertools.pairwise(rest)):
            if i % 2 == 0:  # the way still to go, dashed
                pen.line([p, q], style.muted if not style.eink else style.text, 1.5)
        pen.line([*pts[:split], plane], ink, 3.5 if not style.eink else 3)
        for end, filled in ((pts[0], True), (pts[-1], False)):
            pen.circle(
                *end,
                5,
                fill=ink if filled else (style.panel if not style.eink else style.background),
                outline=ink,
                width=2,
            )
        pen.circle(
            *home,
            4,
            fill=style.background if style.eink else style.panel,
            outline=style.text,
            width=2,
        )
        pen.circle(*home, 1.5, fill=style.text)
        heading = a.track_deg if a.track_deg is not None else 90.0
        pen.circle(*plane, m.em * 0.75, fill=style.background if style.eink else style.panel)
        plane_glyph(
            pen,
            plane[0],
            plane[1],
            m.em * 0.7,
            heading,
            color=ink if not style.eink else style.text,
        )
    big = round(m.em * 1.2)
    glyph = m.em * 0.8
    obstacles = [
        Rect(round(plane[0] - glyph), round(plane[1] - glyph), round(2 * glyph), round(2 * glyph)),
        *(Rect(round(p[0] - 6), round(p[1] - 6), 12, 12) for p in (pts[0], pts[-1], home)),
        *(Rect(round(p[0] - 3), round(p[1] - 3), 6, 6) for p in pts[::2]),
    ]
    requests = [
        LabelRequest(
            pts[0][0], pts[0][1], width_of(route.origin.code, big, "semibold") + 2, cap(big) + 4
        ),
        LabelRequest(
            pts[-1][0],
            pts[-1][1],
            width_of(route.destination.code, big, "semibold") + 2,
            cap(big) + 4,
        ),
        LabelRequest(home[0], home[1], width_of("You", label, "semibold") + 2, cap(label) + 4),
    ]
    boxes = place_labels(requests[:2], rect.inset(2, 2), gap=8, obstacles=obstacles)
    taken = [b for b in boxes if b is not None]
    boxes += place_labels(
        requests[2:], rect.inset(2, 2), gap=round(glyph) + 4, obstacles=[*obstacles, *taken]
    )
    texts = (
        (route.origin.code, big, style.text),
        (route.destination.code, big, style.text),
        ("You", label, style.muted),
    )
    for (text, size, color), box in zip(texts, boxes, strict=True):
        if box is not None:
            draw_text(
                canvas,
                style,
                box.x + 1,
                box.y + 2 + cap(size),
                text,
                size=size,
                weight="semibold",
                color=color,
            )


LAND: tuple[int, int, int] = (30, 40, 37)
MIN_BASEMAP_DEGREES = 40.0
"""Below this longitude span the bundled land map is too coarse to show."""


def _basemap(canvas: Canvas, style: Style, rect: Rect, proj: Projection) -> None:
    """Muted land under the arc (from the bundled coarse map), when the view is wide enough."""
    k = math.cos(math.radians(proj.lat0))
    west = proj.lon0 + ((rect.x - proj.cx) / proj.scale + proj.mx) / k
    east = proj.lon0 + ((rect.right - proj.cx) / proj.scale + proj.mx) / k
    north = -((rect.y - proj.cy) / proj.scale + proj.my)
    south = -((rect.bottom - proj.cy) / proj.scale + proj.my)
    if east - west < MIN_BASEMAP_DEGREES or west < -180 or east > 180:  # noqa: PLR2004
        return
    top = MAP.top_latitude
    world = (top, top - MAP.height * MAP.degrees_per_pixel)
    mask = land_region(MAP.land, world, (west, east, north, south), (rect.width, rect.height))
    if style.eink:
        dots = ImageChops.multiply(
            mask, pattern_mask(Pattern.DOTS, rect.width, rect.height, (rect.x, rect.y))
        )
        canvas.image.paste(style.text, (rect.x, rect.y), dots)
        coast = mask.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v else 0)
        canvas.image.paste(style.text, (rect.x, rect.y), coast)
    else:
        canvas.image.paste(LAND, (rect.x, rect.y), mask)


def _graticule(
    pen: Pen,
    proj: Projection,
    rect: Rect,
    arc: list[tuple[float, float]],
    ink: tuple[int, int, int],
) -> None:
    """Small crosses where round parallels and meridians meet: a quiet sense of scale."""
    lats = [p[0] for p in arc]
    lons = [p[1] for p in arc]
    span = max(max(lats) - min(lats), abs(_wrap(max(lons) - min(lons))), 1.0)
    step = next((n for n in (1, 2, 5, 10, 15, 20, 30) if span / n <= 4), 30)  # noqa: PLR2004
    arm = 4
    lat = math.floor((min(lats) - 2 * span) / step) * step
    while lat <= max(lats) + 2 * span:
        lon = math.floor((proj.lon0 - 180) / step) * step
        while lon <= proj.lon0 + 180:
            x, y = proj.xy(lat, lon)
            if rect.x + arm < x < rect.right - arm and rect.y + arm < y < rect.bottom - arm:
                pen.line([(x - arm, y), (x + arm, y)], ink, 1)
                pen.line([(x, y - arm), (x, y + arm)], ink, 1)
            lon += step
        lat += step


def _info(canvas: Canvas, scene: Scene, rect: Rect, s: Sighting) -> None:
    route = s.route
    if route is None:
        return
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    label = m.label_for(style) if style.eink else m.small
    big = round(m.em * 1.25)
    y = rect.y
    for name, airport in (("From", route.origin), ("To", route.destination)):
        y += cap(label)
        draw_label(canvas, style, rect.x, y, name, size=label)
        y += m.gap // 2 + cap(big) + m.gap // 2
        city = (airport.city or airport.name or airport.code).title()
        draw_fitted(
            canvas,
            style,
            rect.x,
            y,
            f"{city} {airport.code}" if airport.city else city,
            width=rect.width,
            size=big,
            weight="semibold",
        )
        y += m.gap * 2
    split = flown_and_left(s)
    if split is not None:
        flown, left = split
        y += m.gap
        bar = Rect(rect.x, y, rect.width, max(4, m.em // 3))
        f = flown / max(1.0, flown + left)
        with Pen(canvas, style, bar.inset(-2, -2)) as pen:
            pen.rect(
                bar,
                fill=style.faint if not style.eink else style.background,
                outline=style.text if style.eink else None,
                radius=bar.height / 2,
            )
            done = Rect(bar.x, bar.y, max(bar.height, round(bar.width * f)), bar.height)
            pen.rect(done, fill=tint(scene, s), radius=bar.height / 2)
        y = bar.bottom + m.gap + cap(m.em)
        half = rect.width // 2
        draw_text(
            canvas, style, rect.x, y, km_text(flown, scene.units), size=m.em, weight="semibold"
        )
        draw_text(
            canvas,
            style,
            rect.right,
            y,
            km_text(left, scene.units),
            size=m.em,
            weight="semibold",
            align=Align.RIGHT,
        )
        y += m.gap // 2 + cap(label)
        draw_text(canvas, style, rect.x, y, "flown", size=label, color=style.muted)
        draw_text(
            canvas, style, rect.right, y, "to go", size=label, color=style.muted, align=Align.RIGHT
        )
        del half
    alt = altitude(s, scene.units)
    speed = s.aircraft.ground_speed_kt
    facts = [
        f"{alt} {altitude_unit(scene.units)}" if alt and alt != "Ground" else alt,
        f"{round(speed, -1 if scene.coarse else 0):.0f} kt" if speed is not None else None,
    ]
    line = "  ·  ".join(f for f in facts if f)
    if line and y + m.gap * 2 + cap(m.em) <= rect.bottom:
        draw_fitted(
            canvas, style, rect.x, rect.bottom, line, width=rect.width, size=m.em, color=style.muted
        )


# -- the LED matrix variant ----------------------------------------------------------------


def draw_matrix(canvas: Canvas, body: Rect, s: Sighting) -> None:
    """``LHR`` and ``JFK`` at the ends of a bowed arc, a dot where the aircraft is."""
    route = s.route
    if route is None:
        return
    font = load_font("5x8" if body.height >= 40 else "4x6")  # noqa: PLR2004
    codes = (route.origin.code, route.destination.code)
    y_text = body.bottom - font.line_height
    canvas.text(body.x, y_text, codes[0], font, TEXT)
    canvas.text(body.right, y_text, codes[1], font, TEXT, align=Align.RIGHT)
    x0 = body.x + font.text_width(codes[0]) // 2
    x1 = body.right - font.text_width(codes[1]) // 2
    base = y_text - 3
    height = max(4, min(body.height - font.line_height - 6, (x1 - x0) // 3))
    color = accent(s)
    f = max(0.0, min(1.0, s.progress or 0.0))
    steps = max(8, x1 - x0)
    for i in range(steps + 1):
        t = i / steps
        x = round(x0 + (x1 - x0) * t)
        y = round(base - 4 * height * t * (1 - t))
        canvas.pixel(x, y, color if t <= f else (FAINT if i % 2 else LABEL))
    px = round(x0 + (x1 - x0) * f)
    py = round(base - 4 * height * f * (1 - f))
    canvas.rect(px - 1, py - 1, 3, 3, TEXT, filled=True)
    canvas.rect(x0 - 1, base - 1, 3, 3, color, filled=True)
    canvas.rect(x1 - 1, base - 1, 3, 3, LABEL)
