"""Forecast and bulletin semantics. All intervals are half-open and in UTC."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.providers.mountains import HOUR, Bulletins, Hourly, Weather, Zone

if TYPE_CHECKING:
    from typing import Self

DANGER = {"low": 1, "moderate": 2, "considerable": 3, "high": 4, "very_high": 5}
KM_PER_MILE = 1.609344
MAX_CHILL_F = 50
MIN_CHILL_MPH = 3


class MountainsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    name: str = Field(default="Summit", min_length=1, max_length=30, title="Summit name")
    latitude: float | None = Field(
        default=None, ge=-90, le=90, description="Enter summit coordinates and elevation together."
    )
    longitude: float | None = Field(default=None, ge=-180, le=180)
    elevation_m: int | None = Field(
        default=None, ge=0, le=9000, title="Elevation above sea level (m)"
    )
    max_gust_kmh: int = Field(default=35, ge=0, le=300, title="Maximum gust (km/h)")
    max_precip_percent: int = Field(
        default=30, ge=0, le=100, title="Maximum precipitation probability (%)"
    )
    min_hours: int = Field(
        default=3,
        ge=1,
        le=24,
        title="Consecutive hours",
        description="Forecast match only. Never use this as a safety assessment.",
    )
    avalanche_zone: Zone = Field(
        default="off",
        title="AINEVA zone in Veneto, Italy",
        description="Choose the exact regional code from the official AINEVA map. "
        "Independent of summit coordinates. Check the full bulletin before travelling.",
    )
    simulate: bool = Field(default=False, description="Use offline examples labelled SIM.")

    @model_validator(mode="after")
    def _site(self) -> Self:
        site = self.latitude, self.longitude, self.elevation_m
        if None in site and any(value is not None for value in site):
            raise ValueError("Enter latitude, longitude and summit elevation together.")
        return self


def wind_chill(temp_c: float | None, speed_kmh: float | None) -> float | None:
    """NWS estimate at or below 50 °F and above 3 mph."""
    if temp_c is None or speed_kmh is None:
        return None
    temp_f = temp_c * 1.8 + 32
    mph = speed_kmh / KM_PER_MILE
    if temp_f > MAX_CHILL_F or mph <= MIN_CHILL_MPH:
        return None
    v: float = mph**0.16
    return round((35.74 + 0.6215 * temp_f - 35.75 * v + 0.4275 * temp_f * v - 32) / 1.8, 1)


@dataclass(frozen=True, slots=True)
class Window:
    start: datetime
    end: datetime


def _window(h: Hourly, now: datetime, config: MountainsConfig) -> Window | None:
    """Gust and precipitation are for the preceding hour. Skip partial hours."""
    start = end = None
    for i, timestamp in enumerate(h.time):
        until = datetime.fromtimestamp(timestamp, UTC)
        at = until - HOUR
        gust = h.wind_gusts_10m[i]
        probability = h.precipitation_probability[i]
        matches = (
            at >= now
            and gust is not None
            and gust <= config.max_gust_kmh
            and probability is not None
            and probability <= config.max_precip_percent
        )
        if not matches or at != end:
            if start and end and end - start >= config.min_hours * HOUR:
                return Window(start, end)
            start = None
        if matches:
            start = start or at
            end = until
    return Window(start, end) if start and end and end - start >= config.min_hours * HOUR else None


@dataclass(frozen=True, slots=True)
class Conditions:
    temperature_c: float | None = None
    chill_c: float | None = None
    wind_kmh: float | None = None
    gust_kmh: float | None = None
    freezing_level_m: float | None = None
    precipitation_percent: float | None = None
    window: Window | None = None


def conditions(weather: Weather | None, now: datetime, config: MountainsConfig) -> Conditions:
    if not weather:
        return Conditions()
    h = weather.hourly
    time = int(now.astimezone(UTC).replace(minute=0, second=0, microsecond=0).timestamp())
    indices = {t: i for i, t in enumerate(h.time)}
    i = indices.get(time)
    j = indices.get(time + 3600)
    temp = h.temperature_2m[i] if i is not None else None
    wind = h.wind_speed_10m[i] if i is not None else None
    return Conditions(
        temp,
        wind_chill(temp, wind),
        wind,
        h.wind_gusts_10m[j] if j is not None else None,
        h.freezing_level_height[i] if i is not None else None,
        h.precipitation_probability[j] if j is not None else None,
        _window(h, now, config),
    )


@dataclass(frozen=True, slots=True)
class Advisory:
    level: int
    start: datetime
    end: datetime
    published: datetime
    region: str


def advisory(reports: Bulletins | None, now: datetime, zone: str) -> Advisory | None:
    if not reports:
        return None
    active = [
        (b, r.name)
        for b in reports.bulletins
        for r in b.regions
        if r.region_id == zone
        and b.lang == "en"
        and b.publication_time <= now
        and b.valid_time.start_time <= now < b.valid_time.end_time
    ]
    if not active:
        return None
    bulletin, region = max(active, key=lambda item: item[0].publication_time)
    levels = [DANGER.get(x.main_value) for x in bulletin.danger_ratings]
    if not levels or None in levels:
        return None
    return Advisory(
        max(level for level in levels if level is not None),
        bulletin.valid_time.start_time.astimezone(UTC),
        bulletin.valid_time.end_time.astimezone(UTC),
        bulletin.publication_time.astimezone(UTC),
        region,
    )


@dataclass(frozen=True, slots=True)
class View:
    weather: Conditions = Conditions()
    bulletin: Advisory | None = None
    updated: datetime | None = None
    simulated: bool = False
