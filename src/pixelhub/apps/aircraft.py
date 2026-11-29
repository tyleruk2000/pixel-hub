"""Aircraft overhead: the nearest aircraft around your location, one card each, a
"nearest" table, and a useful idle screen when the sky is clear.

Works out of the box with no hardware: the default source is adsb.lol over the
internet. A local readsb/dump1090/tar1090 receiver works offline; OpenSky (free
account) and ADS-B Exchange (paid) are optional. Routes, if switched on, come from
adsbdb.com and are shown only when they fit the aircraft's position.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps.aircraft_art import arrow, silhouette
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
from pixelhub.providers.geo import KM_PER_NM, compass_point, octant
from pixelhub.providers.opensky import OPENSKY_ATTRIBUTION, OpenSkyTraffic
from pixelhub.sdk import (
    RGB,
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    Column,
    DataSubscription,
    Freshness,
    HealthStatus,
    Rect,
    RenderContext,
    Snapshot,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    format_age,
    frame_layout,
    load_font,
)
from pixelhub.sdk.screen import ALERT, CAUTION, FAINT, GOOD, LABEL, TEXT, fit_text
from pixelhub.sdk.widgets import MISSING, draw_progress, draw_table, page_index

Source = Literal["online", "receiver", "opensky", "adsbexchange-paid"]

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
ICON: RGB = (110, 185, 255)
"""Civil aircraft. Military is amber, emergencies red, ground traffic grey."""
REARM = timedelta(minutes=10)
"""An aircraft must stay out of the notify radius this long to be announced again."""
TABLE_ROWS = 5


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
    max_aircraft: int = Field(
        default=5, ge=1, le=10, description="How many of the nearest aircraft take turns."
    )
    dwell_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page.")
    show_table: bool = Field(default=True, description="A 'nearest' list after the cards.")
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


def _icon_color(s: Sighting) -> RGB:
    a = s.aircraft
    if a.emergency:
        return ALERT
    if a.on_ground:
        return LABEL
    return CAUTION if a.military else ICON


def _climb(rate: int | None) -> tuple[str, RGB] | None:
    if rate is None or abs(rate) < 200:  # noqa: PLR2004 - level flight
        return None
    return ("↑", GOOD) if rate > 0 else ("↓", CAUTION)


def _sighting_json(s: Sighting, units: Units) -> dict[str, Any]:
    a = s.aircraft
    route = s.route
    return {
        "hex": a.hex,
        "callsign": a.callsign,
        "registration": a.registration,
        "type": a.type_code,
        "airline": s.airline,
        "category": a.category,
        "silhouette": silhouette_for(a).value,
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
        "distance_km": round(s.distance_km, 2),
        "distance": distance_text(s.distance_km, units),
        "bearing_deg": round(s.bearing, 1),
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
        description="The aircraft flying near you: callsign, airline, type, altitude, speed "
        "and direction. Online by default (no hardware needed) or from your own receiver.",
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
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=1.0,
        refresh_interval=5.0,
        required_providers=(
            AdsbLolTraffic.id,
            ReceiverTraffic.id,
            OpenSkyTraffic.id,
            AdsbExchangeTraffic.id,
        ),
        attribution="Aircraft: adsb.lol (ODbL) by default; routes, if on: adsbdb.com",
        attribution_url=ADSB_LOL_ATTRIBUTION_URL,
    )
    Config = AircraftConfig

    def __init__(self, config: AircraftConfig) -> None:
        super().__init__(config)
        self._ctx: AppContext | None = None
        self._sub: DataSubscription[Traffic] | None = None
        self._problem: tuple[str, list[str]] | None = None
        self._latlon: tuple[float, float] | None = None
        self._units: Units = config.units or "metric"
        self._now: datetime | None = None
        self._last_seen: tuple[str, datetime] | None = None
        self._notified: dict[str, datetime] = {}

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
            if key is None:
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
        self._units = self.config.units or ctx.preferences.units
        location = ctx.preferences.location
        if location is None:
            self._problem = ("SET LOCATION", ["IN THE WEB UI", "UNDER SETTINGS"])
            return
        self._latlon = (location.latitude, location.longitude)
        provider = self._provider(ctx, location.latitude, location.longitude)
        if provider is not None:
            self._sub = ctx.subscribe(provider)

    async def stop(self) -> None:
        if self._sub is not None:
            self._sub.close()
            self._sub = None
        self._ctx = None

    def health(self) -> HealthStatus:
        if self._problem is not None:
            return HealthStatus.degraded(" ".join([self._problem[0], *self._problem[1]]).lower())
        return HealthStatus.ok()

    # -- data --------------------------------------------------------------------------

    def _filters(self) -> Filters:
        c, units = self.config, self._units
        return Filters(
            radius_km=to_km(c.radius, units),
            min_altitude_ft=to_feet(c.min_altitude, units),
            max_altitude_ft=to_feet(c.max_altitude, units),
            hide_ground=c.hide_ground,
        )

    def _sky(self, now: datetime) -> tuple[Sky, Snapshot[Traffic]] | None:
        snapshot = self._sub.snapshot if self._sub is not None else None
        if snapshot is None or self._latlon is None:
            return None
        traffic = snapshot.value
        if snapshot.simulated:  # simulated aircraft fly straight lines: keep them moving
            traffic = traffic.advanced((now - snapshot.fetched_at).total_seconds())
        return sky(traffic, *self._latlon, self._filters()), snapshot

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        self._units = self.config.units or ctx.preferences.units
        seen = self._sky(ctx.now)
        if seen is None:
            return
        view, _ = seen
        if view.in_range:
            self._last_seen = (view.in_range[0].label, ctx.now)
        if self.config.notify:
            self._announce(view, ctx.now)

    def _announce(self, view: Sky, now: datetime) -> None:
        """Raise ``aircraft.overhead`` once per aircraft entering the notify radius."""
        notify_km = to_km(self.config.notify_radius, self._units)
        for s in view.in_range:
            if s.distance_km > notify_km:
                break
            hex_id = s.aircraft.hex
            if hex_id not in self._notified and self._ctx is not None:
                self._ctx.emit_event(
                    "aircraft.overhead",
                    f"{s.label} OVERHEAD"[:48],
                    detail=self._detail(s)[:96],
                    dedupe_key=f"aircraft:{hex_id}",
                )
            self._notified[hex_id] = now
        for hex_id, last in list(self._notified.items()):
            if now - last > REARM:
                del self._notified[hex_id]

    def _detail(self, s: Sighting) -> str:
        a = s.aircraft
        parts = [
            s.airline,
            a.type_code,
            altitude_text(a.altitude_ft, self._units),
            f"{distance_text(s.distance_km, self._units)} {compass_point(s.bearing)}",
        ]
        return " ".join(p for p in parts if p)

    def state(self) -> dict[str, Any]:
        seen = self._sky(self._now) if self._now is not None else None
        snapshot = seen[1] if seen else None
        units = self._units
        attribution = [ATTRIBUTIONS[self.config.source]]
        if self.config.show_routes:
            attribution.append(ADSBDB_ATTRIBUTION)
        last = self._last_seen
        return {
            "source": self.config.source,
            "units": units,
            "radius": radius_text(self.config.radius, units),
            "problem": None if self._problem is None else self._problem[0],
            "aircraft": [_sighting_json(s, units) for s in seen[0].in_range] if seen else [],
            "beyond_count": len(seen[0].beyond) if seen else 0,
            "last_seen": None if last is None else {"label": last[0], "at": last[1].isoformat()},
            "observed_at": snapshot.value.observed_at.isoformat()
            if snapshot and snapshot.value.observed_at
            else None,
            "fetched_at": snapshot.fetched_at.isoformat() if snapshot else None,
            "simulated": snapshot.simulated if snapshot else False,
            "attribution": attribution,
        }

    # -- pixels ------------------------------------------------------------------------

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        self._units = self.config.units or ctx.preferences.units
        if self._problem is not None:
            body = draw_frame(canvas, ctx, title="AIRCRAFT", rule=CAUTION)
            draw_notice(canvas, body, self._problem[0], self._problem[1])
            return
        data = Freshness.of(self._sub, ctx.now)
        seen = self._sky(ctx.now)
        radius = radius_text(self.config.radius, self._units)
        if seen is None:
            body = draw_frame(canvas, ctx, title="AIRCRAFT", context=radius, data=data)
            draw_data_notice(canvas, body, data)
            return
        view, _ = seen
        shown = view.in_range[: self.config.max_aircraft]
        if not shown:
            self._draw_idle(canvas, ctx, view, data, radius)
            return
        pages: list[int | None] = list(range(len(shown)))
        if self.config.show_table and len(shown) > 1:
            pages.append(None)
        page = pages[page_index(ctx.now, self.config.dwell_seconds, len(pages))]
        if page is None:
            self._draw_table(canvas, ctx, view, data)
            return
        s = shown[page]
        emergency = s.aircraft.emergency
        footer = f"{SOURCE_LABELS[self.config.source]}  {len(view.in_range)} IN {radius}"
        if emergency:
            footer = f"SQUAWK {s.aircraft.squawk or MISSING} {emergency.upper()}"
        body = draw_frame(
            canvas,
            ctx,
            title="AIRCRAFT" if not emergency else "EMERGENCY",
            context=f"{page + 1}/{len(shown)}" if len(shown) > 1 else radius,
            rule=ALERT if emergency else CAUTION if s.aircraft.military else ICON,
            footer=footer,
            footer_color=ALERT if emergency else LABEL,
            data=data,
            title_color=ALERT if emergency else TEXT,
        )
        if frame_layout(canvas.width, canvas.height).compact:
            self._card_compact(canvas, body, s)
        else:
            self._card(canvas, body, s)

    def _card(self, canvas: Canvas, body: Rect, s: Sighting) -> None:
        a = s.aircraft
        units = self._units
        big, small, tiny = load_font("7x13B"), load_font("5x8"), load_font("4x6")
        heading = octant(a.track_deg) if a.track_deg is not None else 0
        canvas.blit(silhouette(silhouette_for(a), heading), body.x + 2, body.y + 2, _icon_color(s))
        x = body.x + 21
        # Distance and bearing, top right.
        canvas.text(
            body.right,
            body.y + 1,
            distance_text(s.distance_km, units),
            small,
            TEXT,
            align=Align.RIGHT,
        )
        point = compass_point(s.bearing)
        canvas.text(body.right, body.y + 11, point, tiny, LABEL, align=Align.RIGHT)
        canvas.blit(
            arrow(octant(s.bearing)), body.right - tiny.text_width(point) - 9, body.y + 10, LABEL
        )
        room = body.right - x - small.text_width("00.0KM") - 3
        canvas.text(x, body.y, fit_text(s.label, big, room), big, TEXT)
        airline = s.airline.upper() if s.airline else MISSING
        canvas.text(
            x,
            body.y + 13,
            fit_text(airline, tiny, body.right - x - 22),
            tiny,
            LABEL if s.airline else FAINT,
        )
        # Type and registration, route on the right.
        y = body.y + 21
        cx = body.x + 1
        cx += canvas.text(cx, y, a.type_code or MISSING, small, TEXT if a.type_code else FAINT) + 5
        if a.registration and a.registration != s.label:
            canvas.text(cx, y, a.registration, small, LABEL)
        if s.route is not None:
            route = f"{s.route.origin.code}-{s.route.destination.code}"
            canvas.text(body.right, y, route, small, TEXT, align=Align.RIGHT)
            draw_progress(canvas, Rect(body.x + 1, y + 10, body.width - 1, 1), s.progress, ICON)
        # Altitude (with climb/descent), ground speed, track.
        y = body.bottom - 8
        alt = "GND" if a.on_ground else altitude_text(a.altitude_ft, units)
        ax = body.x + 1 + canvas.text(body.x + 1, y, alt or MISSING, small, TEXT if alt else FAINT)
        if (climb := _climb(a.vertical_rate_fpm)) is not None:
            canvas.text(ax, y, climb[0], small, climb[1])
        speed = MISSING if a.ground_speed_kt is None else f"{round(a.ground_speed_kt)}KT"
        canvas.text(
            body.x + 72,
            y,
            speed,
            small,
            TEXT if a.ground_speed_kt is not None else FAINT,
            align=Align.CENTER,
        )
        track = MISSING if a.track_deg is None else f"{round(a.track_deg) % 360:03d}°"
        canvas.text(
            body.right,
            y,
            track,
            small,
            TEXT if a.track_deg is not None else FAINT,
            align=Align.RIGHT,
        )

    def _card_compact(self, canvas: Canvas, body: Rect, s: Sighting) -> None:
        a = s.aircraft
        units = self._units
        small, tiny = load_font("5x8"), load_font("4x6")
        heading = octant(a.track_deg) if a.track_deg is not None else 0
        canvas.blit(arrow(heading), body.x, body.y, _icon_color(s))
        canvas.text(body.x + 9, body.y, fit_text(s.label, small, body.width - 9), small, TEXT)
        dist = distance_text(s.distance_km, units)
        canvas.text(body.right, body.y + 9, dist, tiny, TEXT, align=Align.RIGHT)
        second = s.airline.upper() if s.airline else (a.type_code or MISSING)
        room = body.width - tiny.text_width(dist) - 3
        canvas.text(body.x, body.y + 9, fit_text(second, tiny, room), tiny, LABEL)
        y = body.y + 17
        alt = "GND" if a.on_ground else altitude_text(a.altitude_ft, units)
        ax = body.x + canvas.text(body.x, y, alt or MISSING, tiny, TEXT if alt else FAINT)
        if (climb := _climb(a.vertical_rate_fpm)) is not None:
            canvas.text(ax, y, climb[0], tiny, climb[1])
        speed = MISSING if a.ground_speed_kt is None else f"{round(a.ground_speed_kt)}KT"
        canvas.text(body.right, y, speed, tiny, TEXT, align=Align.RIGHT)

    def _draw_table(self, canvas: Canvas, ctx: RenderContext, view: Sky, data: Freshness) -> None:
        units = self._units
        compact = frame_layout(canvas.width, canvas.height).compact
        rows_shown = 3 if compact else TABLE_ROWS
        nearest = view.in_range[:rows_shown]
        alt_unit = "FT" if units == "imperial" else "M"
        body = draw_frame(
            canvas,
            ctx,
            title="NEAREST",
            context=f"ALT {alt_unit}"
            if compact
            else f"ALT {alt_unit}  {len(view.in_range)} IN "
            f"{radius_text(self.config.radius, units)}",
            footer=f"{SOURCE_LABELS[self.config.source]}  DIST {distance_text(0, units)[-2:]}",
            data=data,
        )
        font = load_font("4x6")
        rows: list[list[str | None]] = []
        for s in nearest:
            a = s.aircraft
            alt = "GND" if a.on_ground else altitude_text(a.altitude_ft, units, unit=False)
            dist = distance_text(s.distance_km, units)[:-2]
            rows.append([s.label, alt, dist, "" if compact else compass_point(s.bearing)])
        widths = [26, 18, 0] if compact else [34, 28, 24, 0]
        aligns = (
            [Align.LEFT, Align.RIGHT, Align.RIGHT]
            if compact
            else [Align.LEFT, Align.RIGHT, Align.RIGHT, Align.RIGHT]
        )
        columns = [Column(w, al) for w, al in zip(widths, aligns, strict=True)]
        height = 8 if compact else 9
        draw_table(
            canvas,
            body,
            columns,
            [r[: len(columns)] for r in rows],
            font=font,
            row_height=height,
            gap=3,
        )
        if compact:
            return
        for i, s in enumerate(nearest):  # a bearing arrow before the compass point
            canvas.blit(arrow(octant(s.bearing)), body.right - 18, body.y + i * height + 1, LABEL)

    def _draw_idle(
        self, canvas: Canvas, ctx: RenderContext, view: Sky, data: Freshness, radius: str
    ) -> None:
        compact = frame_layout(canvas.width, canvas.height).compact
        last = self._last_seen
        last_text = (
            f"LAST {last[0]} {format_age(ctx.now - last[1])} AGO" if last else "NONE SEEN YET"
        )
        body = draw_frame(
            canvas,
            ctx,
            title="AIRCRAFT",
            context=radius,
            rule=FAINT,
            footer=f"{SOURCE_LABELS[self.config.source]}  WATCHING {radius}",
            data=data,
        )
        beyond = f"{len(view.beyond)} FARTHER OUT" if view.beyond else "NONE FARTHER OUT"
        if compact:
            draw_notice(canvas, body, "SKY IS CLEAR", [f"NONE IN {radius}", last_text])
            return
        self._draw_scope(canvas, body, view)
        text = Rect(body.x + 48, body.y, body.width - 48, body.height)
        draw_notice(canvas, text, "SKY IS CLEAR", [f"NONE IN {radius}", beyond, last_text])

    def _draw_scope(self, canvas: Canvas, body: Rect, view: Sky) -> None:
        """A small radar: the watched radius ring, and dots for aircraft farther out."""
        cx, cy, outer = body.x + 22, body.y + body.height // 2, 21
        radius_km = to_km(self.config.radius, self._units)
        reach_km = max([radius_km * 3, *(s.distance_km for s in view.beyond)])
        inner = max(3, round(outer * radius_km / reach_km))
        _ring(canvas, (cx, cy), outer, FAINT, 10)
        _ring(canvas, (cx, cy), inner, ICON, 30 if inner < 8 else 15)  # noqa: PLR2004
        canvas.pixel(cx, cy, TEXT)
        for s in view.beyond:
            r = outer * min(1.0, s.distance_km / reach_km)
            x, y = _polar(cx, cy, r, s.bearing)
            canvas.pixel(x, y, CAUTION if s.aircraft.military else LABEL)


def _polar(cx: int, cy: int, r: float, bearing: float) -> tuple[int, int]:
    rad = math.radians(bearing)
    return cx + round(r * math.sin(rad)), cy - round(r * math.cos(rad))


def _ring(canvas: Canvas, centre: tuple[int, int], r: int, color: RGB, step: int) -> None:
    for degrees in range(0, 360, step):
        canvas.pixel(*_polar(*centre, r, degrees), color)


PLUGIN = AircraftApp
