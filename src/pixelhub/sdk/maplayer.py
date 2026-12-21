"""Drawing the bundled vector basemap (``sdk.basemap``) for a ``mapping`` view.

``draw_basemap`` paints sea, land, lakes, islands, coasts and country borders inside a
rectangle, in either style: on colour screens dark land on a near-black sea with
muted hairlines (anti-aliased, 3x supersampled); on paper, land as a light 1-bit
dot tint (or plain) with hairline coasts and borders. The layer is cached per
view, size and look, so a page that only moves a marker re-renders in a few ms.

``draw_places`` adds small city labels where they do not collide with anything
the page lists as an obstacle (the route, markers, text).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from PIL import Image, ImageChops, ImageDraw

from pixelhub.sdk.basemap import Scale, basemap
from pixelhub.sdk.hires import cap, draw_text, weight_for, width_of
from pixelhub.sdk.labels import LabelRequest, overlaps, place_labels
from pixelhub.sdk.mapping import AzimuthalView, EquirectView, View, clip_polygon
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pattern, Pen, pattern_mask

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.basemap import Basemap, Ring
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.vector import Point

SUPERSAMPLE = 3
HIDE_BEYOND = 95.0
"""Azimuthal views: rings with a point farther than this (degrees) are not drawn."""


@dataclass(frozen=True, slots=True)
class MapLook:
    sea: RGB
    land: RGB
    coast: RGB
    border: RGB
    pattern: Pattern | None = None
    """Paper: fill land with this pattern instead of solid (None: leave it white)."""


def map_look(style: Style, *, tinted: bool = True) -> MapLook:
    """The basemap colours for ``style``: dark land on a near-black sea, or ink on paper."""
    if style.eink:
        ink = style.text
        return MapLook(style.background, ink, ink, ink, Pattern.DOTS if tinted else None)
    return MapLook((5, 8, 11), (28, 35, 38), (66, 78, 82), (50, 60, 64))


def _project(view: View, ring: Ring, width: float) -> list[list[Point]]:
    """Screen copies of a (lon, lat) ring: one, or two where it straddles the seam."""
    if isinstance(view, AzimuthalView):
        if any(view.angle(lat, lon) > HIDE_BEYOND for lon, lat in ring):
            return []
        return [[view.xy(lat, lon) for lon, lat in ring]]
    if not isinstance(view, EquirectView):
        return [[view.xy(lat, lon) for lon, lat in ring]]
    pts: list[Point] = []
    lon_prev = None
    for lon, lat in ring:
        if lon_prev is None:
            lon_u = view.lon0 + ((lon - view.lon0 + 180.0) % 360.0 - 180.0)
        else:
            lon_u = lon_prev + ((lon - lon_prev + 180.0) % 360.0 - 180.0)
        lon_prev = lon_u
        pts.append((view.x_of(lon_u), view.y_of(lat)))
    full = 360.0 * view.k * view.scale
    copies = [pts]
    xs = [x for x, _ in pts]
    if min(xs) < 0:
        copies.append([(x + full, y) for x, y in pts])
    if max(xs) > width:
        copies.append([(x - full, y) for x, y in pts])
    return copies


def _visible(points: Sequence[Point], w: float, h: float) -> bool:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return max(xs) >= 0 and min(xs) <= w and max(ys) >= 0 and min(ys) <= h


def _fill_land(
    view: View,
    size: tuple[int, int],
    ss: int,
    data: Basemap,
    *,
    ld: ImageDraw.ImageDraw,
    dl: ImageDraw.ImageDraw,
    look: MapLook,
) -> None:
    """Paint water over country polygons, then restore islands inside lakes."""
    w, h = size
    box = (-4.0, -4.0, w + 4.0, h + 4.0)
    for polygons, fill in ((data.land, 255), (data.lakes, 0), (data.islands, 255)):
        for ring in polygons:
            for pts in _project(view, ring, w):
                if not _visible(pts, w, h):
                    continue
                clipped = clip_polygon(pts, box)
                if len(clipped) >= 3:  # noqa: PLR2004
                    ld.polygon([(x * ss, y * ss) for x, y in clipped], fill=fill)
                    if polygons is not data.land:
                        # Trace the original shore, never the clipping rectangle.
                        dl.line(
                            [(x * ss, y * ss) for x, y in [*pts, pts[0]]],
                            fill=(*look.coast, 255),
                            width=ss,
                        )


@lru_cache(maxsize=12)
def _layer(
    view: View, size: tuple[int, int], scale: Scale, look: MapLook, *, paper: bool
) -> Image.Image:
    w, h = size
    ss = 1 if paper else SUPERSAMPLE
    big = (w * ss, h * ss)
    data = basemap(scale)
    land = Image.new("L", big)
    lines = Image.new("RGBA", big, (0, 0, 0, 0))
    ld, dl = ImageDraw.Draw(land), ImageDraw.Draw(lines)
    _fill_land(view, size, ss, data, ld=ld, dl=dl, look=look)
    for layer, colour, width in ((data.borders, look.border, 1), (data.coast, look.coast, 1)):
        for ring in layer:
            for pts in _project(view, ring, w):
                if not _visible(pts, w, h):
                    continue
                run: list[Point] = []
                for p in pts:
                    if run and abs(p[0] - run[-1][0]) > w:  # wrapped round the world
                        dl.line(
                            [(x * ss, y * ss) for x, y in run],
                            fill=(*colour, 255),
                            width=width * ss,
                        )
                        run = []
                    run.append(p)
                if len(run) > 1:
                    dl.line(
                        [(x * ss, y * ss) for x, y in run], fill=(*colour, 255), width=width * ss
                    )
    image = Image.new("RGB", big, look.sea)
    mask = (
        land
        if look.pattern is None
        else ImageChops.multiply(land, pattern_mask(look.pattern, *big, (0, 0)))
    )
    if not paper or look.pattern is not None:
        image.paste(look.land, (0, 0), mask)
    image.paste(lines, (0, 0), lines)
    return image.reduce(ss) if ss > 1 else image


def local(view: View, rect: Rect) -> View:
    """``view`` with its origin moved to the rectangle's corner."""
    return dataclasses.replace(view, cx=view.cx - rect.x, cy=view.cy - rect.y)  # type: ignore[type-var]


