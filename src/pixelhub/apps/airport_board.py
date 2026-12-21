"""Airport board: arrivals and departures at one airport, departures-board style.

Two tiers. **Live traffic** (default, free, no key): ADS-B positions around the
airport from adsb.lol (or your own receiver), classified as arriving, departing or
on the ground; times to touchdown are estimates (``EST``), never schedules.
**Scheduled board** (optional, needs an AeroDataBox API key; free plan 400 units a
month): times, flight numbers, origins/destinations, status, gate and terminal. With
both, an arrival whose callsign matches exactly one tracked aircraft shows ``FINAL``
or ``APPROACH`` from its live position.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pixelhub.apps import airport_hires as hires
from pixelhub.apps.airport_screens import (
    Kind,
    Row,
    Units,
    live_columns,
    live_row,
    schedule_columns,
    schedule_row,
    upcoming,
)
from pixelhub.apps.airport_traffic import Board, Movement, Phase, classify
from pixelhub.providers.adsb import (
    ADSB_LOL_ATTRIBUTION,
    ADSB_LOL_ATTRIBUTION_URL,
    MAX_RADIUS_NM,
    AdsbLolTraffic,
    ReceiverTraffic,
    Traffic,
    TrafficProvider,
)
from pixelhub.providers.adsb_routes import ADSBDB_ATTRIBUTION
from pixelhub.providers.aerodatabox import (
    ATTRIBUTION as AERODATABOX_ATTRIBUTION,
)
from pixelhub.providers.aerodatabox import (
    AeroDataBoxFids,
    Gateway,
    Schedule,
    ScheduledFlight,
    calls_per_day,
    units_per_month,
)
from pixelhub.providers.airline_codes import callsigns_for
from pixelhub.providers.airports import (
    AIRPORT_CODE,
    AirportInfo,
    airports_near,
    find_airport,
)
from pixelhub.providers.airports import SOURCE as AIRPORTS_SOURCE
from pixelhub.providers.geo import KM_PER_NM
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataSubscription,
    Freshness,
    HealthStatus,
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
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
    next_minute,
)
from pixelhub.sdk.screen import ACCENT, CAUTION, FAINT, GOOD
from pixelhub.sdk.widgets import draw_table, page_index

LiveSource = Literal["online", "receiver", "off"]
ScheduleSource = Literal["off", "aerodatabox-paid"]

SECRET_ADSB_LOL = "adsb_lol_api_key"  # noqa: S105 - a credential's name, not its value
SECRET_AERODATABOX = "aerodatabox_api_key"  # noqa: S105
SOURCE_LABELS: dict[LiveSource, str] = {"online": "ADSB.LOL", "receiver": "RECEIVER", "off": ""}
DEFAULT_GATE_FT = 10000
REARM = timedelta(minutes=30)
"""A watched flight is announced again only after this long off final."""
KEEP_DONE = timedelta(minutes=20)
"""Departed and landed flights stay on the scheduled board this long."""
ROW_HEIGHT, COMPACT_ROW_HEIGHT = 9, 8
FREE_REFRESH = timedelta(minutes=240)


def _schedule_help() -> str:
    rows = ", ".join(
        f"{m} min = {calls_per_day(timedelta(minutes=m)):.0f} calls/day "
        f"({units_per_month(timedelta(minutes=m))} units/month)"
        for m in (240, 60, 30, 15)
    )
    return (
        "Minutes between AeroDataBox requests (one request serves both directions; "
        f"2 API units each). {rows}. The free Basic plan has 400 units a month: keep 240 "
        "or more on it; shorter intervals need a paid plan."
    )


class AirportBoardConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    airport: str = Field(
        default="EGLL",
        description="ICAO (EGLL) or IATA (LHR) code of a large or medium airport.",
    )
    show: Literal["both", "arrivals", "departures"] = Field(
        default="both", description="Which boards take turns."
    )
    view: Literal["board", "runway"] = Field(
        default="board",
        description="E-paper and colour screens: board (arrivals and departures side by "
        "side, departures-hall style) or runway (the runway in use with the aircraft on "
        "final and climbing out, from live positions).",
    )
    live_source: LiveSource = Field(
        default="online",
        description="Live traffic from ADS-B positions. online: adsb.lol, free, no key "
        "(optional free adsb_lol_api_key credential). receiver: your own readsb/dump1090 "
        "aircraft.json. off: scheduled board only.",
    )
    receiver_url: str | None = Field(
        default=None,
        max_length=300,
        description="Local receiver only: its aircraft.json address, e.g. "
        "http://192.168.1.20/tar1090/data/aircraft.json",
    )
    radius: float = Field(
        default=60,
        ge=5,
        le=150,
        description="How far out to watch, in km (nautical miles with imperial units).",
    )
    max_altitude: int | None = Field(
        default=None,
        ge=1000,
        le=45000,
        description="Arrivals above this height over the field are ignored, in metres "
        "(feet with imperial units). Empty: 10,000 ft.",
    )
    show_routes: bool = Field(
        default=False,
        description="Look up origin and destination at adsbdb.com (free; schedules, may be "
        "out of date; kept in memory only).",
    )
    online_poll_seconds: int = Field(
        default=240,
        ge=15,
        le=3600,
        description="adsb.lol: seconds between requests (one request serves every page). "
        "Without an adsb_lol_api_key credential at least 180 (500 requests a day).",
    )
    schedule_source: ScheduleSource = Field(
        default="off",
        description="Scheduled board with times, flight numbers, status, gate and terminal. "
        "aerodatabox-paid REQUIRES AN AERODATABOX API KEY (credential aerodatabox_api_key; "
        "the free Basic plan allows about 6 refreshes a day, non-commercial, attribution).",
    )
    schedule_gateway: Gateway = Field(
        default="rapidapi",
        description="Where your AeroDataBox key is from: rapidapi (has the free Basic plan), "
        "apimarket, or direct (aerodatabox.com).",
    )
    schedule_refresh_minutes: int = Field(default=240, ge=15, le=1440, description=_schedule_help())
    watch: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Flight numbers or callsigns (BA117, BAW117): raise an airport.arrival "
        "event when one is on final.",
    )
    page_seconds: int = Field(default=10, ge=3, le=120, description="Seconds per page.")
    units: Units | None = Field(default=None, description="Empty follows Settings.")

    @field_validator("airport")
    @classmethod
    def _airport(cls, value: str) -> str:
        code = value.strip().upper()
        if not AIRPORT_CODE.fullmatch(code):
            raise ValueError("give a 4-letter ICAO or 3-letter IATA code")
        if find_airport(code) is None:
            raise ValueError(f"{code} is not in the airport table (large and medium airports)")
        return code

    @field_validator("receiver_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        value = (value or "").strip() or None
        if value is not None:
            parts = urlsplit(value)
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                raise ValueError("give an http:// or https:// address")
        return value

    @field_validator("watch", mode="before")
    @classmethod
    def _watch(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.split(",")
        if isinstance(value, list):
            return list(dict.fromkeys("".join(str(v).upper().split()) for v in value if v))
        return value


@dataclass(frozen=True, slots=True)
class Page:
    kind: Kind
    scheduled: bool
    sub: int
    of: int


def _live_provider(
    c: AirportBoardConfig, ctx: AppContext, field: AirportInfo, radius_nm: float
) -> TrafficProvider:
    if c.live_source == "receiver" and c.receiver_url is not None:
        provider: TrafficProvider = ReceiverTraffic(
            c.receiver_url, field.latitude, field.longitude, radius_nm, routes=c.show_routes
        )
    else:
        provider = AdsbLolTraffic(
            field.latitude,
            field.longitude,
            radius_nm,
            api_key=ctx.secret(SECRET_ADSB_LOL),
            poll=timedelta(seconds=c.online_poll_seconds),
            routes=c.show_routes,
        )
    # Ask for exactly the watched circle (the aircraft app asks for three times its
    # radius for a "farther out" count, which a board has no use for).
    provider.radius_nm = max(1, min(MAX_RADIUS_NM, round(radius_nm + 0.5)))
    return provider


def _key_rejected(error: str | None) -> bool:
    return bool(error) and str(error).startswith(("HTTP 401", "HTTP 403"))


class AirportBoardApp(AppPlugin[AirportBoardConfig]):
    manifest = AppManifest(
        id="airport_board",
        name="Airport board",
        description="Arrivals and departures at an airport. Live traffic from ADS-B (free, "
        "no key, times are estimates) or, optionally, the scheduled board with gates and "
        "status from AeroDataBox (requires an API key; free plan available).",
        icon="plane",
        icon_art=(
            "#######",
            ".......",
            "##.###.",
            ".......",
            "##.###.",
            ".......",
            "##.###.",
        ),
        category=AppCategory.AVIATION,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=1.0,
        refresh_interval=10.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd"),
        required_providers=(AdsbLolTraffic.id, ReceiverTraffic.id, AeroDataBoxFids.id),
        attribution="Live traffic: adsb.lol (ODbL); schedules, if on: AeroDataBox; airports: "
        "OurAirports",
        attribution_url=ADSB_LOL_ATTRIBUTION_URL,
    )
    Config = AirportBoardConfig

    def __init__(self, config: AirportBoardConfig) -> None:
        super().__init__(config)
        found = find_airport(config.airport)
        if found is None:  # the validator guarantees it; keep mypy honest
            raise ValueError(config.airport)
        self.field: AirportInfo = found
        self._ctx: AppContext | None = None
        self._live: DataSubscription[Traffic] | None = None
        self._schedule: DataSubscription[Schedule] | None = None
        self._problem: tuple[str, list[str]] | None = None
        self._units: Units = config.units or "metric"
        self._neighbours: tuple[AirportInfo, ...] = ()
        self._now: datetime | None = None
        self._last: tuple[str, str, datetime] | None = None
        self._announced: dict[str, datetime] = {}
        self._watched = {cs for flight in config.watch for cs in callsigns_for(flight)}

    # -- lifecycle ---------------------------------------------------------------------

    @property
    def radius_km(self) -> float:
        r = self.config.radius
        return r * KM_PER_NM if self._units == "imperial" else r

    @property
    def gate_ft(self) -> int:
        alt = self.config.max_altitude
        if alt is None:
            return DEFAULT_GATE_FT
        return alt if self._units == "imperial" else round(alt * 3.28084)

    @property
    def scheduled(self) -> bool:
        return self.config.schedule_source != "off"

    async def start(self, ctx: AppContext) -> None:
        c = self.config
        self._ctx = ctx
        self._problem = None
        self._units = c.units or ctx.preferences.units
        self._neighbours = airports_near(
            self.field.latitude, self.field.longitude, self.radius_km + 30
        )
        if c.live_source == "receiver" and c.receiver_url is None:
            self._problem = ("SET RECEIVER", ["ITS AIRCRAFT.JSON URL", "IN THIS APP'S SETTINGS"])
            return
        if self.scheduled:
            key = ctx.secret(SECRET_AERODATABOX)
            if key is None and not ctx.is_simulated(AeroDataBoxFids.id):
                self._problem = ("NO API KEY", ["AERODATABOX_API_KEY", "SETTINGS > CREDENTIALS"])
            else:
                self._schedule = ctx.subscribe(
                    AeroDataBoxFids(
                        self.field,
                        api_key=key,
                        gateway=c.schedule_gateway,
                        refresh=timedelta(minutes=c.schedule_refresh_minutes),
                    )
                )
        if c.live_source != "off":
            provider = _live_provider(c, ctx, self.field, self.radius_km / KM_PER_NM)
            self._live = ctx.subscribe(provider)

    async def stop(self) -> None:
        for sub in (self._live, self._schedule):
            if sub is not None:
                sub.close()
        self._live = self._schedule = None
        self._ctx = None

    def health(self) -> HealthStatus:
        if self._problem is not None:
            return HealthStatus.degraded(" ".join([self._problem[0], *self._problem[1]]).lower())
        if self._schedule is not None and _key_rejected(self._schedule.status().last_error):
            return HealthStatus.degraded("aerodatabox key rejected")
        return HealthStatus.ok()

    # -- data --------------------------------------------------------------------------

    def board(self, now: datetime) -> tuple[Board, Snapshot[Traffic]] | None:
        snapshot = self._live.snapshot if self._live is not None else None
        if snapshot is None:
            return None
        traffic = snapshot.value
        if snapshot.simulated:  # simulated aircraft fly straight lines: keep them moving
            traffic = traffic.advanced((now - snapshot.fetched_at).total_seconds())
        board = classify(traffic, self.field, self.radius_km, self.gate_ft, self._neighbours)
        return board, snapshot

    def flights(self, kind: Kind, now: datetime) -> list[ScheduledFlight]:
        snapshot = self._schedule.snapshot if self._schedule is not None else None
        if snapshot is None:
            return []
        flights = snapshot.value.arrivals if kind == "arrivals" else snapshot.value.departures
        return upcoming(flights, now, KEEP_DONE)

    @staticmethod
    def hints(board: Board | None, flights: list[ScheduledFlight]) -> dict[str, Phase]:
        """Live phases for scheduled arrivals whose callsign matches one aircraft only."""
        if board is None:
            return {}
        callsigns = [f.callsign for f in flights if f.callsign]
        out: dict[str, Phase] = {}
        for callsign in callsigns:
            matches = [m for m in board.arrivals if m.aircraft.callsign == callsign]
            if len(matches) == 1 and callsigns.count(callsign) == 1:
                out[callsign] = matches[0].phase
        return out

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        self._units = self.config.units or ctx.preferences.units
        seen = self.board(ctx.now)
        board = seen[0] if seen else None
        if board is not None:
            for kind, movements in (("ARR", board.arrivals), ("DEP", board.departures)):
                if movements and movements[0].phase in {Phase.FINAL, Phase.CLIMBING}:
                    self._last = (movements[0].label, kind, ctx.now)
        if self._watched:
            self._announce(board if seen and not seen[1].simulated else None, ctx.now)

    def _announce(self, board: Board | None, now: datetime) -> None:
        """``airport.arrival`` once per watched flight on final (live, or scheduled status)."""
        due: list[tuple[str, str]] = []
        for m in board.arrivals if board else ():
            if m.phase is Phase.FINAL and m.aircraft.callsign in self._watched:
                eta = f" EST {max(1, round(m.eta_min))} MIN" if m.eta_min is not None else ""
                due.append((m.label, f"{m.airline or ''} {self.field.code}{eta}".strip()))
        live = {label for label, _ in due}
        schedule = self._schedule.snapshot if self._schedule else None
        flights = self.flights("arrivals", now) if schedule and not schedule.simulated else []
        due.extend(  # scheduled "Approaching", unless already announced from its position
            (f.number, f"FROM {f.other_code or '--'} TO {self.field.code}")
            for f in flights
            if f.status == "Approaching"
            and ({f.number, f.callsign} & self._watched)
            and f.callsign not in live
        )
        for label, detail in due:
            if label not in self._announced and self._ctx is not None:
                self._ctx.emit_event(
                    "airport.arrival",
                    f"{label} ON FINAL"[:48],
                    detail=detail[:96],
                    dedupe_key=f"airport:{self.field.icao}:{label}",
                )
            self._announced[label] = now
        for label, last in list(self._announced.items()):
            if now - last > REARM:
                del self._announced[label]

    def state(self) -> dict[str, Any]:
        now = self._now
        seen = self.board(now) if now is not None else None
        board, live = (seen[0], seen[1]) if seen else (None, None)
        schedule = self._schedule.snapshot if self._schedule is not None else None
        attribution = [ADSB_LOL_ATTRIBUTION if self.config.live_source == "online" else ""]
        if self.config.show_routes:
            attribution.append(ADSBDB_ATTRIBUTION)
        if self.scheduled:
            attribution.append(AERODATABOX_ATTRIBUTION)
        attribution.append(f"Airports: {AIRPORTS_SOURCE}")
        hints = self.hints(board, self.flights("arrivals", now)) if now and board else {}
        last = self._last
        return {
            "airport": {
                "icao": self.field.icao,
                "iata": self.field.iata,
                "name": self.field.name,
                "city": self.field.city,
            },
            "units": self._units,
            "problem": None if self._problem is None else self._problem[0],
            "live": None
            if board is None or live is None
            else {
                "arrivals": [_movement_json(m) for m in board.arrivals],
                "departures": [_movement_json(m) for m in board.departures],
                "on_ground": len(board.on_ground),
                "landing_runway_est": board.landing_runway,
                "departure_runway_est": board.departure_runway,
                "times_are_estimates": True,
                "fetched_at": live.fetched_at.isoformat(),
                "simulated": live.simulated,
            },
            "scheduled": None
            if schedule is None or now is None
            else {
                "arrivals": [_flight_json(f, hints) for f in self.flights("arrivals", now)],
                "departures": [_flight_json(f, {}) for f in self.flights("departures", now)],
                "fetched_at": schedule.fetched_at.isoformat(),
                "simulated": schedule.simulated,
            },
            "last_movement": None
            if last is None
            else {"label": last[0], "kind": last[1], "at": last[2].isoformat()},
            "attribution": [a for a in attribution if a],
        }

    # -- pixels ------------------------------------------------------------------------

    def _pages(self, now: datetime, board: Board | None, per_page: int) -> list[Page]:
        kinds: list[Kind] = ["arrivals", "departures"]
        if self.config.show != "both":
            kinds = [self.config.show]
        pages: list[Page] = []
        for kind in kinds:
            if self.scheduled:
                count = len(self.flights(kind, now))
            else:
                count = (
                    len(board.arrivals if kind == "arrivals" else board.departures) if board else 0
                )
            subs = max(1, -(-count // per_page))
            pages.extend(Page(kind, self.scheduled, i, subs) for i in range(subs))
        return pages

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        self._units = self.config.units or ctx.preferences.units
        if ctx.profile is not RenderProfile.MATRIX:
            self._render_hires(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        code = self.field.code
        if self._problem is not None:
            body = draw_frame(canvas, ctx, title="AIRPORT", context=code, rule=CAUTION)
            draw_notice(canvas, body, self._problem[0], self._problem[1])
            return
        sub = self._schedule if self.scheduled else self._live
        data = Freshness.of(sub, ctx.now)
        if self._schedule is not None and _key_rejected(data.error):
            body = draw_frame(canvas, ctx, title="AIRPORT", context=code, rule=CAUTION)
            draw_notice(canvas, body, "KEY REJECTED", ["AERODATABOX_API_KEY", "CHECK PLAN"])
            return
        seen = self.board(ctx.now)
        board = seen[0] if seen else None
        if not data.has_data:
            body = draw_frame(canvas, ctx, title="AIRPORT", context=code, data=data)
            draw_data_notice(canvas, body, data)
            return
        compact = frame_layout(canvas.width, canvas.height).compact
        layout = frame_layout(canvas.width, canvas.height)
        height = COMPACT_ROW_HEIGHT if compact else ROW_HEIGHT
        per_page = max(1, layout.body.height // height)
        if not self.scheduled and board is not None and not (board.arrivals or board.departures):
            self._draw_idle(canvas, ctx, board, data)
            return
        pages = self._pages(ctx.now, board, per_page)
        page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        if page.scheduled:
            rows = self._schedule_rows(page.kind, ctx.now, board, compact=compact)
            columns = schedule_columns(compact=compact)
        else:
            movements = (
                (board.arrivals if page.kind == "arrivals" else board.departures) if board else ()
            )
            rows = [self._live_row(m, page.kind, compact=compact) for m in movements]
            columns = live_columns(page.kind, routes=self.config.show_routes, compact=compact)
        body = draw_frame(
            canvas,
            ctx,
            title=page.kind.upper(),
            context=self._context(page, len(rows), compact=compact),
            rule=ACCENT if page.kind == "arrivals" else GOOD,
            footer=self._footer(page, board, ctx.now),
            data=data,
        )
        if not rows:
            self._draw_empty(canvas, body, page, board)
            return
        font = load_font("4x6")
        draw_table(
            canvas,
            body,
            columns,
            rows,
            font=font,
            row_height=height,
            page=page.sub,
            gap=1 if compact else 2,
        )

    def _live_row(self, m: Movement, kind: Kind, *, compact: bool) -> Row:
        return live_row(m, kind, self._units, routes=self.config.show_routes, compact=compact)

    def _schedule_rows(
        self, kind: Kind, now: datetime, board: Board | None, *, compact: bool
    ) -> list[Row]:
        flights = self.flights(kind, now)
        hints = self.hints(board, flights) if kind == "arrivals" else {}
        return [schedule_row(f, hints.get(f.callsign or ""), compact=compact) for f in flights]

    def _context(self, page: Page, count: int, *, compact: bool) -> str:
        code = self.field.code
        if compact:
            return code
        if page.scheduled:
            return f"{code} {page.sub + 1}/{page.of}" if page.of > 1 else code
        what = "EST MIN" if page.kind == "arrivals" else "CLIMB OUT"
        return f"{code} {count}  {what}"

    def _footer(self, page: Page, board: Board | None, now: datetime) -> str:
        if page.scheduled:
            flights = self.flights(page.kind, now)
            nxt = next((f for f in flights if f.status not in {"Departed", "Arrived"}), None)
            where = ""
            if nxt is not None and (nxt.terminal or nxt.gate):
                parts = [f"T{nxt.terminal}" if nxt.terminal else "", nxt.gate or ""]
                where = f"{nxt.number} {' '.join(p for p in parts if p)}  "
            return f"{where}AERODATABOX"
        if board is None:
            return SOURCE_LABELS[self.config.live_source]
        parts = [f"{len(board.arrivals)} IN", f"{len(board.departures)} OUT"]
        if board.on_ground:
            parts.append(f"{len(board.on_ground)} GND")
        runway = board.landing_runway if page.kind == "arrivals" else board.departure_runway
        if runway:
            parts.append(f"RWY {runway} EST")
        return "  ".join(parts)

    def _draw_empty(self, canvas: Canvas, body: Rect, page: Page, board: Board | None) -> None:
        if page.scheduled:
            draw_notice(canvas, body, "NO FLIGHTS", ["IN THE NEXT FEW HOURS"])
            return
        what = "INBOUND" if page.kind == "arrivals" else "OUTBOUND"
        detail = [f"WITHIN {self._radius_text()}"]
        if board is not None and board.on_ground:
            detail.append(f"{len(board.on_ground)} ON GROUND")
        draw_notice(canvas, body, f"NO {what}", detail)

    def _radius_text(self) -> str:
        unit = "NM" if self._units == "imperial" else "KM"
        return f"{self.config.radius:g}{unit}"

    def _draw_idle(self, canvas: Canvas, ctx: RenderContext, board: Board, data: Freshness) -> None:
        last = self._last
        last_text = (
            f"LAST {last[1]} {last[0]} {format_age(ctx.now - last[2])} AGO"
            if last
            else "NO MOVEMENT SEEN YET"
        )
        body = draw_frame(
            canvas,
            ctx,
            title=self.field.code,
            context=(self.field.city or "").upper(),
            rule=FAINT,
            footer=f"{SOURCE_LABELS[self.config.live_source]}  WATCHING {self._radius_text()}",
            data=data,
        )
        ground = f"{len(board.on_ground)} ON GROUND" if board.on_ground else "NONE ON GROUND"
        compact = frame_layout(canvas.width, canvas.height).compact
        message = "NO TRAFFIC" if compact else "NO INBOUND TRAFFIC"
        draw_notice(canvas, body, message, [ground, last_text])

    def _render_hires(self, canvas: Canvas, ctx: RenderContext) -> None:
        """The ``view`` for e-paper and colour screens (``airport_hires``)."""
        style = style_for(ctx)
        title = hires.page_title(self.field)
        if self._problem is not None:
            body = draw_page(canvas, ctx, style, title=title)
            draw_page_notice(canvas, style, body, self._problem[0].capitalize(), self._problem[1])
            return
        runway = self.config.view == "runway" and self._live is not None
        sub = self._schedule if self.scheduled and not runway else self._live
        data = Freshness.of(sub, ctx.now)
        # Paper changes at most once a minute: positions as of the minute.
        at = (
            ctx.now.replace(second=0, microsecond=0)
            if ctx.profile is RenderProfile.EINK
            else ctx.now
        )
        seen = self.board(at)
        board = seen[0] if seen else None
        snap = sub.snapshot if sub is not None else None
        source = (
            "AeroDataBox"
            if sub is self._schedule
            else SOURCE_LABELS[self.config.live_source].lower()
        )
        body = draw_page(
            canvas,
            ctx,
            style,
            title=title,
            context=hires.page_context(self.field),
            footer=f"Live positions: {source}" if sub is self._live else f"Schedule: {source}",
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if self._schedule is not None and _key_rejected(data.error):
            draw_page_notice(
                canvas, style, body, "Key rejected", ["aerodatabox_api_key", "Check your plan"]
            )
            return
        if not data.has_data:
            draw_page_data_notice(canvas, style, body, data)
            return
        flights = {k: self.flights(k, at) for k in ("arrivals", "departures")}
        field = hires.Field(
            self.field,
            self._units,
            board,
            flights["arrivals"],
            flights["departures"],
            self.scheduled and not runway,
            self.hints(board, flights["arrivals"]),
        )
        if runway:
            hires.draw_runway(canvas, style, body, field)
        else:
            kinds: list[Kind] = (
                ["arrivals", "departures"] if self.config.show == "both" else [self.config.show]
            )
            hires.draw_board(canvas, style, body, field, kinds)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        """Paper: the next minute (positions are taken per minute)."""
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None


def _movement_json(m: Movement) -> dict[str, Any]:
    a = m.aircraft
    return {
        "callsign": a.callsign,
        "hex": a.hex,
        "registration": a.registration,
        "type": a.type_code,
        "airline": m.airline,
        "phase": m.phase.value,
        "distance_km": round(m.distance_km, 2),
        "height_ft": m.height_ft,
        "ground_speed_kt": a.ground_speed_kt,
        "eta_min_est": None if m.eta_min is None else round(m.eta_min, 1),
        "runway_est": m.runway,
        "from": m.route.origin.code if m.route else None,
        "to": m.route.destination.code if m.route else None,
    }


def _iso(at: datetime | None) -> str | None:
    return None if at is None else at.isoformat()


def _flight_json(f: ScheduledFlight, hints: dict[str, Phase]) -> dict[str, Any]:
    hint = hints.get(f.callsign or "")
    return {
        "number": f.number,
        "callsign": f.callsign,
        "airline": f.airline,
        "status": f.status,
        "live_phase": None if hint is None else hint.value,
        "airport": f.other_code,
        "airport_name": f.other_name,
        "scheduled": f.scheduled.isoformat(),
        "revised": _iso(f.revised),
        "runway_time": _iso(f.runway_time),
        "terminal": f.terminal,
        "gate": f.gate,
        "runway": f.runway,
        "codeshares": list(f.codeshares),
    }


PLUGIN = AirportBoardApp
