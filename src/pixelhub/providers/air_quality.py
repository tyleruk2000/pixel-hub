"""Current model estimates by Open-Meteo and CAMS ENSEMBLE."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
ATTRIBUTION = "Air quality data by Open-Meteo and CAMS ENSEMBLE (CC BY 4.0)"
ATTRIBUTION_URL = "https://open-meteo.com/en/docs/air-quality-api"
CURRENT = "european_aqi,us_aqi,pm2_5,pm10,nitrogen_dioxide,ozone"


class AirReading(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)
    time: AwareDatetime
    european_aqi: int | None = Field(default=None, ge=0)
    us_aqi: int | None = Field(default=None, ge=0)
    pm2_5: float | None = Field(default=None, ge=0)
    pm10: float | None = Field(default=None, ge=0)
    nitrogen_dioxide: float | None = Field(default=None, ge=0)
    ozone: float | None = Field(default=None, ge=0)


class _Response(BaseModel):
    current: AirReading


class SimulatedAir:
    def sample(self, now: datetime) -> AirReading:
        return AirReading(
            time=now.astimezone(UTC).replace(minute=0, second=0, microsecond=0),
            european_aqi=37,
            us_aqi=23,
            pm2_5=5.2,
            pm10=11,
            nitrogen_dioxide=22.4,
            ozone=46,
        )


class AirQuality(Provider[AirReading]):
    id = "open-meteo-air"
    source = "Open-Meteo / CAMS ENSEMBLE"
    refresh_interval = timedelta(minutes=30)
    stale_after = timedelta(hours=1)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(minutes=1)

    def __init__(self, latitude: float, longitude: float) -> None:
        self.latitude = round(latitude, 2)
        self.longitude = round(longitude, 2)

    @property
    def params(self) -> tuple[float, float]:
        return self.latitude, self.longitude

    async def fetch(self, client: httpx.AsyncClient) -> AirReading:
        response = await get_json(
            client,
            URL,
            _Response,
            params={
                "latitude": self.latitude,
                "longitude": self.longitude,
                "current": CURRENT,
                "timeformat": "unixtime",
            },
        )
        return response.current

    def simulated(self) -> SimulatedAir:
        return SimulatedAir()
