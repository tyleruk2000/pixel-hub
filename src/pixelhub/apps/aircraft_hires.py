"""What every high-resolution aircraft view shares: the ``Scene`` and number formats.

Paper shows the nearest aircraft only and rounds its numbers (``coarse``), so a
page changes when something visible changes, not on every position report.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pixelhub.apps.aircraft_art import Silhouette, outline
from pixelhub.apps.aircraft_sky import FEET_PER_M, Sighting, Sky, Units
from pixelhub.apps.aircraft_status import SEPARATOR, accent, status
from pixelhub.providers.geo import KM_PER_NM
from pixelhub.sdk.hires import width_of
from pixelhub.sdk.vector import polar

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.providers.aviationweather import Metar
    from pixelhub.render import RGB, Canvas
    from pixelhub.sdk.context import RenderContext
    from pixelhub.sdk.data import Freshness
    from pixelhub.sdk.hires import Style
    from pixelhub.sdk.vector import Pen

View = Literal["card", "radar", "route", "split_flap", "sky"]


@dataclass(frozen=True, slots=True)
class Scene:
    """Everything a view may show, prepared once per frame by the app."""

    ctx: RenderContext
    style: Style
    sky: Sky
    shown: tuple[Sighting, ...]
    index: int
    """Which of ``shown`` is the subject (always 0 on paper)."""
    units: Units
    radius_km: float
    radius: str
    """The watched radius as text (``25KM``)."""
    data: Freshness
    fetched_at: datetime | None
    source: str
    home: tuple[float, float]
    last_seen: str
    metar: Metar | None = None

    @property
    def coarse(self) -> bool:
        return self.style.eink

    @property
    def subject(self) -> Sighting | None:
        return self.shown[self.index] if self.shown else None


# -- numbers ---------------------------------------------------------------------------------


def altitude(s: Sighting, units: Units) -> str | None:
    a = s.aircraft
    if a.on_ground:
        return "Ground"
    if a.altitude_ft is None:
        return None
    if units == "imperial":
        return f"{round(a.altitude_ft, -2):,}"
    return f"{round(a.altitude_ft / FEET_PER_M, -1):,.0f}"


def altitude_unit(units: Units) -> str:
    return "ft" if units == "imperial" else "m"


def speed(s: Sighting, *, coarse: bool) -> str | None:
    kt = s.aircraft.ground_speed_kt
    if kt is None:
        return None
    return str(round(kt, -1) if coarse else round(kt))


def distance(km: float, units: Units, *, coarse: bool) -> str:
    value = km / KM_PER_NM if units == "imperial" else km
    step = 0.5 if coarse else 0.1
    value = round(value / step) * step
    unit = "nm" if units == "imperial" else "km"
    return f"{value:.1f} {unit}" if value < 10 else f"{value:.0f} {unit}"  # noqa: PLR2004


def climb(s: Sighting, units: Units) -> str | None:
    fpm = s.aircraft.vertical_rate_fpm
    if fpm is None:
        return None
    if abs(fpm) < 100:  # noqa: PLR2004
        return "Level"
    sign = "+" if fpm > 0 else "−"
    if units == "metric":
        return f"{sign}{abs(fpm) / FEET_PER_M / 60:.1f}"
    return f"{sign}{round(abs(fpm), -2):,}"


def climb_unit(units: Units) -> str:
    return "m/s" if units == "metric" else "ft/min"


def sentence(text: str) -> str:
    return text[:1].upper() + text[1:].lower() if text else text


def status_text(s: Sighting, units: Units, size: int, width: int, *, route_shown: bool) -> str:
    """The most informative plain-language status that fits ``width`` at ``size``."""
    words = status(s, units)
    for option in words.candidates(route_shown=route_shown):
        text = SEPARATOR.join(sentence(part) for part in option.split(SEPARATOR))
        if width_of(text, size) <= width:
            return text
    return ""


def tint(scene: Scene, s: Sighting) -> RGB:
    return scene.style.signal(accent(s))


def plane_glyph(pen: Pen, x: float, y: float, size: float, heading: float, color: RGB) -> None:
    """A small top-view airliner (PixelHub's own outline) centred on (x, y)."""
    k = size / 7.5
    for poly in outline(Silhouette.AIRLINER):
        pts = [polar(x, y, k * (px * px + py * py) ** 0.5, heading + _angle(px, py)) for px, py in poly]
        pen.polygon(pts, fill=color)


def _angle(px: float, py: float) -> float:
    return math.degrees(math.atan2(px, -py))


