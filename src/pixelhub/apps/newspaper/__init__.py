"""A local-date front page assembled from shared provider snapshots."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from pixelhub.apps.feed import headlines
from pixelhub.apps.native import PROFILES, MinutePage, paper_time
from pixelhub.apps.weather import to_units
from pixelhub.apps.weather_icons import condition_text
from pixelhub.providers.hacker_news import HackerNews
from pixelhub.providers.icalendar import CalendarFeed, CalendarSource, upcoming
from pixelhub.providers.openmeteo import ATTRIBUTION, ATTRIBUTION_URL, Forecast, OpenMeteoForecast
from pixelhub.sdk import (
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    Preferences,
    RenderContext,
    RenderProfile,
    UpdateContext,
)
from pixelhub.sdk.sources import (
    CUSTOM_FILE,
    CUSTOM_HTTP,
    CUSTOM_RSS,
    SOURCE_ID_PATTERN,
    WEBHOOK,
    CustomSourceRef,
)

from .layout import Edition, matrix, newspaper


class NewspaperConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    masthead: str = Field(
        default="The Morning Post",
        min_length=1,
        max_length=28,
        description="Title at the top of your edition.",
    )
    note: str = Field(
        default="",
        max_length=120,
        description="A reminder visible on screens and dashboards.",
    )
    source: str = Field(
        default="",
        max_length=32,
        pattern=f"^$|{SOURCE_ID_PATTERN}",
        description="Choose a custom RSS or Atom source. Empty uses the public Hacker News feed.",
        json_schema_extra={"x-pixelhub-source": "custom"},
    )
    weather: bool = Field(default=True, description="Use Open-Meteo for the location in Settings.")
    calendar: Literal["off", "busy", "titles"] = Field(
        default="off",
        description="Busy hides event titles. Titles shows them on screens and dashboards.",
    )
    credential: str = Field(
        default="agenda_url",
        pattern=r"^agenda_[A-Za-z0-9_.-]+$",
        max_length=64,
        description="Calendar credential name from Settings, never the private link.",
    )


class NewspaperApp(MinutePage[NewspaperConfig]):
    Config = NewspaperConfig
    manifest = AppManifest(
        id="newspaper",
        name="Daily newspaper",
        version="1.0.0",
        author="PixelHub",
        description="Headlines, weather, your note and an optional calendar on one front page.",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        frame_interval=12,
        refresh_interval=60,
        icon_art=("######.", "#....#.", "#######", "#....##", "#.##.##", "#....##", "#######"),
        required_providers=(
            HackerNews.id,
            OpenMeteoForecast.id,
            CalendarSource.id,
            CUSTOM_RSS,
            CUSTOM_HTTP,
            CUSTOM_FILE,
            WEBHOOK,
        ),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )

    def __init__(self, config: NewspaperConfig) -> None:
        super().__init__(config)
        self.news: DataSubscription[JsonValue] | None = None
        self.weather: DataSubscription[Forecast] | None = None
        self.calendar: DataSubscription[CalendarFeed] | None = None
        self._now: datetime | None = None
        self._prefs = Preferences()

    async def start(self, ctx: AppContext) -> None:
        self._now, self._prefs = ctx.now, ctx.preferences
        if self.config.source:
            try:
                self.news = ctx.subscribe_source(CustomSourceRef(source=self.config.source))
            except (LookupError, RuntimeError):
                self.news = None
        else:
            self.news = ctx.subscribe(HackerNews())
        location = ctx.preferences.location
        if self.config.weather and location:
            self.weather = ctx.subscribe(OpenMeteoForecast(location.latitude, location.longitude))
        if self.config.calendar != "off":
            self.calendar = ctx.subscribe(
                CalendarSource(ctx.secret(self.config.credential), ctx.preferences.timezone)
            )

    async def update(self, ctx: UpdateContext) -> None:
        self._now, self._prefs = ctx.now, ctx.preferences

    async def stop(self) -> None:
        for sub in self.news, self.weather, self.calendar:
            if sub:
                sub.close()
        self.news = self.weather = self.calendar = None
        self._now = None

    def _agenda(self, now: datetime, prefs: Preferences) -> tuple[str, ...]:
        if self.calendar is None:
            return ()
        snap = self.calendar.snapshot
        if not snap:
            return ("Calendar unavailable",)
        if not snap.value.configured:
            return ("Set calendar credential",)
        lines = []
        for item in upcoming(snap.value, now):
            start = prefs.localize(item.start)
            if start.date() > prefs.localize(now).date():
                break
            when = "All day" if item.all_day else ("Now" if item.start <= now else f"{start:%H:%M}")
            title = item.title if self.config.calendar == "titles" else "Busy"
            lines.append(f"{when}   {title}")
        if snap.value.skipped:
            lines.insert(0, "Partial calendar")
        return tuple(lines[:4] or ["No more events today"])

    def _edition(self, now: datetime, prefs: Preferences) -> Edition:
        news = self.news.snapshot if self.news else None
        weather = self.weather.snapshot if self.weather else None
        calendar = self.calendar.snapshot if self.calendar else None
        sources = [snap for snap in (news, weather, calendar) if snap is not None]
        title, items = headlines(news.value, "", 4) if news else ("", [])
        items = [" ".join(item.split()) for item in items if item.strip()]
        if not items:
            items = ["No headlines available" if self.news else "Check your news source"]
        temp = to_units(weather.value.current.temperature_c, prefs.units) if weather else None
        code = weather.value.current.code if weather else None
        suffix = "F" if prefs.units == "imperial" else "C"
        return Edition(
            date=prefs.localize(now).date(),
            masthead=self.config.masthead,
            source=title or self.config.source or "Hacker News",
            items=tuple(items),
            note=self.config.note,
            events=self._agenda(now, prefs),
            location=(prefs.location.name or "Local weather")
            if self.weather and prefs.location
            else "",
            temperature=f"{temp}°{suffix}" if temp is not None else "--",
            is_day=weather.value.current.is_day if weather else True,
            condition=condition_text(code) or "--",
            weather_code=code,
            simulated=any(s.simulated for s in sources),
            stale=any(s.is_stale(now) for s in sources),
            fetched_at=min((s.fetched_at for s in sources), default=None),
        )

    def state(self) -> dict[str, Any]:
        if not self._now:
            return {}
        edition = self._edition(self._now, self._prefs)
        return {
            **asdict(edition),
            "date": edition.date.isoformat(),
            "fetched_at": edition.fetched_at.isoformat() if edition.fetched_at else None,
            "attribution": ATTRIBUTION,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        edition = self._edition(paper_time(ctx).now, ctx.preferences)
        if ctx.profile == RenderProfile.MATRIX:
            matrix(canvas, ctx, edition)
        else:
            newspaper(canvas, ctx, edition)
