"""One chosen space instrument per display, backed by shared, location-free feeds."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps.space.render import draw_space
from pixelhub.providers.space import AuroraGrid, AuroraProvider, LaunchProvider, Schedule
from pixelhub.providers.swpc import SpaceWeather, SpaceWeatherProvider
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    Preferences,
    RenderContext,
    RenderProfile,
    UpdateContext,
)
from pixelhub.sdk.page import next_minute


class SpaceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    view: Literal["launches", "aurora", "solar"] = Field(
        default="launches",
        description="Launches, local aurora forecast at the hub, or measured solar activity.",
    )


class SpaceApp(AppPlugin[SpaceConfig]):
    manifest = AppManifest(
        id="space",
        name="Space",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.RADIO_SPACE,
        description="Rocket launch countdowns, local aurora forecasts and solar activity.",
        icon_art=("....###", "...#.##", "..##..#", ".####..", "..##...", "##..#..", "#......"),
        min_width=64,
        min_height=32,
        frame_interval=60.0,
        refresh_interval=60.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(LaunchProvider.id, AuroraProvider.id, SpaceWeatherProvider.id),
        attribution="Launch Library 2 by The Space Devs. Space weather by NOAA SWPC.",
        attribution_url="https://thespacedevs.com/llapi",
    )
    Config = SpaceConfig

    def __init__(self, config: SpaceConfig) -> None:
        super().__init__(config)
        self._sub: (
            DataSubscription[Schedule]
            | DataSubscription[AuroraGrid]
            | DataSubscription[SpaceWeather]
            | None
        ) = None
        self._now: datetime | None = None
        self._prefs = Preferences()

    async def start(self, ctx: AppContext) -> None:
        self._now, self._prefs = ctx.now, ctx.preferences
        if self.config.view == "launches":
            self._sub = ctx.subscribe(LaunchProvider())
        elif self.config.view == "aurora":
            self._sub = ctx.subscribe(AuroraProvider())
        else:
            self._sub = ctx.subscribe(SpaceWeatherProvider())

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None

    async def update(self, ctx: UpdateContext) -> None:
        self._now, self._prefs = ctx.now, ctx.preferences

    def _data(self, now: datetime) -> Freshness:
        data = Freshness.of(self._sub, now)
        snap = self._sub.snapshot if self._sub else None
        if snap and isinstance(snap.value, AuroraGrid):
            grid = snap.value
            if now > grid.forecast + timedelta(minutes=15) or now - grid.observation > timedelta(
                hours=2
            ):
                return replace(data, state=DataState.STALE, age=now - grid.observation)
        return data

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        view = self.config.view
        now = self._now
        stale = bool(now and self._data(now).state == DataState.STALE)
        state: dict[str, Any] = {
            "view": view,
            "source": LaunchProvider.source if view == "launches" else AuroraProvider.source,
            "simulated": bool(snap and snap.simulated),
            "stale": stale,
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
        }
        if not snap or not now:
            return state
        data = snap.value
        if isinstance(data, AuroraGrid):
            home = self._prefs.location
            state.update(
                estimated=True,
                forecast_at=data.forecast.isoformat(),
                observed_at=data.observation.isoformat(),
                intensity=data.at(home.latitude, home.longitude) if home and not stale else None,
            )
        elif isinstance(data, SpaceWeather):
            state.update(data.model_dump(mode="json"))
        else:
            events = [launch for launch in data if launch.net is None or launch.net > now]
            state.update(
                estimated=True,
                remaining_minutes=events[0].remaining(now) if events and not stale else None,
                launches=[
                    {
                        "name": r.name,
                        "status": r.status,
                        "precision": r.precision,
                        "time": r.net.isoformat() if r.timed and r.net else None,
                    }
                    for r in events
                ],
            )
        return state

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        draw_space(
            canvas,
            ctx,
            self.config.view,
            snap.value if snap else None,
            self._data(ctx.now),
            fetched=snap.fetched_at if snap else None,
        )

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now)
