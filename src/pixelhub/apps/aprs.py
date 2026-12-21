"""APRS: stations heard nearby, messages to you, weather stations and your own tracker.

Receive-only. Data comes from APRS-IS (a Tier 2 server, filtered to a range
around home, messages to your callsign and a watch list) or from your own TNC
over KISS/TCP (e.g. Direwolf). PixelHub never transmits and never sends a
packet to APRS-IS: the login line uses the receive-only passcode -1.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps import aprs_hires, aprs_screens
from pixelhub.apps.aprs_screens import AprsView, build_view
from pixelhub.apps.radio_common import CALLSIGN_PATTERN, WATCH_PATTERN, base_call, watch_matches
from pixelhub.providers.aprs import (
    ATTRIBUTION,
    ATTRIBUTION_URL,
    DEFAULT_KISS_PORT,
    DEFAULT_PORT,
    DEFAULT_SERVER,
    AprsIsFeed,
    KissTncFeed,
    build_filter,
)
from pixelhub.providers.aprs_log import AprsState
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
    draw_frame,
    draw_notice,
)
from pixelhub.sdk.events import PriorityName
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice, next_minute
from pixelhub.sdk.screen import CAUTION
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from pixelhub.sdk import Location

log = logging.getLogger(__name__)

Screen = Literal["stations", "messages", "weather", "tracker", "map"]
HOST_PATTERN = r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$"
WATCH_GAP = timedelta(minutes=30)
"""A watched station heard again after this long raises ``aprs.watch_heard``."""
MAX_KNOWN = 2000
WATCH_RE = re.compile(WATCH_PATTERN)


def _all_screens() -> list[Screen]:
    return ["stations", "messages", "weather", "tracker", "map"]


class AprsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["aprs-is", "kiss"] = Field(
        default="aprs-is",
        description="APRS-IS over the internet, or your own TNC (KISS over TCP, e.g. Direwolf).",
    )
    callsign: str | None = Field(
        default=None,
        pattern=CALLSIGN_PATTERN,
        description="Your callsign (required): messages to it (any SSID) and your own "
        "stations are shown. APRS-IS is for licensed radio amateurs.",
    )
    login_ssid: str = Field(
        default="PH",
        pattern=r"^[A-Z0-9]{1,2}$",
        description="SSID of PixelHub's receive-only APRS-IS login (e.g. M0ABC-PH). Use one "
        "none of your own stations or iGates uses: logins must be unique.",
    )
    range_km: int = Field(
        default=50, ge=5, le=300, description="Show stations within this distance of home."
    )
    watch: list[str] = Field(
        default_factory=list,
        max_length=9,
        description="Callsigns to track wherever they are (M0XYZ-9, or M0XYZ* for all SSIDs).",
        json_schema_extra={"items": {"pattern": WATCH_PATTERN}},
    )
    server: str = Field(
        default=DEFAULT_SERVER,
        pattern=HOST_PATTERN,
        description="APRS-IS server (a Tier 2 rotation: rotate.aprs2.net, euro.aprs2.net, ...).",
    )
    port: int = Field(default=DEFAULT_PORT, ge=1, le=65535, description="Filtered port: 14580.")
    extra_filter: str = Field(
        default="",
        max_length=120,
        pattern=r"^[A-Za-z0-9/*.\- ]*$",
        description="Advanced: more APRS-IS server filter terms, e.g. 't/w' (aprs-is.net "
        "filter guide). Keep it narrow: never ask for a near-full feed.",
    )
    kiss_host: str = Field(
        default="",
        pattern=r"^$|" + HOST_PATTERN,
        description="TNC host for the KISS source (Direwolf: the machine running it).",
    )
    kiss_port: int = Field(default=DEFAULT_KISS_PORT, ge=1, le=65535, description="KISS port.")
    kiss_local_network: bool = Field(
        default=True, description="The TNC is on my local network (allows private addresses)."
    )
    screens: list[Screen] = Field(
        default_factory=_all_screens,
        min_length=1,
        description="Screens in the rotation.",
        json_schema_extra={"uniqueItems": True},
    )
    show_bulletins: bool = Field(default=True, description="Show bulletins and announcements.")
    max_age_min: int = Field(
        default=60, ge=5, le=1440, description="Stations not heard for this long are dropped."
    )
    page_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page.")

    @field_validator("callsign", mode="before")
    @classmethod
    def _callsign(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper() or None
        return value

    @field_validator("login_ssid", mode="before")
    @classmethod
    def _ssid(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("kiss_host", "server", mode="before")
    @classmethod
    def _host(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("watch", mode="before")
    @classmethod
    def _watch(cls, value: object) -> object:
        if isinstance(value, list):
            return [v.strip().upper() for v in value if isinstance(v, str) and v.strip()]
        return value

    @field_validator("watch")
    @classmethod
    def _watch_valid(cls, value: list[str]) -> list[str]:
        for item in value:
            if not WATCH_RE.match(item):
                raise ValueError(f"not a callsign: {item!r}")
        return list(dict.fromkeys(value))

    @field_validator("screens")
    @classmethod
    def _screens(cls, value: list[Screen]) -> list[Screen]:
        return list(dict.fromkeys(value))

    @property
    def login(self) -> str | None:
        if self.callsign is None:
            return None
        return f"{base_call(self.callsign)}-{self.login_ssid}"


class AprsApp(AppPlugin[AprsConfig]):
    manifest = AppManifest(
        id="aprs",
        name="APRS",
        description="Stations heard nearby, messages to you, weather stations and your tracker "
        "(APRS-IS or your own TNC; receive-only).",
        icon="radio",
        icon_art=(
            "...#...",
            "..#.#..",
            ".#...#.",
            "...#...",
            "..###..",
            ".#.#.#.",
            "#..#..#",
        ),
        category=AppCategory.RADIO_SPACE,
        version="0.1.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        refresh_interval=15.0,
        frame_interval=1.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd"),
        required_providers=(AprsIsFeed.id, KissTncFeed.id),
        attribution=ATTRIBUTION,
        attribution_url=ATTRIBUTION_URL,
    )
    Config = AprsConfig

    def __init__(self, config: AprsConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[AprsState] | None = None
        self._ctx: AppContext | None = None
        self._home: Location | None = None
        self._units: Literal["metric", "imperial"] = "metric"
        self._problem: str | None = None
        self._seen_seq: int | None = None
        self._known: set[str] = set()
        self._watch_last: dict[str, datetime] = {}

    # -- lifecycle --------------------------------------------------------------------------

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._home = ctx.preferences.location
        self._units = ctx.preferences.units
        self._seen_seq = None
        cfg = self.config
        login = cfg.login
        if login is None or cfg.callsign is None:
            self._problem = "SET CALLSIGN"
            return
        lat = self._home.latitude if self._home else None
        lon = self._home.longitude if self._home else None
        if cfg.source == "kiss":
            if not cfg.kiss_host:
                self._problem = "SET TNC HOST"
                return
            self._sub = ctx.subscribe(
                KissTncFeed(
                    cfg.kiss_host,
                    cfg.kiss_port,
                    local_network=cfg.kiss_local_network,
                    owner=cfg.callsign,
                    latitude=lat,
                    longitude=lon,
                )
            )
        else:
            server_filter = build_filter(
                lat,
                lon,
                cfg.range_km,
                callsign=cfg.callsign,
                watch=tuple(cfg.watch),
                extra=cfg.extra_filter,
            )
            self._sub = ctx.subscribe(
                AprsIsFeed(
                    login,
                    server_filter,
                    latitude=lat,
                    longitude=lon,
                    server=cfg.server,
                    port=cfg.port,
                )
            )
        self._problem = None

    async def stop(self) -> None:
        if self._sub is not None:
            self._sub.close()
            self._sub = None
        self._ctx = None

    def _state_value(self) -> AprsState | None:
        snapshot = self._sub.snapshot if self._sub is not None else None
        return snapshot.value if snapshot is not None else None

    def view(self, now: datetime) -> AprsView | None:
        state = self._state_value()
        if state is None or self.config.callsign is None:
            return None
        return build_view(state, self.config, self._home, now, self._units)

    # -- events -----------------------------------------------------------------------------

    async def update(self, ctx: UpdateContext) -> None:
        if self._sub and self._sub.snapshot and self._sub.snapshot.simulated:
            return
        state = self._state_value()
        if state is None or self._ctx is None or self.config.callsign is None:
            return
        first = self._seen_seq is None
        owner = base_call(self.config.callsign)
        newest = max((m.seq for m in state.messages), default=0)
        if not first:
            for message in reversed(state.messages):
                if message.seq <= (self._seen_seq or 0) or base_call(message.addressee) != owner:
                    continue
                self._emit(
                    "aprs.message",
                    f"APRS {message.source}",
                    detail=message.text[:96] or None,
                    priority="high",
                    dedupe_key=f"aprs:msg:{message.source}:{message.number or message.seq}",
                )
        self._seen_seq = newest
        cutoff = ctx.now - timedelta(minutes=self.config.max_age_min)
        view = build_view(state, self.config, self._home, ctx.now, self._units)
        nearby = {row.callsign for row in view.stations}
        for station in state.stations:
            if station.last_heard < cutoff:
                break
            key = station.callsign.upper()
            if not first and key not in self._known and station.callsign in nearby:
                self._emit(
                    "aprs.station_new",
                    f"New APRS {station.callsign}",
                    detail=station.comment[:96] or None,
                    priority="low",
                    dedupe_key=f"aprs:new:{key}",
                )
            self._known.add(key)
            if any(watch_matches(w, station.callsign) for w in self.config.watch):
                last = self._watch_last.get(key)
                if not first and (last is None or station.last_heard - last >= WATCH_GAP):
                    self._emit(
                        "aprs.watch_heard",
                        f"Heard {station.callsign}",
                        detail=station.comment[:96] or station.status or None,
                        priority="normal",
                        dedupe_key=f"aprs:watch:{key}",
                    )
                self._watch_last[key] = station.last_heard
        if len(self._known) > MAX_KNOWN:
            self._known = {s.callsign.upper() for s in state.stations}

    def _emit(
        self, kind: str, title: str, *, detail: str | None, priority: PriorityName, dedupe_key: str
    ) -> None:
        if self._ctx is None:
            return
        try:
            self._ctx.emit_event(
                kind,
                title[:48],
                detail=detail,
                priority=priority,
                dedupe_key=dedupe_key,
            )
        except ValueError:
            log.warning("APRS event %s was not valid", kind)

    # -- state ------------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        snapshot = self._sub.snapshot if self._sub is not None else None
        base: dict[str, Any] = {
            "source": self.config.source,
            "callsign": self.config.callsign,
            "problem": self._problem,
            "attribution": ATTRIBUTION,
            "simulated": bool(snapshot and snapshot.simulated),
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot else None,
            "receive_only": True,
        }
        if snapshot is None or self.config.callsign is None:
            return {**base, "stations": [], "messages": [], "weather": []}
        view = build_view(snapshot.value, self.config, self._home, snapshot.fetched_at, "metric")
        return {**base, **aprs_screens.view_json(view, snapshot.value)}

    # -- rendering --------------------------------------------------------------------------

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        data = Freshness.of(self._sub, ctx.now)
        if self._problem is not None:
            body = draw_frame(canvas, ctx, title="APRS", rule=CAUTION)
            detail = (
                ["IN THE APRS APP", "SETTINGS"]
                if self._problem == "SET CALLSIGN"
                else ["IN THE APP SETTINGS"]
            )
            draw_notice(canvas, body, self._problem, detail, color=CAUTION)
            return
        screens = self.config.screens
        screen = screens[page_index(ctx.now, self.config.page_seconds * 2, len(screens))]
        units = ctx.preferences.units
        view = None
        state = self._state_value()
        if state is not None:
            view = build_view(state, self.config, ctx.preferences.location, ctx.now, units)
        aprs_screens.draw(canvas, ctx, screen=screen, view=view, data=data, config=self.config)

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        data = Freshness.of(self._sub, ctx.now)
        snapshot = self._sub.snapshot if self._sub is not None else None
        title = "APRS"
        context = self.config.callsign or ""
        footer = "Receive only · " + (
            "APRS-IS (aprs2.net)" if self.config.source == "aprs-is" else "your TNC (KISS)"
        )
        body = draw_page(
            canvas,
            ctx,
            style,
            title=title,
            context=context,
            footer=footer,
            data=data,
            updated=snapshot.fetched_at if snapshot else None,
        )
        if self._problem is not None:
            words = {
                "SET CALLSIGN": "Set your callsign in the APRS app's settings.",
                "SET TNC HOST": "Set the TNC host in the APRS app's settings.",
            }
            draw_page_notice(canvas, style, body, words.get(self._problem, self._problem))
            return
        view = None
        if snapshot is not None:
            view = build_view(
                snapshot.value,
                self.config,
                ctx.preferences.location,
                ctx.now,
                ctx.preferences.units,
            )
        aprs_hires.draw(canvas, ctx, style, body, view=view, data=data)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None


PLUGIN = AprsApp
