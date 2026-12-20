"""A river at the local hour. The scenery is invented, its inputs are not."""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from typing import Any, Literal, Self

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.apps.astronomy import elongation, solar_elevation
from pixelhub.apps.living_city.art import Scene
from pixelhub.apps.living_city.render import animate
from pixelhub.apps.native import PROFILES, MinutePage, paper_time
from pixelhub.apps.weather_icons import Icon, icon_for
from pixelhub.providers.adsb import ADSB_LOL_ATTRIBUTION, AdsbLolTraffic, Traffic
from pixelhub.providers.geo import KM_PER_NM, distance_km
from pixelhub.providers.openmeteo import ATTRIBUTION, ATTRIBUTION_URL, Forecast, OpenMeteoForecast
from pixelhub.sdk import (
    Align,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    Preferences,
    RenderContext,
    RenderProfile,
    UpdateContext,
    load_font,
)
from pixelhub.sdk.page import clock_text

CLOCK_DAY_START, CLOCK_DAY_END = 7, 18
DAY_ANGLE, NIGHT_ANGLE = 4, -7
TRAFFIC_WINDOW_S, MAX_SEEN_S, PASSING_KM = 240, 60, 10
COMPACT_HEIGHT = 32
CityScene = Literal[
    "skyline",
    "harbour",
    "summit",
    "london",
    "tokyo",
    "alley",
    "skyport",
    "highway",
    "alpenglow",
    "aurora",
    "falls",
    "canyon",
    "dunes",
    "lighthouse",
    "observatory",
    "ocean",
    "orbital",
    "market",
    "railway",
    "island",
    "kingdom",
    "forest",
    "alien",
    "volcano",
    "arctic",
    "circuit",
    "countryside",
]
SEASONS = ("winter", "spring", "summer", "autumn")


@lru_cache(maxsize=16)
def _sky(minute: datetime, latitude: float, longitude: float) -> tuple[float, int]:
    return solar_elevation(minute, latitude, longitude), round(elongation(minute))


class CityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: CityScene = Field(
        default="skyline",
        description="Light follows local time. Illustrations use sample lighting.",
    )
    lighting: Literal["local", "day", "twilight", "night"] = "local"
    layer: Literal["none", "skyline", "fireflies", "airship"] = "none"
    atmosphere: Literal["automatic", "clear", "snow", "rain", "thunderstorm"] = Field(
        default="automatic",
        description="Decorative weather overrides display SIM. Automatic follows Weather below.",
    )
    clock: bool = Field(default=True, description="Local time on the leftmost panel.")
    weather: bool = Field(
        default=True, description="Follow Open-Meteo at the location in Settings."
    )
    aircraft: bool = Field(
        default=False,
        description="Show recent flights within 10 km. Sends your location to adsb.lol.",
    )
    panels: int = Field(
        default=1,
        ge=1,
        le=4,
        description="For a panorama, match panel count and screen size across displays.",
    )
    panel: int = Field(default=1, ge=1, le=4, description="Position from the left, starting at 1.")

    @model_validator(mode="after")
    def check_panel(self) -> Self:
        if self.panel > self.panels:
            raise ValueError("Panel position cannot exceed the number of panels")
        return self


