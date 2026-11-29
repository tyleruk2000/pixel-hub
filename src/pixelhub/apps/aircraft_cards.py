"""The aircraft card in three densities, each at full size and compact (64x32).

* **friendly**: who (airline), where it is going (the route, big), what it is (a
  friendly type name), and one plain-language status line in the footer.
* **technical**: labelled compact numbers (ALT 9.9KFT, SPD 330KT, TRK 305° SW,
  VR +1.2KFPM, type, squawk).
* **classic**: the original card: every field at equal weight.

One colour per card (the airline's swatch, see ``aircraft_status.accent``); the rest
is neutral. When the route and progress are known, a 1-px line along the bottom edge
shows how much of the trip is flown.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.aircraft_art import arrow, silhouette
from pixelhub.apps.aircraft_sky import (
    Sighting,
    Units,
    altitude_text,
    distance_text,
    silhouette_for,
)
from pixelhub.apps.aircraft_status import accent, compact_altitude, compact_rate
from pixelhub.providers.aircraft_types import type_name
from pixelhub.providers.geo import compass_point, octant
from pixelhub.sdk import RGB, Align, Rect, load_font
from pixelhub.sdk.screen import CAUTION, FAINT, GOOD, LABEL, TEXT, fit_text, largest_font
from pixelhub.sdk.widgets import MISSING, draw_progress

if TYPE_CHECKING:
    from pixelhub.render import Canvas

ROUTE_ARROW = "→"


def climb(rate: int | None) -> tuple[str, RGB] | None:
    if rate is None or abs(rate) < 200:  # noqa: PLR2004 - level flight
        return None
    return ("↑", GOOD) if rate > 0 else ("↓", CAUTION)


def heading_octant(s: Sighting) -> int:
    return octant(s.aircraft.track_deg) if s.aircraft.track_deg is not None else 0


def progress_edge(canvas: Canvas, s: Sighting) -> None:
    """A 1-px route-progress line along the very bottom: flown solid, the rest dim."""
    if s.progress is None:
        return
    y = canvas.height - 1
    flown = round(max(0.0, min(1.0, s.progress)) * canvas.width)
    canvas.hline(0, y, canvas.width, FAINT)
    canvas.hline(0, y, flown, accent(s))


def route_text(s: Sighting) -> str | None:
    if s.route is None:
        return None
    return f"{s.route.origin.code}{ROUTE_ARROW}{s.route.destination.code}"


def identity(s: Sighting) -> str:
    """Who: the airline's name, else the callsign or registration."""
    return s.airline.upper() if s.airline else s.label


# -- friendly ------------------------------------------------------------------------------


def friendly(canvas: Canvas, body: Rect, s: Sighting, units: Units) -> None:
    a = s.aircraft
    tiny = load_font("4x6")
    color = accent(s)
    canvas.blit(silhouette(silhouette_for(a), heading_octant(s)), body.x, body.y + 1, color)
    x = body.x + 19
    who = identity(s)
    font = largest_font(who, body.right - x, ("7x13B", "6x10", "5x8"))
    canvas.text(x, body.y, fit_text(who, font, body.right - x), font, TEXT)
    # Under the name: the callsign (when the name took its place) and distance.
    detail = [s.label] if s.airline else []
    detail.append(f"{distance_text(s.distance_km, units)} {compass_point(s.bearing)}")
    canvas.text(x, body.y + 13, fit_text("  ".join(detail), tiny, body.right - x), tiny, LABEL)
    # The route, big; without one, the type and registration take the slot.
    nice = type_name(a.type_code)
    route = route_text(s)
    y = body.y + 22
    if route is not None:
        big = largest_font(route, body.width, ("9x18B", "7x13B"))
        canvas.text(body.x, y - 1, route, big, TEXT)
        third = " ".join(t for t in (nice, a.registration) if t)
    else:
        slot = " ".join(t for t in (a.type_code, a.registration) if t) or MISSING
        big = largest_font(slot, body.width, ("7x13B", "6x10", "5x8"))
        canvas.text(body.x, y, slot, big, TEXT if slot != MISSING else FAINT)
        third = nice if nice and nice != a.type_code else ""
    small = load_font("5x8")
    canvas.text(body.x, body.bottom - 8, fit_text(third, small, body.width), small, LABEL)


