"""A weekly training board from private, owner-imported activity summaries."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from pixelhub.apps.fitness.model import FitnessConfig, Import, Week, summarise
from pixelhub.apps.fitness.screens import draw
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    Preferences,
    RenderContext,
    UpdateContext,
)
from pixelhub.sdk.push import read_push
from pixelhub.sdk.sources import PUSH, CustomSourceRef

if TYPE_CHECKING:
    from pydantic import JsonValue

__all__ = ["FitnessApp", "FitnessConfig"]


class FitnessApp(MinutePage[FitnessConfig]):
    manifest = AppManifest(
        id="fitness",
        name="Fitness",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.SPORT,
        profiles=PROFILES,
        description="Weekly goals, recent activities and race countdown using "
        "your own imported Strava TCX summaries.",
        icon_art=(".......", ".##.##.", "#..#..#", "#.#...#", ".#.#.#.", "..#.#..", "...#..."),
        min_width=64,
        min_height=32,
        refresh_interval=5,
        frame_interval=5,
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(PUSH,),
    )
    Config = FitnessConfig

    def __init__(self, config: FitnessConfig) -> None:
        super().__init__(config)
        self._simulate = config.simulate
        self._feed: DataSubscription[JsonValue] | None = None
        self._week = Week()

    async def start(self, ctx: AppContext) -> None:
        self._simulate = self.config.simulate or ctx.all_simulated
        if self.config.push_key and not self._simulate:
            try:
                self._feed = ctx.subscribe_source(CustomSourceRef(source=self.config.push_key))
            except (LookupError, RuntimeError, ValueError):
                self._feed = None

    async def stop(self) -> None:
        if self._feed:
            self._feed.close()
        self._feed = None
        self._week = Week()

    def _sample(self, now: datetime, prefs: Preferences) -> Week:
        snap = self._feed.snapshot if self._feed else None
        simulated = self._simulate or bool(snap and snap.simulated)
        if snap and not simulated and not snap.is_stale(now):
            reading = read_push(snap.value, now)
            if (
                reading
                and not reading.expired
                and reading.received_at
                and reading.received_at.tzinfo
                and reading.received_at <= now
            ):
                try:
                    data = Import.model_validate(reading.data)
                except ValidationError:
                    pass
                else:
                    return summarise(
                        now, prefs, self.config, data.activities, updated=reading.received_at
                    )
        return summarise(now, prefs, self.config, [], simulated=simulated)

    async def update(self, ctx: UpdateContext) -> None:
        self._week = self._sample(ctx.now, ctx.preferences)

    def state(self) -> dict[str, Any]:
        return {
            **asdict(self._week),
            "goal_km": self.config.goal_km or None,
            "goal_minutes": self.config.goal_minutes or None,
            "race_name": self.config.race_name if self._week.race_days is not None else None,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        draw(canvas, ctx, self.config, self._sample(ctx.now, ctx.preferences))
