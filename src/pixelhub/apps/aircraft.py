"""Aircraft overhead: the nearest aircraft around your location, one card each, a
"nearest" table, and a useful idle screen when the sky is clear.

Works out of the box with no hardware: the default source is adsb.lol over the
internet. A local readsb/dump1090/tar1090 receiver works offline; OpenSky (free
account) and ADS-B Exchange (paid) are optional. Routes, if switched on, come from
adsbdb.com and are shown only when they fit the aircraft's position. Cards come in
three densities (``layout``); see ``aircraft_cards``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps import aircraft_cards as cards
from pixelhub.apps import aircraft_idle as idle
from pixelhub.apps import aircraft_radar, aircraft_route, aircraft_views
from pixelhub.apps import aircraft_track_view as track_view
from pixelhub.apps.aircraft_art import arrow
from pixelhub.apps.aircraft_events import fields_near, movements
from pixelhub.apps.aircraft_hires import Scene, View, plain
from pixelhub.apps.aircraft_sky import (
    Filters,
    Sighting,
    Sky,
    Units,
    altitude_text,
    distance_text,
    radius_text,
    silhouette_for,
    sky,
    to_feet,
    to_km,
)
from pixelhub.apps.aircraft_status import SEPARATOR, accent, status
from pixelhub.apps.aircraft_track import Status, Track, TrackedFlight, TrackSet
from pixelhub.providers.adsb import (
    ADSB_LOL_ATTRIBUTION,
    ADSB_LOL_ATTRIBUTION_URL,
    AdsbExchangeTraffic,
    AdsbLolTraffic,
    ReceiverTraffic,
    Traffic,
    TrafficProvider,
)
from pixelhub.providers.adsb_routes import ADSBDB_ATTRIBUTION
from pixelhub.providers.adsb_track import DAILY_QUOTA, daily_requests
from pixelhub.providers.aircraft_types import type_name
from pixelhub.providers.airports import AirportInfo, airports_near
from pixelhub.providers.aviationweather import (
    ATTRIBUTION as AWC_ATTRIBUTION,
)
from pixelhub.providers.aviationweather import (
    AviationWeatherReports,
    Metar,
    StationReports,
)
from pixelhub.providers.geo import KM_PER_NM, compass_point, octant
from pixelhub.providers.opensky import OPENSKY_ATTRIBUTION, OpenSkyTraffic
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    Column,
    DataState,
    DataSubscription,
    Freshness,
    HealthStatus,
    InputEvent,
    Rect,
    RenderContext,
    RenderProfile,
    Snapshot,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    format_age,
    frame_layout,
    load_font,
)
from pixelhub.sdk.flaps import FlapBoard
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.page import next_boundary as paper_boundary
from pixelhub.sdk.page import next_minute as paper_minute
from pixelhub.sdk.screen import ALERT, CAUTION, FAINT, LABEL, TEXT
from pixelhub.sdk.widgets import MISSING, draw_table, page_index

Source = Literal["online", "receiver", "opensky", "adsbexchange-paid"]
Layout = Literal["friendly", "technical", "classic"]
Idle = Literal["summary", "clock", "nearest_airport_metar", "tracked"]

# Names of credentials the owner stores under Settings -> API credentials:
SECRET_ADSB_LOL = "adsb_lol_api_key"  # noqa: S105
SECRET_OPENSKY_ID = "opensky_client_id"  # noqa: S105
SECRET_OPENSKY_SECRET = "opensky_client_secret"  # noqa: S105
SECRET_ADSBX = "adsbexchange_api_key"  # noqa: S105
SOURCE_LABELS: dict[Source, str] = {
    "online": "ADSB.LOL",
    "receiver": "RECEIVER",
    "opensky": "OPENSKY",
    "adsbexchange-paid": "ADSBX",
}
ATTRIBUTIONS: dict[Source, str] = {
    "online": ADSB_LOL_ATTRIBUTION,
    "receiver": "Aircraft data from your own receiver",
    "opensky": OPENSKY_ATTRIBUTION,
    "adsbexchange-paid": "Aircraft data from ADS-B Exchange (paid subscription)",
}
REARM = timedelta(minutes=10)
"""An aircraft must stay out of the notify radius this long to be announced again."""
TABLE_ROWS = 5
METAR_WITHIN_KM = 80.0
METAR_STATIONS = 3
SIM_TAG_WIDTH = 18

CardDrawer = Callable[[Canvas, Rect, Sighting, Units], None]
CARDS: dict[Layout, tuple[CardDrawer, CardDrawer]] = {
    "friendly": (cards.friendly, cards.friendly_compact),
    "technical": (cards.technical, cards.technical_compact),
    "classic": (cards.classic, cards.classic_compact),
}


class AircraftConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Source = Field(
        default="online",
        description="online: adsb.lol over the internet, no hardware needed (default). "
        "receiver: your own readsb/dump1090/tar1090 on the local network, works offline. "
        "opensky: OpenSky Network, free for non-commercial use (optional credentials "
        "opensky_client_id and opensky_client_secret). adsbexchange-paid: ADS-B Exchange, "
        "requires a paid subscription (credential adsbexchange_api_key).",
    )
    receiver_url: str | None = Field(
        default=None,
        max_length=300,
        description="Local receiver only: its aircraft.json address, e.g. "
        "http://192.168.1.20/tar1090/data/aircraft.json",
    )
    layout: Layout = Field(
        default="friendly",
        description="friendly: airline, route and a plain-language status line. technical: "
        "labelled numbers (altitude, speed, track, vertical rate, squawk). classic: the "
        "original card with every field.",
    )
    view: View = Field(
        default="card",
        description="E-paper and colour screens: card (the aircraft, its route and readings), "
        "radar (a scope of everything in range), route (the flight's arc from origin to "
        "destination; needs show_routes), split_flap (a departures-board look) or sky (an "
        "illustrated sky with the aircraft) or track (your tracked flights on a map, wherever "
        "they are; see tracked). On the LED matrix, radar, route and track have small "
        "versions; the other views use the cards.",
    )
    radius: float = Field(
        default=25, ge=1, le=150, description="Kilometres, or nautical miles with imperial units."
    )
    min_altitude: int | None = Field(
        default=None, ge=0, le=60000, description="Metres, or feet with imperial units."
    )
    max_altitude: int | None = Field(
        default=None, ge=0, le=60000, description="Metres, or feet with imperial units."
    )
    hide_ground: bool = Field(default=True, description="Hide taxiing and parked aircraft.")
    max_seen_seconds: int = Field(
        default=60,
        ge=5,
        le=300,
        description="Drop aircraft whose last position is older than this (landed or lost "
        "aircraft a receiver still lists).",
    )
    max_aircraft: int = Field(
        default=5, ge=1, le=10, description="How many of the nearest aircraft take turns."
    )
    dwell_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page.")
    show_table: bool = Field(default=True, description="A 'nearest' list after the cards.")
    idle: Idle = Field(
        default="summary",
        description="When no aircraft is in range. summary: a small radar and when one was "
        "last seen. clock: the time. nearest_airport_metar: the nearest airport's weather "
        "(AviationWeather.gov, one shared request every 5 minutes). tracked: your tracked "
        "flights (see tracked).",
    )
    tracked: list[TrackedFlight] = Field(
        default_factory=list,
        max_length=4,
        description="Flights to follow anywhere, shown by view 'track' (or when the sky is "
        'clear, with idle "tracked"). Each: {"flight": "BA118", "label": "Papa"} plus, '
        'optionally, "verb" (lands/arrives), "origin" and "destination" codes and scheduled '
        '"departs"/"arrives" times (HH:MM, your time zone) for early/late. Flight numbers '
        "become ICAO callsigns (BA118 -> BAW118) from PixelHub's airline table; some airlines "
        "fly under different callsigns: then give the callsign or the registration.",
    )
    rotate_tracked_paper: bool = Field(
        default=False,
        description="On e-paper, step through tracked flights every five minutes. "
        "Off keeps the first active flight visible.",
    )
    track_poll_minutes: int = Field(
        default=6,
        ge=5,
        le=60,
        description="Minutes between lookups per tracked flight (adsb.lol, shared quota of "
        "500 requests a day without a key: 2 flights every 6 minutes plus the area every 4 "
        "minutes is about 840, so add an adsb_lol_api_key or poll less).",
    )
    landing_soon_minutes: int = Field(
        default=20,
        ge=5,
        le=120,
        description="Raise aircraft.tracked_landing_soon this long before the estimate.",
    )
    keep_landed_minutes: int = Field(
        default=45, ge=5, le=720, description="Keep a landed flight's summary this long."
    )
    show_routes: bool = Field(
        default=False,
        description="Look up departure and destination at adsbdb.com (free; schedules, "
        "may be out of date; kept in memory only).",
    )
    online_poll_seconds: int = Field(
        default=240,
        ge=15,
        le=3600,
        description="adsb.lol: seconds between requests. Without an adsb_lol_api_key "
        "credential at least 180 (500 requests a day per address).",
    )
    notify: bool = Field(
        default=False,
        description="Raise an aircraft.overhead event (see Automation) when an aircraft "
        "comes within the notify radius.",
    )
    notify_radius: float = Field(
        default=3, ge=0.5, le=50, description="Kilometres, or nautical miles with imperial units."
    )
    notify_movements: bool = Field(
        default=False,
        description="Raise aircraft.landing and aircraft.takeoff events for aircraft on final "
        "approach to, or just departed from, a nearby airport.",
    )
    units: Units | None = Field(default=None, description="Empty follows Settings.")

    @field_validator("receiver_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        value = (value or "").strip() or None
        if value is not None:
            parts = urlsplit(value)
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                raise ValueError("give an http:// or https:// address")
        return value


def _sighting_json(s: Sighting, units: Units) -> dict[str, Any]:
    a = s.aircraft
    route = s.route
    words = status(s, units)
    return {
        "hex": a.hex,
        "callsign": a.callsign,
        "registration": a.registration,
        "type": a.type_code,
        "type_name": type_name(a.type_code),
        "airline": s.airline,
        "category": a.category,
        "silhouette": silhouette_for(a).value,
        "accent": "#{:02x}{:02x}{:02x}".format(*accent(s)),
        "military": a.military,
        "emergency": a.emergency,
        "squawk": a.squawk,
        "latitude": a.latitude,
        "longitude": a.longitude,
        "altitude_ft": a.altitude_ft,
        "altitude": altitude_text(a.altitude_ft, units),
        "on_ground": a.on_ground,
        "ground_speed_kt": a.ground_speed_kt,
        "track_deg": a.track_deg,
        "vertical_rate_fpm": a.vertical_rate_fpm,
        "position_age_s": a.seen_s,
        "distance_km": round(s.distance_km, 2),
        "distance": distance_text(s.distance_km, units),
        "bearing_deg": round(s.bearing, 1),
        "status": SEPARATOR.join(t for t in (words.phase, words.route, words.where) if t),
        "route": None
        if route is None
        else {
            "from": route.origin.code,
            "from_name": route.origin.name,
            "to": route.destination.code,
            "to_name": route.destination.name,
            "progress": None if s.progress is None else round(s.progress, 3),
        },
    }


class AircraftApp(AppPlugin[AircraftConfig]):
    manifest = AppManifest(
        id="aircraft",
        name="Aircraft overhead",
        description="The aircraft flying near you: airline, route, type and what it is doing. "
        "Online by default (no hardware needed) or from your own receiver.",
        icon="plane",
        icon_art=(
            "...#...",
            "..###..",
            "..###..",
            "#######",
            "...#...",
            "..###..",
            ".......",
        ),
        category=AppCategory.AVIATION,
        version="2.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=1.0,
        refresh_interval=5.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(
            AdsbLolTraffic.id,
            ReceiverTraffic.id,
            OpenSkyTraffic.id,
            AdsbExchangeTraffic.id,
            AviationWeatherReports.id,
        ),
        attribution="Aircraft: adsb.lol (ODbL) by default; routes, if on: adsbdb.com",
        attribution_url=ADSB_LOL_ATTRIBUTION_URL,
    )
    Config = AircraftConfig

    def __init__(self, config: AircraftConfig) -> None:
        super().__init__(config)
        self._ctx: AppContext | None = None
        self._sub: DataSubscription[Traffic] | None = None
        self._weather: DataSubscription[StationReports] | None = None
        self._problem: tuple[str, list[str]] | None = None
        self._latlon: tuple[float, float] | None = None
        self._fields: tuple[AirportInfo, ...] = ()
        self._units: Units = config.units or "metric"
        self._now: datetime | None = None
        self._last_seen: tuple[str, datetime] | None = None
        self._notified: dict[str, datetime] = {}
        self._flaps = FlapBoard()
        self._tracks = TrackSet(
            list(config.tracked),
            keep_landed=timedelta(minutes=config.keep_landed_minutes),
            landing_soon=timedelta(minutes=config.landing_soon_minutes),
        )
        self._step = 0
        self._keyless = True
        """Pages stepped by touch or buttons (``on_input``), added to the timed page."""

    # -- lifecycle ---------------------------------------------------------------------

    def _provider(self, ctx: AppContext, lat: float, lon: float) -> TrafficProvider | None:
        c = self.config
        radius_nm = to_km(c.radius, self._units) / KM_PER_NM
        routes = c.show_routes
        if c.source == "receiver":
            if c.receiver_url is None:
                self._problem = (
                    "SET RECEIVER",
                    ["ITS AIRCRAFT.JSON URL", "IN THIS APP'S SETTINGS"],
                )
                return None
            return ReceiverTraffic(c.receiver_url, lat, lon, radius_nm, routes=routes)
        if c.source == "opensky":
            return OpenSkyTraffic(
                lat,
                lon,
                radius_nm,
                client_id=ctx.secret(SECRET_OPENSKY_ID),
                client_secret=ctx.secret(SECRET_OPENSKY_SECRET),
                routes=routes,
            )
        if c.source == "adsbexchange-paid":
            key = ctx.secret(SECRET_ADSBX)
            if key is None and not ctx.is_simulated(AdsbExchangeTraffic.id):
                self._problem = ("ADD API KEY", ["ADSBEXCHANGE_API_KEY", "SETTINGS > CREDENTIALS"])
                return None
            return AdsbExchangeTraffic(lat, lon, radius_nm, api_key=key, routes=routes)
        return AdsbLolTraffic(
            lat,
            lon,
            radius_nm,
            api_key=ctx.secret(SECRET_ADSB_LOL),
            poll=timedelta(seconds=c.online_poll_seconds),
            routes=routes,
        )

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._problem = None
        self._units = self.config.units or ctx.preferences.units
        self._keyless = ctx.secret(SECRET_ADSB_LOL) is None
        if self.config.tracked:
            self._tracks.start(
                ctx,
                api_key=ctx.secret(SECRET_ADSB_LOL),
                poll=timedelta(minutes=self.config.track_poll_minutes),
                routes=self.config.show_routes,
            )
        location = ctx.preferences.location
        if location is None:
            self._problem = ("SET LOCATION", ["IN THE WEB UI", "UNDER SETTINGS"])
            return
        lat, lon = location.latitude, location.longitude
        self._latlon = (lat, lon)
        provider = self._provider(ctx, lat, lon)
        if provider is not None:
            self._sub = ctx.subscribe(provider)
        if self.config.notify_movements:
            self._fields = fields_near(lat, lon, to_km(self.config.radius, self._units))
        if self.config.idle == "nearest_airport_metar":
            near = airports_near(lat, lon, METAR_WITHIN_KM)[:METAR_STATIONS]
            if near:
                stations = [a.icao for a in near]
                self._weather = ctx.subscribe(AviationWeatherReports(stations, with_taf=False))

    async def stop(self) -> None:
        for sub in (self._sub, self._weather):
            if sub is not None:
                sub.close()
        self._sub = self._weather = None
        self._tracks.stop()
        self._ctx = None

    def health(self) -> HealthStatus:
        if self._problem is not None:
            return HealthStatus.degraded(" ".join([self._problem[0], *self._problem[1]]).lower())
        if self._tracks.tracks and self._keyless and self.config.source == "online":
            per_day = daily_requests(
                len(self._tracks.tracks),
                timedelta(minutes=self.config.track_poll_minutes),
                timedelta(seconds=self.config.online_poll_seconds),
            )
            if per_day > DAILY_QUOTA:
                return HealthStatus.degraded(
                    f"about {per_day} adsb.lol requests a day, over the {DAILY_QUOTA} free "
                    "quota: add an adsb_lol_api_key or poll less often"
                )
        return HealthStatus.ok()

    # -- data --------------------------------------------------------------------------

    def _filters(self) -> Filters:
        c, units = self.config, self._units
        return Filters(
            radius_km=to_km(c.radius, units),
            min_altitude_ft=to_feet(c.min_altitude, units),
            max_altitude_ft=to_feet(c.max_altitude, units),
            hide_ground=c.hide_ground,
            max_seen_s=c.max_seen_seconds,
        )

    def _traffic(self, now: datetime) -> tuple[Traffic, Snapshot[Traffic]] | None:
        snapshot = self._sub.snapshot if self._sub is not None else None
        if snapshot is None:
            return None
        traffic = snapshot.value
        if snapshot.simulated:  # simulated aircraft fly straight lines: keep them moving
            traffic = traffic.advanced((now - snapshot.fetched_at).total_seconds())
        return traffic, snapshot

    def _sky(self, now: datetime) -> tuple[Sky, Snapshot[Traffic]] | None:
        found = self._traffic(now)
        if found is None or self._latlon is None:
            return None
        return sky(found[0], *self._latlon, self._filters()), found[1]

    def _metar(self) -> Metar | None:
        snapshot = self._weather.snapshot if self._weather is not None else None
        if snapshot is None:
            return None
        stations = self._weather.key.params[0] if self._weather else ""
        for station in str(stations).split(","):
            if (report := snapshot.value.metar(station)) is not None:
                return report
        return None

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        self._units = self.config.units or ctx.preferences.units
        self._tracks.update(ctx.now, ctx.preferences, self._emit_tracked)
        seen = self._sky(ctx.now)
        if seen is None:
            return
        view, snapshot = seen
        if snapshot.simulated or snapshot.is_stale(ctx.now):
            return  # never announce or remember example or stale positions
        if view.in_range:
            self._last_seen = (view.in_range[0].label, ctx.now)
        if self.config.notify:
            self._announce(view, ctx.now)
        if self._fields:
            self._announce_movements(ctx.now)

    def _emit_tracked(self, kind: str, key: str, title: str, detail: str) -> None:
        self._emit_once(key, self._now or datetime.now(UTC), kind=kind, title=title, detail=detail)

    def _emit_once(self, key: str, now: datetime, *, kind: str, title: str, detail: str) -> None:
        if key not in self._notified and self._ctx is not None:
            self._ctx.emit_event(kind, title[:48], detail=detail[:96], dedupe_key=key[:80])
        self._notified[key] = now

    def _announce(self, view: Sky, now: datetime) -> None:
        """Raise ``aircraft.overhead`` once per aircraft entering the notify radius."""
        notify_km = to_km(self.config.notify_radius, self._units)
        for s in view.in_range:
            if s.distance_km > notify_km:
                break
            detail = [
                s.airline,
                s.aircraft.type_code,
                altitude_text(s.aircraft.altitude_ft, self._units),
                f"{distance_text(s.distance_km, self._units)} {compass_point(s.bearing)}",
            ]
            key = f"aircraft:{s.aircraft.hex}"
            text = " ".join(p for p in detail if p)
            self._emit_once(
                key, now, kind="aircraft.overhead", title=f"{s.label} OVERHEAD", detail=text
            )
        self._expire(now)

    def _announce_movements(self, now: datetime) -> None:
        found = self._traffic(now)
        if found is None:
            return
        for event in movements(found[0], self._fields, self._units):
            self._emit_once(event.key, now, kind=event.kind, title=event.title, detail=event.detail)
        self._expire(now)

    def _expire(self, now: datetime) -> None:
        for key, last in list(self._notified.items()):
            if now - last > REARM:
                del self._notified[key]

    def state(self) -> dict[str, Any]:
        seen = self._sky(self._now) if self._now is not None else None
        snapshot = seen[1] if seen else None
        units = self._units
        attribution = [ATTRIBUTIONS[self.config.source]]
        if self.config.show_routes:
            attribution.append(ADSBDB_ATTRIBUTION)
        metar = self._metar()
        if metar is not None:
            attribution.append(AWC_ATTRIBUTION)
        last = self._last_seen
        shown = min(self.config.max_aircraft, len(seen[0].in_range)) if seen else 0
        return {
            "source": self.config.source,
            "layout": self.config.layout,
            "idle": self.config.idle,
            "units": units,
            "radius": radius_text(self.config.radius, units),
            "problem": None if self._problem is None else self._problem[0],
            "aircraft": [_sighting_json(s, units) for s in seen[0].in_range] if seen else [],
            "shown_count": shown,
            "overflow_count": len(seen[0].in_range) - shown if seen else 0,
            "beyond_count": len(seen[0].beyond) if seen else 0,
            "last_seen": None if last is None else {"label": last[0], "at": last[1].isoformat()},
            "metar_station": metar.station if metar else None,
            "observed_at": snapshot.value.observed_at.isoformat()
            if snapshot and snapshot.value.observed_at
            else None,
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot else None,
            "simulated": snapshot.simulated if snapshot else False,
            "attribution": attribution,
        }

    # -- pixels ------------------------------------------------------------------------

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:  # noqa: PLR0911
        self._units = self.config.units or ctx.preferences.units
        if tracks := self._shown_tracks(ctx):
            self._render_tracked(canvas, ctx, tracks)
            return
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        if self._problem is not None:
            body = draw_frame(canvas, ctx, title="AIRCRAFT", rule=CAUTION)
            draw_notice(canvas, body, self._problem[0], self._problem[1])
            return
        data = Freshness.of(self._sub, ctx.now)
        seen = self._sky(ctx.now)
        radius = radius_text(self.config.radius, self._units)
        if seen is None or data.state is DataState.STALE:
            # Never a frozen card: old positions are worse than none.
            body = draw_frame(canvas, ctx, title="AIRCRAFT", context=radius, data=data)
            if not draw_data_notice(canvas, body, data) and data.age is not None:
                detail = [f"LAST UPDATE {format_age(data.age)} AGO"]
                if data.error:
                    detail.append(data.failure_label.upper())
                draw_notice(canvas, body, "NO FRESH DATA", detail, color=CAUTION)
            return
        view, _ = seen
        shown = view.in_range[: self.config.max_aircraft]
        if self.config.view == "radar":
            self._draw_matrix_radar(canvas, ctx, view, data, radius)
            return
        if not shown:
            self._draw_idle(canvas, ctx, view, data, radius)
            return
        pages: list[int | None] = list(range(len(shown)))
        if self.config.show_table and len(shown) > 1:
            pages.append(None)
        page = pages[
            (page_index(ctx.now, self.config.dwell_seconds, len(pages)) + self._step) % len(pages)
        ]
        if page is None:
            self._draw_table(canvas, ctx, view, data)
            return
        if self.config.view == "route" and shown[page].route is not None:
            self._draw_matrix_route(canvas, ctx, shown[page], data, radius)
        else:
            self._draw_card(canvas, ctx, view, shown=shown, page=page, data=data)

    def _draw_matrix_route(
        self, canvas: Canvas, ctx: RenderContext, s: Sighting, data: Freshness, radius: str
    ) -> None:
        body = draw_frame(
            canvas,
            ctx,
            title=s.label,
            context=radius,
            rule=accent(s, by_airline=False),
            data=data,
            footer=status(s, self._units).where,
        )
        aircraft_route.draw_matrix(canvas, body, s)

    def _draw_matrix_radar(
        self, canvas: Canvas, ctx: RenderContext, view: Sky, data: Freshness, radius: str
    ) -> None:
        nearest = view.in_range[0] if view.in_range else None
        footer = (
            f"NEAREST {nearest.label} {distance_text(nearest.distance_km, self._units)}"
            if nearest is not None
            else f"WATCHING {radius}"
        )
        body = draw_frame(
            canvas,
            ctx,
            title="RADAR",
            context=f"{len(view.in_range)} IN {radius}",
            footer=footer,
            data=data,
        )
        km = to_km(self.config.radius, self._units)
        aircraft_radar.draw_matrix(canvas, body, view, km, self._units)

    # -- other displays ----------------------------------------------------------------

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """The ``view`` for e-paper and colour screens (``aircraft_views``)."""
        style = style_for(ctx)
        paper = ctx.profile is RenderProfile.EINK
        radius = radius_text(self.config.radius, self._units)
        if self._problem is not None:
            body = draw_page(canvas, ctx, style, title="Aircraft")
            draw_page_notice(
                canvas,
                style,
                body,
                plain(self._problem[0]),
                [plain(d) for d in self._problem[1]],
            )
            return
        data = Freshness.of(self._sub, ctx.now)
        # Paper changes at most once a minute: positions as of the minute, not the second.
        at = ctx.now.replace(second=0, microsecond=0) if paper else ctx.now
        seen = self._sky(at)
        snapshot = self._sub.snapshot if self._sub is not None else None
        if seen is None or data.state is DataState.STALE or self._latlon is None:
            body = draw_page(
                canvas,
                ctx,
                style,
                title="Aircraft",
                context=f"within {radius_text(self.config.radius, self._units, spaced=True)}",
                data=data,
                updated=snapshot.fetched_at if snapshot else None,
            )
            if not draw_page_data_notice(canvas, style, body, data) and data.age is not None:
                detail = [f"Last update {format_age(data.age).lower()} ago"]
                draw_page_notice(canvas, style, body, "No fresh data", detail, tone=style.caution)
            return
        view, snapshot = seen
        shown = view.in_range[: self.config.max_aircraft]
        index = 0
        if shown and not paper:
            index = (page_index(ctx.now, self.config.dwell_seconds, len(shown)) + self._step) % len(
                shown
            )
        last = self._last_seen
        scene = Scene(
            ctx=ctx,
            style=style,
            sky=view,
            shown=shown,
            index=index,
            units=self._units,
            radius_km=to_km(self.config.radius, self._units),
            radius=radius,
            data=data,
            fetched_at=snapshot.fetched_at,
            source=ATTRIBUTIONS[self.config.source].split(" (")[0],
            home=self._latlon,
            last_seen="None seen yet"
            if last is None
            else f"Last seen {last[0]}, {format_age(ctx.now - last[1]).lower()} ago",
            metar=self._metar(),
        )
        if aircraft_views.draw(canvas, scene, self.config.view, self._flaps):
            ctx.request_render()

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """Paper: the next minute (positions are taken per minute and numbers rounded, so
        unchanged content gives the same frame); the track page every five minutes."""
        if ctx.profile is not RenderProfile.EINK:
            return None
        if self._shown_tracks(ctx):
            return paper_boundary(ctx.now, 5)
        return paper_minute(ctx.now)

    # -- tracked flights -----------------------------------------------------------------

    def _shown_tracks(self, ctx: RenderContext) -> list[tuple[Track, Status]]:
        """Expired landings fall back to the ordinary aircraft or idle view."""
        if not self._tracks.tracks:
            return []
        if self.config.view != "track":
            if self.config.idle != "tracked" or self._problem is not None:
                return []
            seen = self._sky(ctx.now)
            if seen is None or seen[0].in_range:
                return []
        return self._tracks.statuses(ctx.now, ctx.preferences)

    def _render_tracked(
        self, canvas: Canvas, ctx: RenderContext, shown: list[tuple[Track, Status]]
    ) -> None:
        if ctx.profile is RenderProfile.EINK:
            index = page_index(ctx.now, 300, len(shown)) if self.config.rotate_tracked_paper else 0
        else:
            index = (page_index(ctx.now, self.config.dwell_seconds, len(shown)) + self._step) % len(
                shown
            )
        track, st = shown[index]
        data = Freshness.of(track.sub, ctx.now)
        snap = track.sub.snapshot
        if ctx.profile is RenderProfile.MATRIX:
            context = f"{index + 1}/{len(shown)}" if len(shown) > 1 else ""
            body = draw_frame(canvas, ctx, title="TRACKING", context=context, data=data)
            track_view.draw_matrix(canvas, body, st, ctx.now)
            return
        style = style_for(ctx)
        track_view.draw(
            canvas,
            style,
            ctx,
            st,
            data,
            units=self._units,
            fetched_at=snap.fetched_at if snap else None,
        )
        apply_burn_in_shift(canvas, ctx)

    def on_input(self, event: InputEvent) -> bool:
        """Next and previous step through the aircraft in range on touch screens."""
        if event.action in {"next", "previous"}:
            self._step += 1 if event.action == "next" else -1
            return True
        return False

    def _draw_card(
        self,
        canvas: Canvas,
        ctx: RenderContext,
        view: Sky,
        *,
        shown: tuple[Sighting, ...],
        page: int,
        data: Freshness,
    ) -> None:
        s = shown[page]
        units = self._units
        layout = frame_layout(canvas.width, canvas.height)
        layout_name = self.config.layout
        emergency = s.aircraft.emergency
        extra = len(view.in_range) - len(shown)
        context = f"{page + 1}/{len(shown)}" if len(shown) > 1 else ""
        context = f"{context} +{extra}".strip() if extra else context
        radius = radius_text(self.config.radius, units)
        words = status(s, units)
        if emergency:
            footer = f"SQUAWK {s.aircraft.squawk or MISSING} {emergency.upper()}"
        elif layout_name == "friendly" and layout.footer is not None:
            room = layout.footer.width - (SIM_TAG_WIDTH if data.simulated else 0)
            footer = words.line(load_font("4x6"), room, route_shown=s.route is not None)
        elif layout_name == "technical" and s.route is not None:
            footer = (
                f"{s.route.origin.code}-{s.route.destination.code}  {s.aircraft.registration or ''}"
            )
        else:
            footer = f"{SOURCE_LABELS[self.config.source]}  {len(view.in_range)} IN {radius}"
        classic = layout_name == "classic"
        title, context = "AIRCRAFT", context or radius
        if layout.compact and layout_name == "friendly":
            title = cards.identity(s)  # who it is; only the overflow count fits beside it
            context = f"+{extra}" if extra else ""
        body = draw_frame(
            canvas,
            ctx,
            title="EMERGENCY" if emergency else title,
            context=context,
            rule=accent(s, by_airline=False),
            footer=footer,
            footer_color=ALERT if emergency else (TEXT if layout_name == "friendly" else LABEL),
            data=data,
            title_color=ALERT if emergency else TEXT,
        )
        full, compact = CARDS[layout_name]
        if layout.compact:
            compact(canvas, body, s, units)
            if layout_name == "friendly":
                tiny = load_font("4x6")
                line = words.line(tiny, body.width, route_shown=s.route is not None)
                canvas.text(body.x, body.bottom - 8, line, tiny, LABEL)
        else:
            full(canvas, body, s, units)
        if not classic:
            cards.progress_edge(canvas, s)

    def _draw_table(self, canvas: Canvas, ctx: RenderContext, view: Sky, data: Freshness) -> None:
        units = self._units
        compact = frame_layout(canvas.width, canvas.height).compact
        nearest = view.in_range[: 3 if compact else TABLE_ROWS]
        alt_unit = "FT" if units == "imperial" else "M"
        dist_unit = distance_text(0, units)[-2:]
        radius = radius_text(self.config.radius, units)
        body = draw_frame(
            canvas,
            ctx,
            title="NEAREST",
            context=f"DIST {dist_unit}"
            if compact
            else f"ALT {alt_unit}  {len(view.in_range)} IN {radius}",
            footer=f"{SOURCE_LABELS[self.config.source]}  DIST {dist_unit}",
            data=data,
        )
        rows: list[list[str | None]] = []
        for s in nearest:
            a = s.aircraft
            alt = "GND" if a.on_ground else altitude_text(a.altitude_ft, units, unit=False)
            dist = distance_text(s.distance_km, units)[:-2]
            point = compass_point(s.bearing)
            rows.append([s.label, dist, point] if compact else [s.label, alt, dist, point])
        if compact:  # no room for altitude: callsigns are never cut short
            columns = [Column(28), Column(14, Align.RIGHT), Column(0, Align.RIGHT)]
        else:
            columns = [Column(34), Column(28, Align.RIGHT), Column(24, Align.RIGHT)]
            columns.append(Column(0, Align.RIGHT))
        height = 8 if compact else 9
        font = load_font("4x6")
        draw_table(canvas, body, columns, rows, font=font, row_height=height, gap=3)
        if compact:
            return
        for i, s in enumerate(nearest):  # a bearing arrow before the compass point
            canvas.blit(arrow(octant(s.bearing)), body.right - 18, body.y + i * height + 1, LABEL)

    def _draw_idle(
        self, canvas: Canvas, ctx: RenderContext, view: Sky, data: Freshness, radius: str
    ) -> None:
        compact = frame_layout(canvas.width, canvas.height).compact
        clear = idle.Clear(radius, to_km(self.config.radius, self._units), self._last_seen, ctx.now)
        metar = self._metar() if self.config.idle == "nearest_airport_metar" else None
        title, context, footer = (
            "AIRCRAFT",
            radius,
            f"{SOURCE_LABELS[self.config.source]}  WATCHING {radius}",
        )
        if metar is not None:
            title, context = f"{metar.station} METAR", f"{metar.observed:%H%M}Z"
            footer = f"NO AIRCRAFT IN {radius}"
        body = draw_frame(
            canvas, ctx, title=title, context=context, rule=FAINT, footer=footer, data=data
        )
        if metar is not None:
            idle.metar(canvas, body, metar, self._units, compact=compact)
        elif self.config.idle == "clock":
            local = ctx.preferences.localize(ctx.now)
            idle.clock(canvas, body, clear, local, ctx.preferences.hour_format, compact=compact)
        else:
            idle.summary(canvas, body, view, clear, compact=compact)


PLUGIN = AircraftApp
