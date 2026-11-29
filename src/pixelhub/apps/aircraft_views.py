"""The aircraft app's native layouts for e-paper and colour screens (the ``view`` option).

Every view draws from the same ``Scene`` (``aircraft_hires``: the app's sky,
freshness and settings, no extra requests): ``card`` (the default), ``radar``,
``route``, ``split_flap`` and ``sky``. This module holds the card, the idle page
and the dispatcher; the other views have a module each.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from pixelhub.apps import aircraft_flap, aircraft_radar, aircraft_route, aircraft_scene
from pixelhub.apps.aircraft_cards import identity
from pixelhub.apps.aircraft_hires import (
    Scene,
    View,
    altitude,
    altitude_unit,
    climb,
    climb_unit,
    distance,
    livery,
    place_name,
    plane_glyph,
    speed,
    status_text,
    tint,
)
from pixelhub.apps.aircraft_profiles import fit_length, profile_for, render
from pixelhub.providers.aircraft_types import type_name
from pixelhub.providers.geo import compass_point
from pixelhub.render import Align
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, draw_text, width_of
from pixelhub.sdk.page import draw_page, draw_page_notice
from pixelhub.sdk.panels import panel, stack, value_tile
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.vector import Pen

if TYPE_CHECKING:
    from pixelhub.apps.aircraft_sky import Sighting
    from pixelhub.render import Canvas
    from pixelhub.sdk.flaps import FlapBoard


# -- the card ------------------------------------------------------------------------------


def draw_card(canvas: Canvas, scene: Scene, body: Rect, s: Sighting) -> None:
    """Who, where it is going, what it is doing; an illustration; four readings."""
    m = Metrics.of(canvas.width, canvas.height)
    g = m.gap
    if m.tall:
        info_h = identity_height(m, scene.style)
        art, info, tiles = stack(body, [1.0, info_h, int(body.height * 0.3)], gap=g * 2)
        _illustration(canvas, scene, art, s)
        _identity(canvas, scene, info, s)
        _tiles(canvas, scene, tiles, s, columns=2)
        return
    upper, tiles = stack(body, [0.64, 0.36], gap=g)
    info, art = stack(upper, [0.58, 0.42], gap=g * 2, vertical=False)
    _identity(canvas, scene, info, s)
    _illustration(canvas, scene, art, s)
    _tiles(canvas, scene, tiles, s, columns=4)


def identity_height(m: Metrics, style: Style) -> int:
    """What the identity block needs: name, detail, the route, the status line."""
    label = m.label_for(style) if style.eink else m.small
    route = cap(round(m.em * 2.2)) + m.gap + cap(label)
    return cap(round(m.em * 1.7)) + 3 * m.gap + cap(m.em) + route + 2 * m.gap + cap(m.em) + 2


def _identity(canvas: Canvas, scene: Scene, rect: Rect, s: Sighting) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    a = s.aircraft
    big = round(m.em * 1.7)
    y = rect.y + cap(big)
    draw_fitted(
        canvas,
        style,
        rect.x,
        y,
        identity(s).title() if s.airline else s.label,
        width=rect.width,
        size=big,
        weight="semibold",
    )
    detail = " · ".join(t for t in ((s.label if s.airline else None), a.registration) if t)
    y += m.gap + cap(m.em)
    if detail:
        draw_fitted(
            canvas, style, rect.x, y, detail, width=rect.width, size=m.em, color=style.muted
        )
    route_h = rect.bottom - y - (cap(m.em) + 2 * m.gap)
    route_rect = Rect(rect.x, y + m.gap, rect.width, max(cap(m.em) * 2, route_h))
    if s.route is not None:
        _route_line(canvas, scene, route_rect, s)
    else:
        name = type_name(a.type_code) or "Unknown type"
        size = min(round(m.em * 1.5), max(m.em, route_rect.height // 2))
        draw_fitted(
            canvas,
            style,
            rect.x,
            route_rect.y + (route_rect.height + cap(size)) // 2,
            name,
            width=rect.width,
            size=size,
            weight="semibold",
        )
    words = status_text(s, scene.units, m.em, rect.width, route_shown=s.route is not None)
    draw_text(
        canvas,
        style,
        rect.x,
        rect.bottom - 2,
        words,
        size=m.em,
        color=style.muted if not style.eink else style.text,
    )


def _route_line(canvas: Canvas, scene: Scene, rect: Rect, s: Sighting) -> None:
    """``LHR ─✈── JFK`` with city names under the codes and the flown part solid."""
    route = s.route
    if route is None:
        return
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    label = m.label_for(style) if style.eink else m.small
    size = min(round(m.em * 2.6), max(m.em, int((rect.height - cap(label) - m.gap) / 0.698)))
    codes = (route.origin.code, route.destination.code)
    widths = [width_of(c, size, "semibold") for c in codes]
    base = rect.y + cap(size)
    draw_text(canvas, style, rect.x, base, codes[0], size=size, weight="semibold")
    draw_text(
        canvas, style, rect.right, base, codes[1], size=size, weight="semibold", align=Align.RIGHT
    )
    cities = (
        route.origin.city or route.origin.name,
        route.destination.city or route.destination.name,
    )
    for i, city in enumerate(cities):
        if city:
            x = rect.x if i == 0 else rect.right
            draw_fitted(
                canvas,
                style,
                x,
                base + m.gap + cap(label),
                place_name(city),
                width=rect.width // 2 - m.gap,
                size=label,
                color=style.muted,
                align=Align.LEFT if i == 0 else Align.RIGHT,
            )
    x0, x1 = rect.x + widths[0] + m.gap * 2, rect.right - widths[1] - m.gap * 2
    if x1 - x0 < m.em * 2:
        return
    y = base - cap(size) / 2
    f = max(0.0, min(1.0, s.progress or 0.0))
    xp = x0 + (x1 - x0) * f
    ink = tint(scene, s)
    with Pen(canvas, style, Rect(x0 - 4, round(y - m.em), x1 - x0 + 8, 2 * m.em)) as pen:
        pen.dashed(
            (xp, y),
            (x1, y),
            style.muted if not style.eink else style.text,
            width=1.5,
            dash=4,
            gap=4,
        )
        pen.line([(x0, y), (xp, y)], ink, 3)
        pen.circle(x0, y, 3.5, fill=ink)
        pen.circle(
            x1,
            y,
            3.5,
            fill=style.panel if not style.eink else style.background,
            outline=style.text,
            width=1.5,
        )
        plane_glyph(pen, xp, y, m.em * 0.55, 90.0, color=ink)


def _illustration(canvas: Canvas, scene: Scene, rect: Rect, s: Sighting) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    inner = panel(canvas, style, rect) if not style.eink else rect
    label = m.label_for(style) if style.eink else m.small
    caption_h = cap(label) + m.gap
    room = Rect(inner.x, inner.y, inner.width, inner.height - caption_h)
    profile = profile_for(s.aircraft)
    length = fit_length(profile, room.width - 2 * m.gap, room.height - m.gap)
    if length >= 40:  # noqa: PLR2004
        heading = s.aircraft.track_deg
        right = heading is None or heading < 180  # noqa: PLR2004
        art = render(profile, length, livery(s), paper=style.eink, facing_right=right)
        x = room.x + (room.width - art.width) // 2
        y = room.y + (room.height - art.height) // 2
        canvas.image.paste(art, (x, y), art)
    words = " · ".join(
        t
        for t in (
            type_name(s.aircraft.type_code),
            s.aircraft.type_code
            if type_name(s.aircraft.type_code) != s.aircraft.type_code
            else None,
        )
        if t
    )
    draw_fitted(
        canvas,
        style,
        inner.x + inner.width // 2,
        inner.bottom,
        words or "Type unknown",
        width=inner.width,
        size=label,
        color=style.muted,
        align=Align.CENTER,
    )


def _tiles(canvas: Canvas, scene: Scene, rect: Rect, s: Sighting, *, columns: int) -> None:
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    units = scene.units
    readings = [
        ("Altitude", altitude(s, units), altitude_unit(units) if not s.aircraft.on_ground else ""),
        ("Speed", speed(s, coarse=scene.coarse), "kt"),
        ("Distance", distance(s.distance_km, units, coarse=scene.coarse), compass_point(s.bearing)),
        (
            "Vertical",
            climb(s, units),
            climb_unit(units) if (s.aircraft.vertical_rate_fpm or 0) else "",
        ),
    ]
    rows = 1 if columns == len(readings) else 2
    cells = [
        c
        for row in stack(rect, [1.0] * rows, gap=m.gap)
        for c in stack(row, [1.0] * columns, gap=m.gap, vertical=False)
    ]
    for (label, value, unit), cell in zip(readings, cells, strict=False):
        text, unit_text = value, unit
        if value is not None and label == "Distance":
            text, unit_text = value.split(" ")[0], f"{value.split(' ')[1]} {unit}"
        if value == "Level":
            unit_text = ""
        value_tile(canvas, style, cell, label, text, unit=unit_text, framed=not style.eink)
        if style.eink and cell.x > rect.x:
            canvas.vline(cell.x - m.gap // 2, cell.y, cell.height, style.text)


# -- idle ------------------------------------------------------------------------------------


def draw_idle(canvas: Canvas, scene: Scene, body: Rect) -> None:
    """The sky is clear: say so, how far we watch and when one was last seen."""
    style, m = scene.style, Metrics.of(canvas.width, canvas.height)
    scope, words = stack(body, [0.5, 0.5], gap=m.gap * 2, vertical=m.tall)
    aircraft_radar.draw_scope(canvas, scene, scope, labels=False)
    detail = [f"Nothing within {radius_words(scene)}", scene.last_seen]
    if scene.sky.beyond:
        detail.append(f"{len(scene.sky.beyond)} farther out")
    draw_page_notice(canvas, style, words, "Sky is clear", detail)


# -- dispatch --------------------------------------------------------------------------------

TITLES: dict[View, str] = {
    "card": "Overhead",
    "radar": "Radar",
    "route": "Route",
    "split_flap": "Overhead",
    "sky": "Overhead",
    "track": "Overhead",
}


def radius_words(scene: Scene) -> str:
    """``25KM`` as ``25 km``."""
    return re.sub(r"(\d)([A-Z]+)$", r"\1 \2", scene.radius).lower()


def context_text(scene: Scene, view: View) -> str:
    n = len(scene.sky.in_range)
    within = f"within {radius_words(scene)}"
    if len(scene.shown) > 1 and not scene.style.eink and view != "radar":
        return f"{scene.index + 1} of {n} {within}"
    return f"{n} {within}" if n != 1 else f"1 {within}"


def draw(canvas: Canvas, scene: Scene, view: View, board: FlapBoard) -> bool:
    """Draw ``view`` (or the idle page); returns True while a flap row is still moving."""
    s = scene.subject
    if view == "track":  # no tracked flight to show: the card
        view = "card"
    if view == "sky" and s is not None:
        aircraft_scene.draw_sky(canvas, scene)
        return False
    if view == "route" and (s is None or s.route is None):
        view = "card"
    footer = scene.source
    if view == "radar" and scene.shown:
        nearest = scene.shown[0]
        n = len(scene.sky.in_range)
        away = distance(nearest.distance_km, scene.units, coarse=scene.coarse)
        footer = f"{n} contact{'s' if n != 1 else ''} · nearest {nearest.label} at {away}"
    title = TITLES[view]
    if view == "route" and s is not None:
        title = f"{s.label}"
    body = draw_page(
        canvas,
        scene.ctx,
        scene.style,
        title=title,
        context=context_text(scene, view) if scene.shown else f"watching {radius_words(scene)}",
        footer=footer,
        data=scene.data,
        updated=scene.fetched_at,
        status=tint(scene, s) if s is not None and view != "radar" else None,
    )
    if view == "radar":
        aircraft_radar.draw_radar(canvas, scene, body)
        return False
    if s is None:
        draw_idle(canvas, scene, body)
        return False
    if view == "route":
        aircraft_route.draw_route(canvas, scene, body, s)
        return False
    if view == "split_flap":
        return aircraft_flap.draw_board(canvas, scene, body, s, board)
    draw_card(canvas, scene, body, s)
    return False
