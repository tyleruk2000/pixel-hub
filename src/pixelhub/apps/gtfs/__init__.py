"""Stop departures for a shared GTFS Realtime feed and optional static timetable."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.apps.gtfs import screens
from pixelhub.apps.native import PROFILES
from pixelhub.providers.gtfs import (
    MASSDOT,
    MAX_AGE,
    TIMETABLE,
    Board,
    Departure,
    Feed,
    Realtime,
    Timetable,
    departures,
)
from pixelhub.providers.gtfs_schedule import Schedule
from pixelhub.providers.netguard import is_ip_allowed
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    RenderContext,
    UpdateContext,
)


class GtfsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Literal["Demo", "MassDOT", "Custom"] = Field(
        default="Demo",
        description="Offline demo, public Boston data from MassDOT or a custom feed.",
    )
    stop_id: str = Field(
        json_schema_extra={"x-sources": ["MassDOT", "Custom"]},
        default="70076",
        min_length=1,
        max_length=128,
        title="Stop ID",
        description="ID from stops.txt. MassDOT 70076 is Park Street toward Alewife.",
    )
    stop_name: str = Field(
        json_schema_extra={"x-sources": ["MassDOT", "Custom"]},
        default="",
        max_length=48,
        description="Optional display name. Defaults to the timetable name or the stop ID.",
    )
    feed_url: str = Field(
        json_schema_extra={"x-sources": ["Custom"]},
        default="",
        max_length=512,
        title="Custom TripUpdates URL",
        description="Public HTTPS GTFS Realtime 2.0 protobuf. No tokens or query strings.",
    )
    schedule_url: str = Field(
        json_schema_extra={"x-sources": ["Custom"]},
        default="",
        max_length=512,
        title="Custom timetable URL",
        description="Optional HTTPS GTFS ZIP for names, cancellations and delays.",
    )
    timezone: str = Field(
        json_schema_extra={"x-sources": ["Custom"], "format": "timezone"},
        default="UTC",
        max_length=64,
        description="Time zone for feeds without a timetable, e.g. Europe/London.",
    )
    credit: str = Field(
        json_schema_extra={"x-sources": ["Custom"]},
        default="",
        max_length=10,
        description="Short provider credit. Check display terms first.",
    )

    @field_validator("timezone")
    @classmethod
    def zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Enter a time zone such as Europe/London") from exc
        return value

    @field_validator("feed_url", "schedule_url")
    @classmethod
    def public(cls, value: str) -> str:
        if not value:
            return value
        try:
            url = httpx.URL(value)
        except httpx.InvalidURL as exc:
            raise ValueError("Enter a valid HTTPS URL") from exc
        if (
            url.scheme != "https"
            or not url.host
            or url.host == "localhost"
            or url.userinfo
            or url.query
            or url.fragment
        ):
            raise ValueError("Use a public HTTPS URL without credentials, queries or fragments")
        try:
            allowed = is_ip_allowed(url.host)
        except ValueError:
            return str(url)  # The guarded transport resolves and checks DNS before each request.
        if not allowed:
            raise ValueError("Use a public HTTPS address")
        return str(url)

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if self.source == "Custom" and not self.feed_url:
            raise ValueError("Enter the public TripUpdates URL for a custom feed")
        return self

    @property
    def attribution(self) -> str:
        if self.source == "Demo":
            return ""
        if (
            self.source == "MassDOT"
            or MASSDOT in (self.feed_url, self.schedule_url)
            or self.schedule_url == TIMETABLE
        ):
            return "MassDOT"
        return self.credit


class GtfsApp(AppPlugin[GtfsConfig]):
    manifest = AppManifest(
        id="gtfs",
        name="Transit departures",
        category=AppCategory.TRANSPORT,
        version="1.0.0",
        author="PixelHub",
        description="Bus, train and tram departures from GTFS Realtime or an offline demo.",
        icon_art=(".#####.", "#..#..#", "#..#..#", "#######", "#.#.#.#", "#######", ".#...#."),
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        frame_interval=15.0,
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(Realtime.id, Timetable.id),
    )
    Config = GtfsConfig

    def __init__(self, config: GtfsConfig) -> None:
        super().__init__(config)
        self._live: DataSubscription[Feed] | None = None
        self._table: DataSubscription[Schedule] | None = None
        self._now: datetime | None = None
        self._cached: tuple[Feed, Schedule | None, tuple[Departure, ...]] | None = None

    async def start(self, ctx: AppContext) -> None:
        self._now = ctx.now
        c = self.config
        if c.source == "Demo":
            return
        mass = c.source == "MassDOT"
        self._live = ctx.subscribe(Realtime(MASSDOT if mass else c.feed_url))
        table_url = TIMETABLE if mass else c.schedule_url
        if table_url:
            self._table = ctx.subscribe(Timetable(table_url, c.stop_id))

    async def stop(self) -> None:
        if self._live:
            self._live.close()
        if self._table:
            self._table.close()
        self._live = None
        self._table = None
        self._cached = None
        self._now = None

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now

    def _read(self, now: datetime) -> tuple[Board | None, Freshness]:
        c = self.config
        if c.source == "Demo":
            feed = Feed(now.replace(second=0, microsecond=0))
            return Board(
                "Market Square", "UTC", feed.as_of, departures(feed, c.stop_id, None)
            ), Freshness(DataState.OK, simulated=True)
        data = Freshness.of(self._live, now)
        snap = self._live.snapshot if self._live else None
        table = self._table.snapshot if self._table else None
        if self._table:
            data = Freshness.combine(data, Freshness.of(self._table, now))
        if not snap or not data.has_data:
            return None, data
        feed = snap.value
        schedule = table.value if table else None
        zone = schedule.timezone if schedule else c.timezone
        name = c.stop_name or (schedule.stop_name if schedule else c.stop_id)
        age = now - feed.as_of
        if age < -MAX_AGE:
            return None, Freshness(DataState.ERROR, simulated=data.simulated)
        if data.state == DataState.STALE or age > MAX_AGE:
            return Board(name, zone, feed.as_of, ()), Freshness(
                DataState.STALE, max(age, data.age or snap.age(now)), data.simulated
            )
        if self._cached is None or self._cached[0] is not feed or self._cached[1] is not schedule:
            self._cached = (feed, schedule, departures(feed, c.stop_id, schedule))
        upcoming = tuple(d for d in self._cached[2] if d.when is None or d.when >= now)
        return Board(name, zone, feed.as_of, upcoming[:20]), data

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        board, data = self._read(ctx.now)
        screens.render(canvas, ctx, board, data, self.config.attribution, configured=True)

    def state(self) -> dict[str, Any]:
        if self._now is None:
            return {}
        board, data = self._read(self._now)
        return {
            "stop_id": self.config.stop_id if self.config.source != "Demo" else None,
            "stop": board.stop if board else None,
            "timezone": board.timezone if board else None,
            "as_of": board.as_of.isoformat() if board and board.as_of else None,
            "simulated": data.simulated,
            "stale": data.state == DataState.STALE,
            "status": data.state.name.lower(),
            "attribution": self.config.attribution,
            "departures": [
                {
                    "route": d.route,
                    "headsign": d.headsign,
                    "when": d.when.isoformat() if d.when and d.status == "estimated" else None,
                    "status": d.status,
                    "estimated": d.status == "estimated",
                }
                for d in (board.departures if board else ())
            ],
        }


PLUGIN = GtfsApp
