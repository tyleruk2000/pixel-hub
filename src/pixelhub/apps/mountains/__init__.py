"""Independent summit weather and optional regional avalanche forecasts."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from pixelhub.apps.mountains.model import MountainsConfig, View, advisory, conditions
from pixelhub.apps.mountains.screens import draw
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.providers.mountains import (
    AINEVA_SITE,
    Aineva,
    Bulletins,
    SimulatedSummit,
    SummitForecast,
    Weather,
)
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    RenderContext,
    UpdateContext,
)

if TYPE_CHECKING:
    from datetime import datetime


__all__ = ["MountainsApp", "MountainsConfig"]


class MountainsApp(MinutePage[MountainsConfig]):
    manifest = AppManifest(
        id="mountains",
        name="Mountain conditions",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.WEATHER,
        profiles=PROFILES,
        description="Summit estimates, freezing level, wind chill and forecast windows. "
        "Optional AINEVA regional avalanche maximum in Veneto. Always check the full bulletin.",
        icon_art=("...#...", "..#.#..", "..#.#..", ".#.#.#.", ".#...#.", "#.....#", "#######"),
        min_width=64,
        min_height=32,
        refresh_interval=10,
        frame_interval=5,
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(SummitForecast.id, Aineva.id),
        attribution="Weather data by Open-Meteo.com · Veneto bulletins by AINEVA (CC BY 4.0)",
        attribution_url="https://open-meteo.com/",
    )
    Config = MountainsConfig

    def __init__(self, config: MountainsConfig) -> None:
        super().__init__(config)
        self._simulate = config.simulate
        self._weather: DataSubscription[Weather] | None = None
        self._bulletins: DataSubscription[Bulletins] | None = None
        self._view = View()

    async def start(self, ctx: AppContext) -> None:
        self._simulate = self.config.simulate or ctx.all_simulated
        c = self.config
        if self._simulate:
            return
        if c.latitude is not None and c.longitude is not None and c.elevation_m is not None:
            self._weather = ctx.subscribe(SummitForecast(c.latitude, c.longitude, c.elevation_m))
        if c.avalanche_zone != "off":
            self._bulletins = ctx.subscribe(Aineva())

    async def stop(self) -> None:
        if self._weather:
            self._weather.close()
        if self._bulletins:
            self._bulletins.close()
        self._weather = None
        self._bulletins = None
        self._view = View()

    def _sample(self, now: datetime) -> View:
        c = self.config
        weather: Weather | None
        updated: datetime | None
        if self._simulate:
            weather = SimulatedSummit().sample(now)
            reports = Aineva().simulated().sample(now) if c.avalanche_zone != "off" else None
            updated = now
            simulated = True
        else:
            forecast = self._weather.snapshot if self._weather else None
            bulletins = self._bulletins.snapshot if self._bulletins else None
            weather = forecast.value if forecast and not forecast.is_stale(now) else None
            reports = bulletins.value if bulletins and not bulletins.is_stale(now) else None
            updated = min(
                (s.fetched_at for s in (forecast, bulletins) if s and not s.is_stale(now)),
                default=None,
            )
            simulated = bool(
                (forecast and forecast.simulated) or (bulletins and bulletins.simulated)
            )
        return View(
            conditions(weather, now, c),
            advisory(reports, now, c.avalanche_zone),
            updated,
            simulated,
        )

    async def update(self, ctx: UpdateContext) -> None:
        self._view = self._sample(ctx.now)

    def state(self) -> dict[str, Any]:
        view = self._view
        b = view.bulletin
        w = view.weather.window
        zone = self.config.avalanche_zone
        return {
            "name": self.config.name,
            "elevation_m": self.config.elevation_m,
            **asdict(view.weather),
            "window": {"start": w.start.isoformat(), "end": w.end.isoformat()} if w else None,
            "estimated": True,
            "simulated": view.simulated,
            "avalanche_zone": zone if zone != "off" else None,
            "avalanche_max": b.level if b else None,
            "region": b.region if b else None,
            "valid_from": b.start.isoformat() if b else None,
            "valid_until": b.end.isoformat() if b else None,
            "published": b.published.isoformat() if b else None,
            "bulletin_url": AINEVA_SITE if zone != "off" else None,
            "attribution": self.manifest.attribution,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        draw(canvas, ctx, self.config, self._sample(ctx.now))
