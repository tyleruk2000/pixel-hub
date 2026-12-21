"""Shared pieces of the radio apps (APRS, Meshtastic, MeshCore): formatting, the tiny
station glyphs, the matrix radar plot and the message card.

Glyphs are PixelHub's own 5x5 pixel art, one per class of station (vehicle,
person, home, digipeater/iGate, weather, aircraft, boat, object), never copies
of APRS client symbol sets.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

from pixelhub.apps.tiles_screens import wrap
from pixelhub.providers.geo import bearing_deg, compass_point, distance_km
from pixelhub.render import RGB, Align, load_font
from pixelhub.sdk.data import format_age
from pixelhub.sdk.screen import FAINT, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, PixelArt

if TYPE_CHECKING:
    from pixelhub.render import Canvas
    from pixelhub.sdk import Location
    from pixelhub.sdk.screen import Rect

Units = Literal["metric", "imperial"]
KM_PER_MI = 1.609344
CALLSIGN_PATTERN = r"^[A-Za-z0-9]{3,6}(?:-[A-Za-z0-9]{1,2})?$"
"""APRS-IS login rules (aprs-is.net): 3-6 alphanumerics, optional 1-2 character SSID."""
WATCH_PATTERN = r"^[A-Za-z0-9]{1,6}(?:-[A-Za-z0-9]{1,2})?\*?$"
CALLSIGN_RE = re.compile(CALLSIGN_PATTERN)


class Glyph(StrEnum):
    VEHICLE = "vehicle"
    PERSON = "person"
    HOME = "home"
    RELAY = "relay"
    """Digipeater, iGate, repeater, router."""
    WEATHER = "weather"
    AIR = "air"
    BOAT = "boat"
    OBJECT = "object"
    NODE = "node"
    """A mesh node (client) with no better class."""


GLYPH_COLORS: dict[Glyph, RGB] = {
    Glyph.VEHICLE: (90, 165, 255),
    Glyph.PERSON: (110, 210, 120),
    Glyph.HOME: (200, 200, 200),
    Glyph.RELAY: (255, 176, 0),
    Glyph.WEATHER: (0, 200, 210),
    Glyph.AIR: (225, 225, 120),
    Glyph.BOAT: (120, 150, 255),
    Glyph.OBJECT: (160, 160, 160),
    Glyph.NODE: (150, 220, 190),
}

_ART: dict[Glyph, tuple[str, ...]] = {
    Glyph.VEHICLE: (".....", ".##..", "#####", "#####", ".#.#."),
    Glyph.PERSON: ("..#..", ".###.", "..#..", ".#.#.", ".#.#."),
    Glyph.HOME: ("..#..", ".###.", "#####", ".#.#.", ".###."),
    Glyph.RELAY: ("#.#.#", ".###.", "..#..", "..#..", ".###."),
    Glyph.WEATHER: (".##..", "#..#.", "####.", "..#..", ".#.#."),
    Glyph.AIR: ("..#..", "..#..", "#####", "..#..", ".###."),
    Glyph.BOAT: ("..#..", "..##.", "..#..", "#####", ".###."),
    Glyph.OBJECT: (".....", ".###.", ".#.#.", ".###.", "....."),
    Glyph.NODE: (".###.", "#...#", "#.#.#", "#...#", ".###."),
}
GLYPH_SIZE = 5

_PRIMARY: dict[str, Glyph] = {
    **dict.fromkeys(">kuvjRUfaep<!=", Glyph.VEHICLE),
    **dict.fromkeys("[b", Glyph.PERSON),
    **dict.fromkeys("-yH", Glyph.HOME),
    **dict.fromkeys("#&r", Glyph.RELAY),
    "_": Glyph.WEATHER,
    "W": Glyph.WEATHER,
    **dict.fromkeys("'^XgO", Glyph.AIR),
    **dict.fromkeys("sYC", Glyph.BOAT),
}
_ALTERNATE: dict[str, Glyph] = {
    **dict.fromkeys("#&r", Glyph.RELAY),
    **dict.fromkeys("_W", Glyph.WEATHER),
    **dict.fromkeys(">kuvj", Glyph.VEHICLE),
    **dict.fromkeys("-", Glyph.HOME),
    **dict.fromkeys("^'", Glyph.AIR),
    **dict.fromkeys("sC", Glyph.BOAT),
}


def aprs_glyph(table: str, symbol: str) -> Glyph:
    """The glyph class of an APRS symbol (table ``/``, or ``\\``/an overlay for alternate)."""
    mapping = _PRIMARY if table == "/" else _ALTERNATE
    return mapping.get(symbol, Glyph.OBJECT)


def draw_glyph(canvas: Canvas, glyph: Glyph, x: int, y: int, color: RGB | None = None) -> None:
    PixelArt.mono(_ART[glyph], color or GLYPH_COLORS[glyph]).draw(canvas, x, y)


# -- formatting ----------------------------------------------------------------------------


def age_text(at: datetime | None, now: datetime) -> str:
    return MISSING if at is None else format_age(max(timedelta(0), now - at))


def distance_text(km: float | None, units: Units, *, unit: bool = False) -> str:
    if km is None:
        return MISSING
    value = km if units == "metric" else km / KM_PER_MI
    text = f"{value:.1f}" if value < 10 else f"{value:.0f}"  # noqa: PLR2004
    if unit:
        text += "KM" if units == "metric" else "MI"
    return text


def unit_label(units: Units) -> str:
    return "KM" if units == "metric" else "MI"


@dataclass(frozen=True, slots=True)
class Fix:
    """Where something is relative to home."""

    km: float
    bearing: float

    @property
    def compass(self) -> str:
        return compass_point(self.bearing)


def fix_from(home: Location | None, latitude: float | None, longitude: float | None) -> Fix | None:
    if home is None or latitude is None or longitude is None:
        return None
    return Fix(
        distance_km(home.latitude, home.longitude, latitude, longitude),
        bearing_deg(home.latitude, home.longitude, latitude, longitude),
    )


def base_call(callsign: str) -> str:
    return callsign.split("-", maxsplit=1)[0].upper()


def watch_matches(pattern: str, callsign: str) -> bool:
    """``M0ABC*`` matches every SSID of M0ABC; otherwise an exact, case-blind match."""
    pattern, callsign = pattern.upper(), callsign.upper()
    if pattern.endswith("*"):
        return callsign.startswith(pattern[:-1])
    return callsign == pattern


# -- matrix radar plot ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Blip:
    fix: Fix
    color: RGB
    bright: bool = False


def draw_radar(
    canvas: Canvas, rect: Rect, blips: list[Blip], range_km: float, *, rings: int = 2
) -> None:
    """Home at the centre, dotted range rings, north tick, one pixel (or a 2x2 for
    ``bright``) per blip; blips beyond the range sit on the outer ring."""
    radius = (min(rect.width, rect.height) - 1) // 2
    cx, cy = rect.x + rect.width // 2, rect.y + rect.height // 2
    for ring in range(1, rings + 1):
        r = radius * ring / rings
        steps = max(12, int(2 * math.pi * r / 3))
        for i in range(steps):
            a = 2 * math.pi * i / steps
            canvas.pixel(round(cx + r * math.sin(a)), round(cy - r * math.cos(a)), FAINT)
    canvas.pixel(cx, cy - radius - 1, LABEL)
    canvas.pixel(cx, cy, TEXT)
    for blip in sorted(blips, key=lambda b: b.bright):
        f = min(1.0, blip.fix.km / range_km) if range_km > 0 else 1.0
        a = math.radians(blip.fix.bearing)
        x = round(cx + radius * f * math.sin(a))
        y = round(cy - radius * f * math.cos(a))
        if blip.bright:
            canvas.rect(x, y, 2, 2, blip.color, filled=True)
        else:
            canvas.pixel(x, y, blip.color)


# -- message card --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CardMessage:
    sender: str
    target: str
    """Where it was sent: a callsign, a channel name, ``DM``."""
    text: str | None
    """None: hidden for privacy."""
    at: datetime
    highlight: bool = False


def draw_message(
    canvas: Canvas,
    rect: Rect,
    message: CardMessage,
    now: datetime,
    *,
    accent: RGB,
    lines: int,
) -> None:
    """``SENDER > TARGET    4M`` then up to ``lines`` wrapped lines of text."""
    tiny = load_font("4x6")
    age = age_text(message.at, now)
    age_w = tiny.text_width(age) + 3
    canvas.text(rect.right, rect.y, age, tiny, LABEL, align=Align.RIGHT)
    head = fit_text(message.sender, tiny, rect.width - age_w)
    x = rect.x + canvas.text(rect.x, rect.y, head, tiny, accent if message.highlight else TEXT)
    room = rect.right - age_w - (x + 7)
    if message.target and room >= tiny.text_width("XX"):
        canvas.text(x + 2, rect.y, ">", tiny, FAINT)
        canvas.text(x + 7, rect.y, fit_text(message.target.upper(), tiny, room), tiny, LABEL)
    body = message.text
    y = rect.y + tiny.line_height + 1
    if body is None:
        canvas.text(rect.x, y, "TEXT HIDDEN", tiny, FAINT)
        return
    for line in wrap(body.upper(), tiny, rect.width, lines):
        canvas.text(rect.x, y, line, tiny, TEXT)
        y += tiny.line_height
