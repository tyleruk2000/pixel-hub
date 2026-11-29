"""Open-Meteo forecast API: current conditions, 24 hourly and 6 daily values.

Endpoint ``https://api.open-meteo.com/v1/forecast`` (no key). The free tier is
for **non-commercial use only**, under 10 000 calls a day (5 000/hour, 600/min),
and the data is CC BY 4.0: show "Weather data by Open-Meteo.com" with a link.
See docs/data-sources.md. Values are always fetched in metric units (one cache
entry serves both unit systems); apps convert for display.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, model_validator

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

URL = "https://api.open-meteo.com/v1/forecast"
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"
ATTRIBUTION_URL = "https://open-meteo.com/"
CURRENT = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,"
    "pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m,precipitation"
)
HOURLY = "temperature_2m,weather_code,precipitation_probability,is_day"
DAILY = (
    "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,"
    "precipitation_probability_max"
)
FORECAST_DAYS = 6
FORECAST_HOURS = 24


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


# -- what apps get -------------------------------------------------------------------------


class CurrentWeather(_Frozen):
    time: datetime
    temperature_c: float | None
    apparent_c: float | None
    humidity_pct: float | None
    is_day: bool
    code: int | None
    """WMO weather interpretation code."""
    pressure_hpa: float | None
    """Mean sea level pressure."""
    wind_kmh: float | None
    wind_direction: float | None
    """Degrees true the wind blows from."""
    gust_kmh: float | None
    precipitation_mm: float | None


class HourlyPoint(_Frozen):
    time: datetime
    temperature_c: float | None
    code: int | None
    precipitation_pct: float | None
    is_day: bool


class DailyPoint(_Frozen):
    day: date
    """The local calendar day."""
    code: int | None
    max_c: float | None
    min_c: float | None
    sunrise: datetime | None
    sunset: datetime | None
    precipitation_pct: float | None


class Forecast(_Frozen):
    latitude: float
    longitude: float
    timezone: str
    utc_offset_s: int
    current: CurrentWeather
    hourly: tuple[HourlyPoint, ...]
    daily: tuple[DailyPoint, ...]


# -- the wire format (timeformat=unixtime) -------------------------------------------------


class _Current(BaseModel):
    time: int
    temperature_2m: float | None = None
    relative_humidity_2m: float | None = None
    apparent_temperature: float | None = None
    is_day: int = 1
    weather_code: int | None = None
    pressure_msl: float | None = None
    wind_speed_10m: float | None = None
    wind_direction_10m: float | None = None
    wind_gusts_10m: float | None = None
    precipitation: float | None = None


class _Series(BaseModel):
    @model_validator(mode="after")
    def _same_length(self) -> _Series:
        lengths = {len(v) for v in self.__dict__.values() if isinstance(v, list)}
        if len(lengths) > 1:
            raise ValueError("series have different lengths")
        return self


class _Hourly(_Series):
    time: list[int]
    temperature_2m: list[float | None]
    weather_code: list[int | None]
    precipitation_probability: list[float | None]
    is_day: list[int | None]


class _Daily(_Series):
    time: list[int]
    weather_code: list[int | None]
    temperature_2m_max: list[float | None]
    temperature_2m_min: list[float | None]
    sunrise: list[int | None]
    sunset: list[int | None]
    precipitation_probability_max: list[float | None]


class _Response(BaseModel):
    latitude: float
    longitude: float
    timezone: str = "GMT"
    utc_offset_seconds: int = 0
    current: _Current
    hourly: _Hourly
    daily: _Daily


def _at(ts: int | None) -> datetime | None:
    return None if ts is None else datetime.fromtimestamp(ts, tz=UTC)


def parse_forecast(raw: _Response) -> Forecast:
    c = raw.current
    offset = raw.utc_offset_seconds
    hourly = tuple(
        HourlyPoint(
            time=datetime.fromtimestamp(t, tz=UTC),
            temperature_c=temp,
            code=code,
            precipitation_pct=pop,
            is_day=bool(day if day is not None else 1),
        )
        for t, temp, code, pop, day in zip(
            raw.hourly.time,
            raw.hourly.temperature_2m,
            raw.hourly.weather_code,
            raw.hourly.precipitation_probability,
            raw.hourly.is_day,
            strict=True,
        )
    )
    d = raw.daily
    daily = tuple(
        DailyPoint(
            # Daily times are local midnights: shift by the offset to read the local date.
            day=datetime.fromtimestamp(t + offset, tz=UTC).date(),
            code=code,
            max_c=hi,
            min_c=lo,
            sunrise=_at(rise),
            sunset=_at(down),
            precipitation_pct=pop,
        )
        for t, code, hi, lo, rise, down, pop in zip(
            d.time,
            d.weather_code,
            d.temperature_2m_max,
            d.temperature_2m_min,
            d.sunrise,
            d.sunset,
            d.precipitation_probability_max,
            strict=True,
        )
    )
    return Forecast(
        latitude=raw.latitude,
        longitude=raw.longitude,
        timezone=raw.timezone,
        utc_offset_s=offset,
        current=CurrentWeather(
            time=datetime.fromtimestamp(c.time, tz=UTC),
            temperature_c=c.temperature_2m,
            apparent_c=c.apparent_temperature,
            humidity_pct=c.relative_humidity_2m,
            is_day=bool(c.is_day),
            code=c.weather_code,
            pressure_hpa=c.pressure_msl,
            wind_kmh=c.wind_speed_10m,
            wind_direction=c.wind_direction_10m,
            gust_kmh=c.wind_gusts_10m,
            precipitation_mm=c.precipitation,
        ),
        hourly=hourly,
        daily=daily,
    )


# -- simulation ----------------------------------------------------------------------------

_SIM_CODES = (0, 1, 2, 3, 45, 51, 61, 63, 71, 80, 95)
"""Every icon family appears within a simulated day and a half."""


class SimulatedForecast:
    """A plausible, repeatable forecast that depends only on ``now`` and the place."""

    def __init__(self, latitude: float, longitude: float) -> None:
        self.latitude = latitude
        self.longitude = longitude

    @staticmethod
    def _temperature(at: datetime) -> float:
        hour = at.hour + at.minute / 60
        seasonal = 4 * math.cos((at.timetuple().tm_yday - 200) / 365 * 2 * math.pi)
        return round(11 + seasonal + 5 * math.sin((hour - 9) / 24 * 2 * math.pi), 1)

    @staticmethod
    def _code(at: datetime) -> int:
        slot = (at.toordinal() * 8 + at.hour // 3) % len(_SIM_CODES)
        return _SIM_CODES[slot]

    def sample(self, now: datetime) -> Forecast:
        now = now.astimezone(UTC)
        current_time = now.replace(minute=now.minute - now.minute % 15, second=0, microsecond=0)
        hour0 = now.replace(minute=0, second=0, microsecond=0)
        hours = [hour0 + timedelta(hours=i) for i in range(FORECAST_HOURS)]
        days = [hour0.date() + timedelta(days=i) for i in range(FORECAST_DAYS)]

        def is_day(at: datetime) -> bool:
            return 7 <= at.hour < 17  # noqa: PLR2004

        def daily(day: date) -> DailyPoint:
            noon = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
            temps = [self._temperature(noon + timedelta(hours=h - 12)) for h in range(24)]
            return DailyPoint(
                day=day,
                code=self._code(noon),
                max_c=max(temps),
                min_c=min(temps),
                sunrise=noon.replace(hour=7, minute=31),
                sunset=noon.replace(hour=16, minute=4),
                precipitation_pct=float((day.toordinal() * 37) % 90),
            )

        code = self._code(current_time)
        return Forecast(
            latitude=self.latitude,
            longitude=self.longitude,
            timezone="GMT",
            utc_offset_s=0,
            current=CurrentWeather(
                time=current_time,
                temperature_c=self._temperature(current_time),
                apparent_c=round(self._temperature(current_time) - 1.5, 1),
                humidity_pct=float(60 + (current_time.hour * 7) % 35),
                is_day=is_day(current_time),
                code=code,
                pressure_hpa=round(1013 + 9 * math.sin(current_time.toordinal() / 3), 1),
                wind_kmh=float(8 + (current_time.hour * 5) % 22),
                wind_direction=float((current_time.toordinal() * 40 + current_time.hour * 8) % 360),
                gust_kmh=float(18 + (current_time.hour * 5) % 26),
                precipitation_mm=0.4 if code in (51, 61, 63, 80, 95) else 0.0,
            ),
            hourly=tuple(
                HourlyPoint(
                    time=at,
                    temperature_c=self._temperature(at),
                    code=self._code(at),
                    precipitation_pct=float((at.hour * 13 + at.toordinal()) % 80),
                    is_day=is_day(at),
                )
                for at in hours
            ),
            daily=tuple(daily(day) for day in days),
        )


# -- the provider --------------------------------------------------------------------------


class OpenMeteoForecast(Provider[Forecast]):
    id = "open-meteo"
    refresh_interval = timedelta(minutes=15)
    stale_after = timedelta(hours=1)
    timeout = timedelta(seconds=15)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(seconds=30)
    source = "open-meteo.com"

    def __init__(self, latitude: float, longitude: float) -> None:
        # ~1 km grid; nearby requests share one cache entry.
        self.latitude = round(latitude, 2)
        self.longitude = round(longitude, 2)

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.latitude, self.longitude)

    def query(self) -> dict[str, str | int | float]:
        return {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "current": CURRENT,
            "hourly": HOURLY,
            "daily": DAILY,
            "timezone": "auto",
            "forecast_days": FORECAST_DAYS,
            "forecast_hours": FORECAST_HOURS,
            "timeformat": "unixtime",
            "wind_speed_unit": "kmh",
        }

    async def fetch(self, client: httpx.AsyncClient) -> Forecast:
        raw = await get_json(client, URL, _Response, params=self.query())
        return parse_forecast(raw)

    def simulated(self) -> SimulatedForecast:
        return SimulatedForecast(self.latitude, self.longitude)


def parse_forecast_json(payload: str | bytes) -> Forecast:
    """Parse a recorded response body (tests, replays)."""
    return parse_forecast(_Response.model_validate_json(payload))


def upcoming(points: Sequence[HourlyPoint], now: datetime) -> list[HourlyPoint]:
    """Hourly points from the current hour on."""
    start = now.replace(minute=0, second=0, microsecond=0)
    return [p for p in points if p.time >= start]


__all__ = [
    "ATTRIBUTION",
    "ATTRIBUTION_URL",
    "CurrentWeather",
    "DailyPoint",
    "Forecast",
    "HourlyPoint",
    "OpenMeteoForecast",
    "SimulatedForecast",
    "parse_forecast_json",
    "upcoming",
]
