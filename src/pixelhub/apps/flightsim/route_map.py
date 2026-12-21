"""Shared Natural Earth map, planned route, and observed aircraft trail."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from pixelhub.render import load_font
from pixelhub.sdk.hires import cap, draw_text, width_of
from pixelhub.sdk.labels import LabelRequest, place_labels
from pixelhub.sdk.maplayer import draw_basemap
from pixelhub.sdk.mapping import fit_equirect, great_circle
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen, polar

if TYPE_CHECKING:
    from pixelhub.apps.flightsim.model import View
    from pixelhub.render import Canvas
    from pixelhub.sdk.basemap import Scale
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.mapping import EquirectView, LatLon
    from pixelhub.sdk.vector import Point

MATRIX_LIMIT = 110
DETAIL_SPAN = 28
MIN_SPAN = 0.36
FLIGHT_CYAN = (83, 198, 223)


def _arc(points: Sequence[LatLon]) -> tuple[LatLon, ...]:
    return tuple(
        point
        for start, end in itertools.pairwise(points)
        for point in great_circle(start, end, 12)[:-1]
    ) + tuple(points[-1:])


def _segments(view: EquirectView, points: Sequence[LatLon], width: int) -> list[list[Point]]:
    """A broad projection can have a seam even with antimeridian-aware fitting."""
    parts: list[list[Point]] = [[]]
    for point in points:
        xy = view.xy(*point)
        if parts[-1] and abs(xy[0] - parts[-1][-1][0]) > width / 2:
            parts.append([])
        parts[-1].append(xy)
    return parts


def draw_map(canvas: Canvas, style: Style, rect: Rect, view: View, *, bitmap: bool = False) -> None:
    route = _arc(view.progress.route_positions)
    points = (*route, *view.trail, *((view.position,) if view.position is not None else ()))
    if not points:
        return
    tiny = bitmap and rect.width < MATRIX_LIMIT
    pad = min(rect.width, rect.height) * (0.1 if bitmap else 0.15)
    projection = fit_equirect(points, rect, pad=pad, min_span=MIN_SPAN)
    scale: Scale = "50m" if projection.scale * DETAIL_SPAN > rect.height else "110m"
    draw_basemap(canvas, style, rect, projection, scale=scale)
    tracked = style.signal(FLIGHT_CYAN)
    runway = style.text
    planned = style.accent
    markers = []
    size = 2.0 if bitmap else 5.0
    with Pen(canvas, style, rect) as pen:
        for segment in _segments(projection, route, rect.width):
            for point in segment[::2]:
                pen.circle(*point, 0.6 if bitmap else 1.25, fill=planned)
        for segment in _segments(projection, view.trail, rect.width):
            pen.line(segment, tracked, 1.2 if bitmap else 2.5)
        endpoints = (
            (view.progress.origin, view.progress.origin_position),
            (view.progress.destination, view.progress.destination_position),
        )
        for code, position in endpoints:
            if code is not None and position is not None:
                x, y = projection.xy(*position)
                pen.circle(x, y, size, outline=runway, fill=style.background)
                markers.append((code, x, y))
        if view.position is not None:
            x, y = projection.xy(*view.position)
            if view.map_heading is None:
                pen.circle(x, y, size + 1, fill=tracked, outline=style.background, width=2)
            else:
                _aircraft(pen, style, (x, y), view.map_heading, size)
        pen.rect(rect, outline=style.border)
    if markers and not tiny:
        _labels(canvas, style, rect, markers, bitmap=bitmap)
    if not bitmap:
        draw_text(
            canvas,
            style,
            rect.x + 8,
            rect.y + 19,
            "N",
            size=14,
            color=style.muted,
            weight="semibold",
        )


def _aircraft(pen: Pen, style: Style, pos: Point, heading: float, size: float) -> None:
    x, y = pos
    tip = polar(x, y, size * 2.3, heading)
    left_wing = polar(x, y, size * 1.65, heading - 132)
    tail = polar(x, y, size * 0.7, heading + 180)
    right_wing = polar(x, y, size * 1.65, heading + 132)
    pen.polygon(
        (tip, left_wing, tail, right_wing),
        fill=style.signal(FLIGHT_CYAN),
        outline=style.background,
    )


def _labels(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    markers: list[tuple[str, float, float]],
    *,
    bitmap: bool,
) -> None:
    width: Callable[[str], int]
    if bitmap:
        font = load_font("4x6")
        width = font.text_width
        height = font.line_height
    else:
        width = lambda label: width_of(label, 15, "semibold")  # noqa: E731
        height = cap(15) + 5
    requests = [LabelRequest(x, y, width(label) + 4, height + 2) for label, x, y in markers]
    boxes = place_labels(requests, rect.inset(2, 2), gap=3 if bitmap else 8)
    for (label, _, _), box in zip(markers, boxes, strict=True):
        if box is None:
            continue
        canvas.rect(box.x, box.y, box.width, box.height, style.background, filled=True)
        if bitmap:
            canvas.text(box.x + 2, box.y + 1, label, load_font("4x6"), style.text)
        else:
            draw_text(
                canvas,
                style,
                box.x + 2,
                box.y + cap(15) + 2,
                label,
                size=15,
                weight="semibold",
            )