class LivingCityApp(MinutePage[CityConfig]):
    manifest = AppManifest(
        id="living_city",
        name="Living city",
        version="1.2.0",
        author="PixelHub",
        description="27 living worlds, from orbital stations to forest hideaways and neon alleys. "
        "Local sunlight, moon phases, weather and optional overflights. Span up to four displays.",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        frame_interval=0.125,
        refresh_interval=15,
        icon_art=("..#....", "..#..#.", ".###.#.", ".#.#.##", "##.###.", "#######", "..##..#"),
        required_providers=(OpenMeteoForecast.id, AdsbLolTraffic.id),
        attribution=f"{ATTRIBUTION} · {ADSB_LOL_ATTRIBUTION}",
        attribution_url=ATTRIBUTION_URL,
    )
    Config = CityConfig

    def __init__(self, config: CityConfig) -> None:
        super().__init__(config)
        self.weather: DataSubscription[Forecast] | None = None
        self.traffic: DataSubscription[Traffic] | None = None
        self._state: dict[str, Any] = {}
        self._traffic_input: Traffic | None = None
        self._passing = False

    async def start(self, ctx: AppContext) -> None:
        loc = ctx.preferences.location
        if loc:
            if self.config.weather and self.config.atmosphere == "automatic":
                self.weather = ctx.subscribe(OpenMeteoForecast(loc.latitude, loc.longitude))
            if self.config.aircraft:
                self.traffic = ctx.subscribe(
                    AdsbLolTraffic(
                        loc.latitude,
                        loc.longitude,
                        25 / KM_PER_NM,
                        api_key=ctx.secret("adsb_lol_api_key"),
                    )
                )

    async def stop(self) -> None:
        if self.weather:
            self.weather.close()
        if self.traffic:
            self.traffic.close()
        self.weather = None
        self.traffic = None
        self._traffic_input = None

        self._state = {}

    def _read(self, now: datetime, prefs: Preferences) -> dict[str, Any]:
        loc = prefs.location
        local = prefs.localize(now)
        minute = now.replace(second=0, microsecond=0)
        sun, moon = (
            _sky(minute, loc.latitude, loc.longitude) if loc else (None, round(elongation(minute)))
        )
        phase = (
            ("day" if CLOCK_DAY_START <= local.hour < CLOCK_DAY_END else "night")
            if sun is None
            else "day"
            if sun > DAY_ANGLE
            else "night"
            if sun < NIGHT_ANGLE
            else "twilight"
        )
        weather = self.weather.snapshot if self.weather else None
        traffic = self.traffic.snapshot if self.traffic else None
        current = weather.value.current if weather and not weather.is_stale(now) else None
        passing = None
        if (
            loc
            and traffic
            and not traffic.is_stale(now)
            and traffic.age(now).total_seconds() <= TRAFFIC_WINDOW_S
        ):
            if self._traffic_input is not traffic.value:
                self._traffic_input = traffic.value
                self._passing = any(
                    not a.on_ground
                    and (a.seen_s is None or a.seen_s <= MAX_SEEN_S)
                    and distance_km(loc.latitude, loc.longitude, a.latitude, a.longitude)
                    <= PASSING_KM
                    for a in traffic.value.aircraft
                )
            passing = self._passing
        samples = [s for s in (weather, traffic) if s]
        quarter = local.month // 3 + (2 if loc and loc.latitude < 0 else 0)
        return {
            "scene": self.config.scene,
            "season": SEASONS[quarter % 4],
            "phase": phase if self.config.lighting == "local" else self.config.lighting,
            "layer": self.config.layer,
            "atmosphere": self.config.atmosphere,
            "location": loc.name if loc else None,
            "solar_elevation": sun,
            "moon_angle": moon,
            "temperature_c": current.temperature_c if current else None,
            "weather_code": current.code if current else None,
            "passing": passing,
            "simulated": self.config.atmosphere not in ("clear", "automatic")
            or any(s.simulated for s in samples),
            "stale": any(s.is_stale(now) for s in samples),
            "attribution": self.manifest.attribution,
        }

    async def update(self, ctx: UpdateContext) -> None:
        self._state = self._read(ctx.now, ctx.preferences)

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        now = paper_time(ctx).now
        paper = ctx.profile == RenderProfile.EINK
        state = self._read(now, ctx.preferences)
        c = self.config
        w, h = canvas.width, canvas.height
        ratio = max(1, round(max(w, h) / 350)) if ctx.profile != RenderProfile.MATRIX else 1
        icon = icon_for(state["weather_code"])
        precip = (
            "snow"
            if icon == Icon.SNOW
            else "rain"
            if icon in (Icon.RAIN, Icon.DRIZZLE, Icon.THUNDER)
            else ""
        )
        loc = ctx.preferences.location
        seed = round(loc.latitude * 100) * 36000 + round(loc.longitude * 100) if loc else 100
        now_local = ctx.preferences.localize(now)
        if c.atmosphere != "automatic":
            precip = {"clear": "", "snow": "snow", "rain": "rain", "thunderstorm": "rain"}[
                c.atmosphere
            ]
        scene = Scene(
            max(16, min(1600, w * c.panels // ratio)),
            max(16, min(480, h // ratio)),
            state["phase"],
            state["moon_angle"],
            c.scene,
            paper,
            icon in (Icon.CLOUD, Icon.FOG) or bool(precip),
            seed,
            season=state["season"],
            layer=c.layer,
            storm=icon == Icon.THUNDER or c.atmosphere == "thunderstorm",
            clock_minutes=now_local.hour * 60 + now_local.minute if c.scene == "london" else 0,
        )
        tick = 0 if paper else int(now.timestamp() * 8)
        flight = bool(state["passing"])
        img = animate(scene, tick, precip, flight=flight)
        x = c.panel - 1
        # Resize the segment only. Adjacent panels share one deterministic world.
        region = (img.width * x / c.panels, 0.0, img.width * (x + 1) / c.panels, float(img.height))
        canvas.image.paste(img.resize((w, h), Image.Resampling.NEAREST, box=region))
        font = load_font("4x6" if h <= COMPACT_HEIGHT else "6x10")
        scale = max(1, min(w // 112, h // 58))
        time = clock_text(now, ctx).upper() if c.clock and c.panel == 1 else ""
        if time:
            if c.scene not in ("skyline", "harbour", "summit", "london", "tokyo"):
                canvas.rect(
                    0,
                    0,
                    (font.text_width(time) + 4) * scale,
                    (font.line_height + 2) * scale,
                    (255, 255, 255) if paper else (8, 9, 29),
                    filled=True,
                )
            canvas.text(
                2 * scale + 1,
                scale + 1,
                time,
                font,
                (255, 255, 255) if paper else (8, 9, 29),
                scale=scale,
            )
            canvas.text(
                2 * scale, scale, time, font, (0, 0, 0) if paper else (255, 255, 255), scale=scale
            )
        label = " ".join(
            flag for flag, on in (("STALE", state["stale"]), ("SIM", state["simulated"])) if on
        )
        if label:
            a = load_font("4x6")
            width = (a.text_width(label) + 3) * scale
            clock_width = (font.text_width(time) + 4) * scale if time else 0
            top = h - 8 * scale if clock_width + width > w else 0
            canvas.rect(
                w - width,
                top,
                width,
                8 * scale,
                (0, 0, 0),
                filled=True,
            )
            canvas.text(
                w - scale, top + scale, label, a, (255, 255, 255), scale=scale, align=Align.RIGHT
            )