def friendly_compact(canvas: Canvas, body: Rect, s: Sighting, units: Units) -> None:
    """The route (or callsign) big beside a heading arrow; the app adds a status line."""
    del units
    canvas.blit(arrow(heading_octant(s)), body.x, body.y + 3, accent(s))
    main = route_text(s) or s.label
    font = largest_font(main, body.width - 9, ("7x13B", "6x10", "5x8"))
    canvas.text(body.x + 9, body.y, fit_text(main, font, body.width - 9), font, TEXT)


# -- technical -----------------------------------------------------------------------------


def _metric(canvas: Canvas, x: int, y: int, label: str, value: str | None) -> None:
    tiny, small = load_font("4x6"), load_font("5x8")
    canvas.text(x, y + 1, label, tiny, LABEL)
    shown = value if value is not None else MISSING
    canvas.text(x + 17, y, shown, small, TEXT if value is not None else FAINT)


def metrics(s: Sighting, units: Units) -> list[tuple[str, str | None]]:
    a = s.aircraft
    alt = "GND" if a.on_ground else compact_altitude(a.altitude_ft, units)
    speed = None if a.ground_speed_kt is None else f"{round(a.ground_speed_kt)}KT"
    track = (
        None
        if a.track_deg is None
        else f"{round(a.track_deg) % 360:03d}° {compass_point(a.track_deg)}"
    )
    return [
        ("ALT", alt),
        ("SPD", speed),
        ("TRK", track),
        ("VR", compact_rate(a.vertical_rate_fpm, units)),
        ("TYP", a.type_code),
        ("SQK", a.squawk),
    ]


