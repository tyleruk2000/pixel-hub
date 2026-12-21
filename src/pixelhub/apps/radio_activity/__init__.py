"""Receiver reports by callsign and band, distinct from estimated propagation."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.radio_activity.render import draw_activity
from pixelhub.providers.radio_activity import (
    HOUR,
    Activity,
    DXSpider,
    PskReporter,
    Spot,
    WsprLive,
    owner,
)
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataSubscription,
    Freshness,
    RenderContext,
    RenderProfile,
    UpdateContext,
)
from pixelhub.sdk.page import next_minute


class RadioActivityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["ft8", "wspr", "dx", "rbn"] = Field(
        default="ft8",
        description="PSK Reporter FT8, WSPR Live (non-commercial use and free results only), "
        "public DX spots or Reverse Beacon Network via DXSpider.",
    )
    callsign: str = Field(
        default="",
        max_length=19,
        description="Your own callsign. Required for live reception. DX and RBN "
        "log in to a public cluster in plain text and enable skimmer spots.",
    )

    @field_validator("callsign")
    @classmethod
    def valid_call(cls, value: str) -> str:
        return owner(value)

    def provider(self) -> PskReporter | WsprLive | DXSpider:
        if self.source == "ft8":
            return PskReporter(self.callsign)
        if self.source == "wspr":
            return WsprLive(self.callsign)
        return DXSpider(self.callsign)


class RadioActivityApp(AppPlugin[RadioActivityConfig]):
    manifest = AppManifest(
        id="radio_activity",
        name="Radio activity",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.RADIO_SPACE,
        description="FT8, WSPR, RBN and DX spots. WSPR Live is non-commercial only.",
        icon_art=("...#...", ".#...#.", "..#.#..", "#..#..#", "...#...", "..#.#..", ".#####."),
        min_width=64,
        min_height=32,
        frame_interval=60.0,
        refresh_interval=60.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(PskReporter.id, WsprLive.id, DXSpider.id),
        attribution="PSK Reporter, WSPRnet via WSPR Live, DXSpider and Reverse Beacon Network.",
    )
    Config = RadioActivityConfig

    def __init__(self, config: RadioActivityConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[Activity] | None = None
        self._now: datetime | None = None

    async def start(self, ctx: AppContext) -> None:
        self._now = ctx.now
        self._sub = ctx.subscribe(self.config.provider())

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now

    def _recent(self, now: datetime) -> list[Spot]:
        snap = self._sub.snapshot if self._sub else None
        if not snap:
            return []
        skimmer = self.config.source == "rbn"
        valid = {r for r in snap.value.spots if r.skimmer == skimmer and now - HOUR <= r.at <= now}
        return sorted(
            valid, key=lambda r: (r.at, r.sender, r.receiver, r.frequency_hz), reverse=True
        )

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        source = self.config.source
        recent = self._recent(self._now) if self._now else []
        return {
            "source": source,
            "callsign": self.config.callsign or None,
            "needs_call": bool(snap and snap.value.needs_call),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "measured": source != "dx",
            "simulated": bool(snap and snap.simulated),
            "stale": bool(snap and self._now and snap.is_stale(self._now)),
            "bands": dict(Counter(r.band or "--" for r in recent)),
            "spots": [
                {
                    "sender": r.sender,
                    "receiver": r.receiver,
                    "frequency_hz": r.frequency_hz,
                    "mode": r.mode,
                    "skimmer": r.skimmer,
                    "band": r.band,
                    "at": r.at.isoformat(),
                    "snr_db": r.snr,
                    "locator": r.locator,
                }
                for r in recent
            ],
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        draw_activity(
            canvas,
            ctx,
            self.config.source,
            self._recent(ctx.now),
            Freshness.of(self._sub, ctx.now),
            fetched=snap.fetched_at if snap else None,
            needs_call=bool(snap and snap.value.needs_call),
        )

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now)