def draw_basemap(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    view: View,
    *,
    scale: Scale = "110m",
    look: MapLook | None = None,
) -> None:
    """Sea, land, coasts and borders inside ``rect`` (cached per view and size)."""
    chosen = look or map_look(style)
    layer = _layer(
        _rounded(local(view, rect)), (rect.width, rect.height), scale, chosen, paper=style.eink
    )
    canvas.image.paste(layer, (rect.x, rect.y))


def _rounded(view: View) -> View:
    """Views that differ by less than a pixel share a cached layer."""
    if isinstance(view, EquirectView):
        return dataclasses.replace(
            view,
            lon0=round(view.lon0, 3),
            lat_ts=round(view.lat_ts, 2),
            lat_c=round(view.lat_c, 3),
            scale=round(view.scale, 3),
        )
    if isinstance(view, AzimuthalView):
        return dataclasses.replace(
            view, lat0=round(view.lat0, 3), lon0=round(view.lon0, 3), scale=round(view.scale, 6)
        )
    return view


def draw_places(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    view: View,
    *,
    size: int,
    limit: int,
    obstacles: Sequence[Rect] = (),
    scale: Scale = "110m",
    color: RGB | None = None,
) -> list[Rect]:
    """Up to ``limit`` city names (most prominent first) with a small dot, never over an
    obstacle or each other. Returns the boxes used (to avoid them elsewhere)."""
    ink = color or style.muted
    candidates = []
    for place in basemap(scale).places:
        x, y = view.xy(place.latitude, place.longitude)
        if rect.x + 4 <= x <= rect.right - 4 and rect.y + 4 <= y <= rect.bottom - 4:
            dot = Rect(round(x) - 3, round(y) - 3, 7, 7)
            if not any(overlaps(dot, box) for box in obstacles):
                candidates.append((place.name, x, y))
    requests = [
        LabelRequest(
            x, y, width_of(name, size, weight_for(style, size, "regular")) + 4, cap(size) + 8
        )
        for name, x, y in candidates
    ]
    dots = [Rect(round(x) - 2, round(y) - 2, 5, 5) for _, x, y in candidates]
    boxes = place_labels(requests, rect.inset(2, 2), gap=4, obstacles=[*obstacles, *dots])
    used: list[Rect] = []
    shown = [(c, b) for c, b in zip(candidates, boxes, strict=True) if b is not None][:limit]
    with Pen(canvas, style, rect) as pen:
        for (_, x, y), _box in shown:
            pen.dot(x, y, 1.6 if not style.eink else 1.5, ink)
    for (name, _, _), box in shown:
        if box is not None:
            if style.eink:
                canvas.rect(box.x, box.y, box.width, box.height, style.background, filled=True)
            draw_text(canvas, style, box.x + 2, box.y + 3 + cap(size), name, size=size, color=ink)
            used.append(box)
    return used
