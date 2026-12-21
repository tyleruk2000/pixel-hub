"""Read a local player's current track without control privileges or artwork fetches."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from pixelhub.apps.music.model import MusicConfig, Track, View
from pixelhub.apps.music.screens import draw
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    RenderContext,
    UpdateContext,
)
from pixelhub.sdk.push import read_push
from pixelhub.sdk.sources import HOME_ASSISTANT, PUSH, CustomSourceRef, HomeAssistantRef

if TYPE_CHECKING:
    from pydantic import JsonValue

__all__ = ["MusicApp", "MusicConfig"]


def _demo(now: datetime) -> View:
    return View(
        Track(
            status="playing",
            title="Amber Signal",
            artist="The Lowlands",
            album="Field Notes",
            position_s=84,
            duration_s=218,
        ),
        simulated=True,
        updated=now,
    )


class MusicApp(MinutePage[MusicConfig]):
    manifest = AppManifest(
        id="music",
        name="Now playing",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.OTHER,
        profiles=PROFILES,
        description="Local media player, track and artist from Home Assistant or a push key. "
        "Add your own pixel artwork to a push.",
        icon_art=("..#####", "..#...#", "..#...#", "..#..##", ".##.###", "###..#.", ".#....."),
        min_width=64,
        min_height=32,
        refresh_interval=2,
        frame_interval=0.2,
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(HOME_ASSISTANT, PUSH),
    )
    Config = MusicConfig

    def __init__(self, config: MusicConfig) -> None:
        super().__init__(config)
        self._simulate = config.source == "simulated"
        self._feed: DataSubscription[JsonValue] | None = None
        self._view = View()

    async def start(self, ctx: AppContext) -> None:
        c = self.config
        self._simulate = c.source == "simulated" or ctx.is_simulated(
            HOME_ASSISTANT if c.source == "homeassistant" else PUSH
        )
        if self._simulate:
            return
        ref = (
            HomeAssistantRef(entity_id=c.entity)
            if c.source == "homeassistant"
            else CustomSourceRef(source=c.push_key)
        )
        try:
            self._feed = ctx.subscribe_source(ref)
        except (LookupError, RuntimeError, ValueError):
            self._feed = None

    async def stop(self) -> None:
        if self._feed:
            self._feed.close()
        self._feed = None
        self._view = View()

    def _sample(self, now: datetime) -> View:
        snap = self._feed.snapshot if self._feed else None
        if self._simulate or (snap and snap.simulated):
            return _demo(now)
        if not snap or snap.is_stale(now):
            return View()
        try:
            if self.config.source == "homeassistant":
                track = Track.from_ha(snap.value)
            else:
                reading = read_push(snap.value, now)
                if not reading or reading.expired:
                    return View()
                track = Track.model_validate(reading.data)
        except ValidationError:
            return View()
        if track and track.status in {"idle", "off"}:
            track = Track(status=track.status)
        return View(track, updated=snap.fetched_at)

    async def update(self, ctx: UpdateContext) -> None:
        self._view = self._sample(ctx.now)

    def state(self) -> dict[str, Any]:
        t = self._view.track
        return {
            "status": t.status if t else None,
            "title": t.title if t else None,
            "artist": t.artist if t else None,
            "album": t.album if t else None,
            "duration_s": t.duration_s if t else None,
            "position_s": t.position_s if t else None,
            "has_cover": bool(t and t.cover),
            "simulated": self._view.simulated,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        draw(canvas, ctx, self._sample(ctx.now))
