"""Subscribe only to the selected push keys. Forecasts stay on this hub."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pixelhub.apps.ai_usage.model import History, Usage, View, Window
from pixelhub.apps.ai_usage.screens import draw
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataSubscription,
    RenderContext,
    RenderProfile,
    UpdateContext,
)
from pixelhub.sdk.page import next_minute
from pixelhub.sdk.push import read_push
from pixelhub.sdk.sources import PUSH, CustomSourceRef
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from pydantic import JsonValue

MAX_SOURCES = 4


class AIUsageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    push_keys: str = Field(
        default="",
        max_length=136,
        title="Push key IDs",
        description="Create a push key per provider in Settings → Custom sources. "
        "Enter up to four IDs, separated by commas. Keep the secret tokens on your computer.",
    )
    simulate: bool = Field(default=False, description="Preview sample data labelled SIM.")
    monthly_budget_usd: float = Field(
        default=0,
        ge=0,
        le=1e12,
        title="Monthly budget (USD)",
        description="Each monthly USD report without a limit uses this target. Zero disables it.",
    )
    warning_percent: int = Field(
        default=80, ge=1, le=100, description="Raise a quota warning at this percentage."
    )
    lookback_hours: int = Field(
        default=24, ge=1, le=168, description="Hours of recent samples used for forecasts."
    )
    page_seconds: int = Field(
        default=15,
        ge=5,
        le=300,
        description="Seconds per provider. E-paper changes at most once per minute.",
    )

    @field_validator("push_keys")
    @classmethod
    def _ids(cls, value: str) -> str:
        if not value.strip():
            return ""
        keys = [CustomSourceRef(source=key.strip()).source for key in value.split(",")]
        if len(keys) > MAX_SOURCES or len(set(keys)) != len(keys):
            raise ValueError("Use up to four different push key IDs.")
        return ",".join(keys)


def demo(now: datetime, index: int) -> View:
    """Explicit simulation only, with no persistence or automation side effects."""
    at = now.astimezone(UTC).replace(second=0, microsecond=0)
    first = at.replace(day=1, hour=0, minute=0)
    if index % 2:
        usage = Usage(
            provider="Claude 5h",
            used=74,
            limit=100,
            unit="%",
            window=Window(start=at - timedelta(hours=3), end=at + timedelta(hours=2)),
        )
    else:
        usage = Usage(
            provider="API budget",
            used=68.4,
            limit=100,
            unit="USD",
            sessions=14,
            window=Window(start=first, end=(first + timedelta(days=31)).replace(day=1)),
        )
    points = [
        (at.timestamp() - 900 * (7 - i), usage.used - diff)
        for i, diff in enumerate((3.4, 3.1, 3.0, 1.7, 1.5, 0.8, 0.7, 0.0))
    ]
    return View("SIM", History(source="demo", usage=usage, points=points), simulated=True)


class AIUsageApp(AppPlugin[AIUsageConfig]):
    manifest = AppManifest(
        id="ai_usage",
        name="AI usage",
        description="Track AI quotas, reset times and API spending from push keys. "
        "Estimate when you will reach a limit.",
        category=AppCategory.UTILITIES,
        version="1.0.0",
        author="PixelHub",
        icon_art=("..###..", ".#...#.", "#.....#", "#..##.#", "#.....#", ".#...#.", "..###.."),
        min_width=64,
        min_height=32,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(PUSH,),
        refresh_interval=5,
        frame_interval=5,
    )
    Config = AIUsageConfig

    def __init__(self, config: AIUsageConfig) -> None:
        super().__init__(config)
        self._simulate = config.simulate
        self._ctx: AppContext | None = None
        self._feeds: dict[str, DataSubscription[JsonValue] | None] = {}
        self._views: list[View] = []

    async def start(self, ctx: AppContext) -> None:
        self._simulate = self.config.simulate or ctx.all_simulated
        self._ctx = ctx
        if self._simulate:
            return
        for source in self.config.push_keys.split(",") if self.config.push_keys else []:
            try:
                self._feeds[source] = ctx.subscribe_source(CustomSourceRef(source=source))
            except (LookupError, ValueError, RuntimeError):
                # Deleted key, a non-push source, or an offline CLI render.
                self._feeds[source] = None

    async def stop(self) -> None:
        for feed in self._feeds.values():
            if feed:
                feed.close()
        self._feeds.clear()
        self._views.clear()
        self._ctx = None

    def _save(
        self, ctx: AppContext, index: int, source: str, usage: Usage, at: datetime
    ) -> History:
        key = f"history:{index}"
        try:
            last = History.model_validate(ctx.storage.get(key))
        except ValidationError:
            last = None
        if last and not last.matches(source, usage):
            last = None
        if last:
            current = last.advance(usage, at.timestamp(), self.config.lookback_hours)
            if current is last:
                return last
        else:
            current = History(source=source, usage=usage, points=[(at.timestamp(), usage.used)])
        ctx.storage.set(key, current.model_dump(mode="json"))
        reset = bool(
            last
            and last.usage.window
            and usage.window
            and usage.window.start >= last.usage.window.end
        )
        if reset:
            ctx.emit_event(
                "ai.quota_reset", f"{usage.provider} quota reset", dedupe_key=f"ai:{source}:reset"
            )
        previous = last.usage.percent if last and not reset else None
        if (previous or 0) < self.config.warning_percent <= (usage.percent or 0):
            label = " EST" if usage.estimated else ""
            ctx.emit_event(
                "ai.quota_warning",
                f"{usage.provider} quota warning{label}",
                detail=f"{usage.percent:.1f}% used{label}",
                dedupe_key=f"ai:{source}:warning",
            )
        return current

    def _sample(self, ctx: AppContext, index: int, source: str, now: datetime) -> View:
        feed = self._feeds[source]
        snap = feed.snapshot if feed else None
        if snap is None or snap.simulated:
            notice = "Waiting for push" if feed else "Check push key"
            return demo(now, index) if snap else View(source, notice=notice)
        reading = read_push(snap.value, now)
        if reading is None or not reading.received_at or reading.received_at.tzinfo is None:
            return View(source, notice="Invalid push")
        at = reading.received_at
        if reading.expired or snap.is_stale(now):
            return View(source, notice="Expired")
        try:
            usage = Usage.model_validate(reading.data)
        except ValidationError:
            return View(source, notice="Check usage data")
        if at > now or (usage.window and not usage.window.start <= at <= now < usage.window.end):
            return View(source, notice="Outside window")
        if (
            self.config.monthly_budget_usd
            and usage.limit is None
            and usage.unit == "USD"
            and usage.window
            and usage.window.monthly()
        ):
            usage = usage.model_copy(update={"limit": self.config.monthly_budget_usd})
        history = self._save(ctx, index, source, usage, at)
        deadlines = [snap.fetched_at + snap.stale_after]
        if reading.expires_at:
            deadlines.append(reading.expires_at)
        if usage.window:
            deadlines.append(usage.window.end)
        return View(source, history, expires=min(deadlines))

    async def update(self, ctx: UpdateContext) -> None:
        if self._simulate:
            self._views = [demo(ctx.now, i) for i in range(2)]
        elif self._ctx:
            self._views = [
                self._sample(self._ctx, i, key, ctx.now) for i, key in enumerate(self._feeds)
            ]

    def state(self) -> dict[str, Any]:
        return {
            "providers": [v.state() for v in self._views],
            "simulated": any(v.simulated for v in self._views),
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        seconds = self.config.page_seconds
        if ctx.profile is RenderProfile.EINK:
            seconds = max(60, seconds)
        count = len(self._views)
        index = page_index(ctx.now, seconds, count)
        view = self._views[index] if count else View("AI usage", notice="Set push key")
        if view.expires and ctx.now >= view.expires:
            view = View(view.source, notice="Expired")
        draw(canvas, ctx, view, index, count, warning=self.config.warning_percent)

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now.astimezone(UTC))
