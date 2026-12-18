"""Hourly summit estimates from Open-Meteo and English AINEVA Veneto bulletins."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, model_validator

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    from typing import Self

    import httpx

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
BULLETIN_URL = "https://bollettini.aineva.it/albina_files/latest/IT-34_en_CAAMLv6.json"
AINEVA_SITE = "https://bollettini-en.aineva.it/"
HOUR = timedelta(hours=1)
UNITS = {
    "time": "unixtime",
    "temperature_2m": "°C",
    "freezing_level_height": "m",
    "wind_speed_10m": "km/h",
    "wind_gusts_10m": "km/h",
    "precipitation_probability": "%",
}
Zone = Literal[
    "off",
    "IT-34-BL-01",
    "IT-34-BL-02",
    "IT-34-BL-03",
    "IT-34-BL-04",
    "IT-34-BL-05",
    "IT-34-BL-06",
    "IT-34-VR-01",
    "IT-34-VI-01",
]
Wind = Annotated[float, Field(ge=0)]
Chance = Annotated[float, Field(ge=0, le=100)]


class Hourly(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    time: list[Annotated[StrictInt, Field(ge=0, le=253402300799)]]
    temperature_2m: list[float | None]
    freezing_level_height: list[float | None]
    wind_speed_10m: list[Wind | None]
    wind_gusts_10m: list[Wind | None]
    precipitation_probability: list[Chance | None]


class Weather(BaseModel):
    hourly_units: dict[str, str]
    hourly: Hourly

    @model_validator(mode="after")
    def _check(self) -> Self:
        times = self.hourly.time
        if any(self.hourly_units.get(field) != unit for field, unit in UNITS.items()):
            raise ValueError("Unexpected summit weather units")
        if not times or any(len(getattr(self.hourly, k)) != len(times) for k in UNITS):
            raise ValueError("Mismatched hourly weather series")
        if any(t % 3600 for t in times) or times != sorted(set(times)):
            raise ValueError("Expected distinct UTC hours in order")
        return self


class SimulatedSummit:
    def sample(self, now: datetime) -> Weather:
        start = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        return Weather(
            hourly_units=UNITS,
            hourly=Hourly(
                time=[int((start + i * HOUR).timestamp()) for i in range(12)],
                temperature_2m=[-8, -7, -6, -5, -5, -4, -3, -5, -6, -7, -7, -8],
                freezing_level_height=[1840 + i * 10 for i in range(12)],
                wind_speed_10m=[22, 24, 20, 18, 16, 12, 11, 12, 24, 25, 27, 30],
                wind_gusts_10m=[39, 48, 43, 29, 27, 23, 22, 25, 45, 48, 51, 53],
                precipitation_probability=[30, 35, 40, 25, 15, 10, 10, 15, 35, 40, 50, 55],
            ),
        )


class SummitForecast(Provider[Weather]):
    id = "open-meteo-summit"
    source = "Open-Meteo"
    refresh_interval = timedelta(minutes=30)
    stale_after = HOUR
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(minutes=1)

    def __init__(self, latitude: float, longitude: float, elevation_m: int) -> None:
        self.latitude = round(latitude, 5)
        self.longitude = round(longitude, 5)
        self.elevation_m = elevation_m

    @property
    def params(self) -> tuple[float, float, int]:
        return self.latitude, self.longitude, self.elevation_m

    async def fetch(self, client: httpx.AsyncClient) -> Weather:
        return await get_json(
            client,
            WEATHER_URL,
            Weather,
            params={
                "latitude": self.latitude,
                "longitude": self.longitude,
                "elevation": self.elevation_m,
                "hourly": ",".join(k for k in UNITS if k != "time"),
                "forecast_days": 3,
                "timeformat": "unixtime",
                "timezone": "GMT",
            },
        )

    def simulated(self) -> SimulatedSummit:
        return SimulatedSummit()


class Region(BaseModel):
    region_id: str = Field(alias="regionID")
    name: str


class Validity(BaseModel):
    start_time: AwareDatetime = Field(alias="startTime")
    end_time: AwareDatetime = Field(alias="endTime")


class Rating(BaseModel):
    main_value: str = Field(alias="mainValue")


class Bulletin(BaseModel):
    lang: str
    publication_time: AwareDatetime = Field(alias="publicationTime")
    valid_time: Validity = Field(alias="validTime")
    regions: list[Region]
    danger_ratings: list[Rating] = Field(alias="dangerRatings")


class Bulletins(BaseModel):
    bulletins: list[Bulletin]


class SimulatedBulletins:
    def sample(self, now: datetime) -> Bulletins:
        start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        zones = [f"IT-34-BL-{i:02d}" for i in range(1, 7)] + ["IT-34-VR-01", "IT-34-VI-01"]
        return Bulletins(
            bulletins=[
                Bulletin(
                    lang="en",
                    publicationTime=start,
                    validTime=Validity(startTime=start, endTime=start + 24 * HOUR),
                    regions=[Region(regionID=z, name="Demo zone") for z in zones],
                    dangerRatings=[Rating(mainValue="low"), Rating(mainValue="considerable")],
                )
            ]
        )


class Aineva(Provider[Bulletins]):
    """One regional document shared across all selected Veneto zones."""

    id = "aineva-veneto"
    source = "AINEVA"
    refresh_interval = timedelta(minutes=30)
    stale_after = HOUR
    min_request_interval = timedelta(minutes=1)
    backoff_base = timedelta(minutes=5)

    async def fetch(self, client: httpx.AsyncClient) -> Bulletins:
        return await get_json(client, BULLETIN_URL, Bulletins)

    def simulated(self) -> SimulatedBulletins:
        return SimulatedBulletins()