def technical(canvas: Canvas, body: Rect, s: Sighting, units: Units) -> None:
    big, small, tiny = load_font("7x13B"), load_font("5x8"), load_font("4x6")
    canvas.blit(
        silhouette(silhouette_for(s.aircraft), heading_octant(s)), body.x, body.y + 1, accent(s)
    )
    x = body.x + 19
    dist = distance_text(s.distance_km, units)
    canvas.text(body.right, body.y + 1, dist, small, TEXT, align=Align.RIGHT)
    point = compass_point(s.bearing)
    canvas.text(body.right, body.y + 10, point, tiny, LABEL, align=Align.RIGHT)
    room = body.right - x - small.text_width(dist) - 3
    canvas.text(x, body.y, fit_text(s.label, big, room), big, TEXT)
    who = s.airline.upper() if s.airline else (s.aircraft.registration or "")
    canvas.text(x, body.y + 13, fit_text(who, tiny, body.right - x - 14), tiny, LABEL)
    half = body.width // 2 + 2
    for i, (label, value) in enumerate(metrics(s, units)):
        _metric(canvas, body.x + (i % 2) * half, body.y + 21 + (i // 2) * 9, label, value)


def technical_compact(canvas: Canvas, body: Rect, s: Sighting, units: Units) -> None:
    tiny, small = load_font("4x6"), load_font("5x8")
    canvas.blit(arrow(heading_octant(s)), body.x, body.y, accent(s))
    canvas.text(body.x + 9, body.y, fit_text(s.label, small, body.width - 9), small, TEXT)
    values = dict(metrics(s, units))
    track = None if s.aircraft.track_deg is None else f"{round(s.aircraft.track_deg) % 360:03d}"
    rows = (
        [values["ALT"], values["SPD"]],
        [f"VR {values['VR'] or MISSING}", track],
    )
    for i, parts in enumerate(rows):
        shown = [p or MISSING for p in parts]
        while len(shown) > 1 and tiny.text_width(" ".join(shown)) > body.width:
            shown.pop()  # drop a whole value rather than cut one short
        canvas.text(body.x, body.y + 9 + i * 7, " ".join(shown), tiny, TEXT)


# -- classic -------------------------------------------------------------------------------


def classic(canvas: Canvas, body: Rect, s: Sighting, units: Units) -> None:
    a = s.aircraft
    big, small, tiny = load_font("7x13B"), load_font("5x8"), load_font("4x6")
    canvas.blit(
        silhouette(silhouette_for(a), heading_octant(s)),
        body.x + 2,
        body.y + 2,
        accent(s, by_airline=False),
    )
    x = body.x + 21
    dist = distance_text(s.distance_km, units)
    canvas.text(body.right, body.y + 1, dist, small, TEXT, align=Align.RIGHT)
    point = compass_point(s.bearing)
    canvas.text(body.right, body.y + 11, point, tiny, LABEL, align=Align.RIGHT)
    canvas.blit(
        arrow(octant(s.bearing)), body.right - tiny.text_width(point) - 9, body.y + 10, LABEL
    )
    room = body.right - x - small.text_width("00.0KM") - 3
    canvas.text(x, body.y, fit_text(s.label, big, room), big, TEXT)
    airline = s.airline.upper() if s.airline else MISSING
    canvas.text(
        x,
        body.y + 13,
        fit_text(airline, tiny, body.right - x - 22),
        tiny,
        LABEL if s.airline else FAINT,
    )
    y = body.y + 21
    cx = body.x + 1
    cx += canvas.text(cx, y, a.type_code or MISSING, small, TEXT if a.type_code else FAINT) + 5
    if a.registration and a.registration != s.label:
        canvas.text(cx, y, a.registration, small, LABEL)
    if s.route is not None:
        route = f"{s.route.origin.code}-{s.route.destination.code}"
        canvas.text(body.right, y, route, small, TEXT, align=Align.RIGHT)
        draw_progress(
            canvas,
            Rect(body.x + 1, y + 10, body.width - 1, 1),
            s.progress,
            accent(s, by_airline=False),
        )
    y = body.bottom - 8
    alt = "GND" if a.on_ground else altitude_text(a.altitude_ft, units)
    ax = body.x + 1 + canvas.text(body.x + 1, y, alt or MISSING, small, TEXT if alt else FAINT)
    if (rate := climb(a.vertical_rate_fpm)) is not None:
        canvas.text(ax, y, rate[0], small, rate[1])
    speed = MISSING if a.ground_speed_kt is None else f"{round(a.ground_speed_kt)}KT"
    canvas.text(
        body.x + 72,
        y,
        speed,
        small,
        TEXT if a.ground_speed_kt is not None else FAINT,
        align=Align.CENTER,
    )
    track = MISSING if a.track_deg is None else f"{round(a.track_deg) % 360:03d}°"
    canvas.text(
        body.right, y, track, small, TEXT if a.track_deg is not None else FAINT, align=Align.RIGHT
    )


def classic_compact(canvas: Canvas, body: Rect, s: Sighting, units: Units) -> None:
    a = s.aircraft
    small, tiny = load_font("5x8"), load_font("4x6")
    canvas.blit(arrow(heading_octant(s)), body.x, body.y, accent(s, by_airline=False))
    canvas.text(body.x + 9, body.y, fit_text(s.label, small, body.width - 9), small, TEXT)
    dist = distance_text(s.distance_km, units)
    canvas.text(body.right, body.y + 9, dist, tiny, TEXT, align=Align.RIGHT)
    second = s.airline.upper() if s.airline else (a.type_code or MISSING)
    room = body.width - tiny.text_width(dist) - 3
    canvas.text(body.x, body.y + 9, fit_text(second, tiny, room), tiny, LABEL)
    y = body.y + 17
    alt = "GND" if a.on_ground else altitude_text(a.altitude_ft, units)
    ax = body.x + canvas.text(body.x, y, alt or MISSING, tiny, TEXT if alt else FAINT)
    if (rate := climb(a.vertical_rate_fpm)) is not None:
        canvas.text(ax, y, rate[0], tiny, rate[1])
    speed = MISSING if a.ground_speed_kt is None else f"{round(a.ground_speed_kt)}KT"
    canvas.text(body.right, y, speed, tiny, TEXT, align=Align.RIGHT)
