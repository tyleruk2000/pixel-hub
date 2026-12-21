"""Follow a selected vehicle or a private trip report on a display."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.providers.adsb import ADSB_LOL_ATTRIBUTION, AdsbLolTraffic, Traffic
from pixelhub.providers.raildata import ATTRIBUTION, RailDataBoard, StationBoard
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    RenderContext,
    UpdateContext,
)
from pixelhub.sdk.sources import (
    CUSTOM_FILE,
    CUSTOM_HTTP,
    SOURCE_ID_PATTERN,
    WEBHOOK,
    CustomSourceRef,
)

from .display import draw
from .reports import Mode, Report, flight, sample, ship, train

MAX_AGE = timedelta(minutes=10)


class JourneyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Mode = "road"
    target: str = Field(
        default="",
        max_length=96,
        description="Trip ID, exact flight callsign, UK departure time (HH:MM) or vessel MMSI.",
    )
    station: str = Field(
        default="",
        pattern=r"^([A-Za-z]{3})?$",
        description="For a UK train, the departure station code, such as WNT.",
    )
    source_id: str = Field(
        default="",
        pattern=f"^$|{SOURCE_ID_PATTERN}",
        description="Custom source for trip reports or AIS. "
        "Leave blank to use UK rail or nearby adsb.lol flights. "
        "Selected positions are visible on dashboards.",
        json_schema_extra={"x-pixelhub-source": "custom"},
    )
    simulate: bool = Field(default=False, description="Show a SIM trip offline.")


class JourneyApp(MinutePage[JourneyConfig]):
    Config = JourneyConfig
    manifest = AppManifest(
        id="journey",
        name="Journey tracker",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.TRANSPORT,
        description="Follow one flight, UK departure, ship or road trip. "
        "Flights send your location to adsb.lol. Use a custom source for private reports.",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        frame_interval=5,
        refresh_interval=5,
        icon_art=("##.....", "##.###.", ".#.#.#.", ".###.#.", ".....#.", "....###", ".....#."),
        required_providers=(AdsbLolTraffic.id, RailDataBoard.id, CUSTOM_HTTP, CUSTOM_FILE, WEBHOOK),
        attribution=f"{ADSB_LOL_ATTRIBUTION} · {ATTRIBUTION}",
    )

    def __init__(self, config: JourneyConfig) -> None:
        super().__init__(config)
        self._simulate = config.simulate
        self._air: DataSubscription[Traffic] | None = None
        self._rail: DataSubscription[StationBoard] | None = None
        self._custom: DataSubscription[JsonValue] | None = None
        self._setup = ""
        self.notice = ""
        self.data = Freshness(DataState.WAITING)
        self.report: Report | None = None

    async def start(self, ctx: AppContext) -> None:
        self._simulate = self.config.simulate or ctx.all_simulated
        config = self.config
        self._setup = ""
        if self._simulate:
            return
        if not config.target:
            self._setup = "Set target"
        elif config.source_id:
            try:
                self._custom = ctx.subscribe_source(
                    CustomSourceRef(source=config.source_id), render_on_change=False
                )
            except (LookupError, RuntimeError, ValueError):
                self._setup = "Check source"
        elif config.mode == "flight":
            loc = ctx.preferences.location
            if loc:
                self._air = ctx.subscribe(
                    AdsbLolTraffic(
                        loc.latitude, loc.longitude, 250, api_key=ctx.secret("adsb_lol_api_key")
                    ),
                    render_on_change=False,
                )
            else:
                self._setup = "Set location"
        elif config.mode == "train":
            key = ctx.secret("rdm_ldb_api_key")
            if config.station and (key or ctx.is_simulated(RailDataBoard.id)):
                self._rail = ctx.subscribe(
                    RailDataBoard(config.station, api_key=key), render_on_change=False
                )
            else:
                self._setup = "Set station" if not config.station else "Set rail key"
        else:
            self._setup = "Set source"

    async def stop(self) -> None:
        for sub in self._air, self._rail, self._custom:
            if sub:
                sub.close()
        self._air = self._rail = self._custom = None
        self.report = None
        self.data = Freshness(DataState.WAITING)
        self.notice = ""

    def _read(self, now: datetime) -> Report | None:
        target = self.config.target
        if self._air and (air := self._air.snapshot):
            return flight(air.value, target, air.fetched_at)
        if self._rail and (rail := self._rail.snapshot):
            return train(rail.value, target)
        if self._custom and (custom := self._custom.snapshot):
            if (
                self.config.mode == "ship"
                and isinstance(custom.value, dict)
                and "data" in custom.value
            ):
                return ship(custom.value, target, now)
            report = Report.model_validate(custom.value)
            return report if report.id == target else None
        return None

    async def update(self, ctx: UpdateContext) -> None:
        self.report = None
        self.notice = self._setup
        self.data = Freshness.of(self._air or self._rail or self._custom, ctx.now)
        if self._simulate or self.data.simulated:
            self.report = sample(self.config.mode, ctx.now.replace(second=0, microsecond=0))
            self.data = Freshness(DataState.OK, simulated=True)
            return
        if not self.data.has_data:
            return
        try:
            report = self._read(ctx.now)
        except ValueError:
            self.notice = "Check report"
            self.data = Freshness(DataState.ERROR)
            return
        if not report:
            self.notice = "No match"
            return
        age = ctx.now - report.observed_at
        if age < timedelta(0):
            self.notice = "Check time"
            self.data = Freshness(DataState.ERROR)
            return
        if age > MAX_AGE or self.data.state == DataState.STALE:
            self.data = Freshness(DataState.STALE, max(age, self.data.age or timedelta(0)))
        self.report = report

    def state(self) -> dict[str, Any]:
        return {
            "mode": self.config.mode,
            "report": self.report.model_dump(mode="json") if self.report else None,
            "notice": self.notice,
            "simulated": self.data.simulated,
            "stale": self.data.state == DataState.STALE,
            "attribution": ADSB_LOL_ATTRIBUTION
            if self._air
            else ATTRIBUTION
            if self._rail
            else None,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        draw(
            canvas,
            ctx,
            self.config.mode,
            self.report,
            self.data,
            notice=self.notice,
            source="adsb.lol" if self._air else "National Rail" if self._rail else "Trip report",
        )
