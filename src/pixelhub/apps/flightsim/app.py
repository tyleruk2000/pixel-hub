"""Read flight telemetry and render the flight simulator's instrument pages."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from pixelhub.apps.flightsim import hires, matrix
from pixelhub.apps.flightsim.config import PAGES, FlightSimConfig
from pixelhub.apps.flightsim.model import Landing, Track, View, number, phase, progress
from pixelhub.integrations.simbridge.feed import SIM_BRIDGE, STALE_AFTER, SimBridgeFeed
from pixelhub.integrations.simbridge.state import FlightView
from pixelhub.providers.simbrief import SimBriefImportError, SimBriefPlan, import_latest
from pixelhub.providers.vatsim import VATSIM, VatsimFeed, VatsimPilot, VatsimSnapshot
from pixelhub.sdk import (
    ActionError,
    AppAction,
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
from pixelhub.sdk.data import DataState
from pixelhub.sdk.page import next_minute

if TYPE_CHECKING:
    from datetime import datetime

    from pixelhub.integrations.simbridge.protocol import FlightTelemetry
    from pixelhub.integrations.simbridge.state import SimEvent, SimState, Stamped
    from pixelhub.sdk import InputEvent


class FlightSimApp(AppPlugin[FlightSimConfig]):
    manifest = AppManifest(
        id="flightsim",
        name="Flight Simulator",
        version="0.1.0",
        description="Flight instruments, progress, route map, systems, radios and landing "
        "results from Microsoft Flight Simulator. Optional VATSIM tracking and SimBrief import.",
        category=AppCategory.AVIATION,
        icon_art=("...#...", "...#...", "..###..", ".#####.", "...#...", "..###..", "......."),
        min_width=64,
        min_height=32,
        refresh_interval=1,
        frame_interval=1,
        required_providers=(SIM_BRIDGE, VATSIM),
        profiles=(RenderProfile.MATRIX, RenderProfile.COLOUR, RenderProfile.EINK),
        suits=("led_matrix", "lcd", "eink"),
        attribution="PixelHub Sim Bridge · VATSIM · SimBrief by Navigraph · Natural Earth",
        attribution_url="https://vatsim.dev/api/data-api/vatsim-data-api/",
        actions=(
            AppAction(
                id="import_simbrief",
                label="Import SimBrief plan",
                when="can_import_simbrief",
                input="refresh",
            ),
        ),
    )
    Config = FlightSimConfig

    def __init__(self, config: FlightSimConfig) -> None:
        super().__init__(config)
        self._bridge: DataSubscription[SimState] | None = None
        self._vatsim: DataSubscription[VatsimSnapshot] | None = None
        self._ctx: AppContext | None = None
        self._now: datetime | None = None
        self._page = PAGES.index(config.default_page)
        self._track = Track()
        self._landing: Landing | None = None
        self._event_cursor: tuple[datetime, int] | None = None
        self._last_bridge: tuple[int, datetime, bool] | None = None
        self._identity: tuple[str, str, str] | None = None
        self._running = False
        self._plan: SimBriefPlan | None = None
        self._plan_at: datetime | None = None
        self._importing = False

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._event_cursor = (ctx.now, -1)
        self._bridge = ctx.subscribe(SimBridgeFeed("msfs"), render_on_change=False)
        if self.config.vatsim_cid is not None or self.config.vatsim_callsign:
            self._vatsim = ctx.subscribe(VatsimFeed(), render_on_change=False)

    async def stop(self) -> None:
        for sub in (self._bridge, self._vatsim):
            if sub is not None:
                sub.close()
        self._bridge = self._vatsim = self._ctx = None
        self._now = None
        self._running = False
        self._last_bridge = self._identity = None
        self._track = Track()
        self._landing = None

    def _active_bridge(self, now: datetime) -> tuple[FlightView, Stamped[FlightTelemetry]] | None:
        snap = self._bridge.snapshot if self._bridge is not None else None
        if snap is None or snap.is_stale(now) or not snap.value.sim_running:
            return None
        view, stamped = FlightView(snap.value), snap.value.telemetry
        if (
            view.telemetry is not None
            and stamped is not None
            and now - stamped.received_at <= STALE_AFTER
        ):
            return view, stamped
        return None

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        active = self._active_bridge(ctx.now)
        if active is None:
            self._running = False
            return
        bridge, stamped = active
        session = bridge.session
        identity = (session.title, session.atc_id, session.atc_model) if session else None
        snapshot = self._bridge.snapshot if self._bridge else None
        sim = bool(snapshot and snapshot.simulated)
        prior = self._last_bridge
        changed_stream = prior is not None and (stamped.seq < prior[0] or sim != prior[2])
        changed_aircraft = identity is not None and self._identity not in (None, identity)
        if not self._running or changed_stream or changed_aircraft:
            self._track, self._landing = Track(), None
            # The previous aircraft may have left events buffered in the feed.
            if changed_aircraft and bridge.state.session is not None:
                self._event_cursor = (bridge.state.session.received_at, bridge.state.session.seq)
            self._emit("flight_started", "Flight started", session.title if session else None)
        self._running = True
        self._identity = identity
        self._last_bridge = (stamped.seq, stamped.received_at, sim)
        touchdown = self._events(bridge.state.events)
        self._track.sample(stamped, touchdown=touchdown)

    def _events(self, events: tuple[SimEvent, ...]) -> bool:
        touchdown = False
        for item in events:
            cursor = (item.received_at, item.seq)
            if self._event_cursor is not None and cursor <= self._event_cursor:
                continue
            self._event_cursor = cursor
            event = item.event
            if event.type == "takeoff":
                self._track.takeoff(item)
                self._landing = None
                self._emit("takeoff", "Takeoff")
            elif event.type == "touchdown":
                touchdown = True
                self._landing = Landing(item.received_at, event.fpm, event.g)
                self._emit("landed", "Landing", f"{number(event.fpm)} FPM")
        return touchdown

    def _emit(self, kind: str, title: str, detail: str | None = None) -> None:
        if self._ctx is not None and not self._ctx.is_simulated(SIM_BRIDGE):
            self._ctx.emit_event(f"flightsim.{kind}", title, detail=detail[:96] if detail else None)

    def _online(self, now: datetime) -> tuple[VatsimPilot, datetime] | None:
        snap = self._vatsim.snapshot if self._vatsim else None
        if (
            snap is None
            or snap.is_stale(now)
            or now - snap.value.general.update_timestamp > snap.stale_after
        ):
            return None
        pilot = snap.value.find(self.config.vatsim_cid, self.config.vatsim_callsign)
        if pilot is None:
            return None
        seen = pilot.last_updated or snap.value.general.update_timestamp
        return (pilot, seen) if now - seen <= snap.stale_after else None

    def _view(self, now: datetime) -> View:
        active, network = self._active_bridge(now), self._online(now)
        source, at, tel, session, online, position = None, None, None, None, None, None
        data = Freshness.of(self._bridge, now)
        if active is not None:
            bridged, stamped = active
            source, at, tel, session = (
                SIM_BRIDGE,
                stamped.received_at,
                stamped.value,
                bridged.session,
            )
            position = (tel.lat, tel.lon)
            if network is not None and data.simulated == Freshness.of(self._vatsim, now).simulated:
                online = network[0]
        elif network is not None:
            online, at = network
            source = VATSIM
            position = (online.latitude, online.longitude)
            data = Freshness.of(self._vatsim, now)
        elif self._plan_at is not None:
            at = self._plan_at
            data = Freshness(DataState.OK)
        elif self._vatsim is not None and not data.has_data:
            data = Freshness.of(self._vatsim, now)
        landing = self._landing if tel is not None else None
        flight_phase = phase(tel, landing, online=source == VATSIM)
        if source is None and self._plan is not None:
            flight_phase = "PLAN"
        return View(
            data,
            source,
            at,
            tel,
            session,
            online,
            self._plan,
            progress(tel, online, self._plan, self._track, position),
            tuple(self._track.trail) if tel is not None else (),
            landing,
            flight_phase,
            position,
        )

    def state(self) -> dict[str, Any]:
        controls: dict[str, Any] = {
            "page": PAGES[self._page],
            "can_import_simbrief": self.config.simbrief_username is not None
            and not self._importing,
        }
        if self._now is None:
            return {**controls, "running": False}
        view = self._view(self._now)
        tel = view.telemetry
        plan = view.plan
        return {
            **controls,
            "running": view.source is not None,
            "source": view.source,
            "phase": view.phase,
            "simulated": view.freshness.simulated,
            "fetched_at": view.fetched_at.isoformat() if view.fetched_at else None,
            "callsign": view.callsign,
            "aircraft": view.session.title if view.session else None,
            "position": (
                {"lat": view.position[0], "lon": view.position[1], "heading": view.map_heading}
                if view.position is not None
                else None
            ),
            "altitude_ft": view.altitude,
            "gs_kt": view.gs,
            "ias_kt": tel.ias_kt if tel else None,
            "vs_fpm": tel.vs_fpm if tel else None,
            "heading_deg": view.heading,
            "trail": view.trail,
            "progress": asdict(view.progress),
            "radios": tel.radios.model_dump(mode="json") if tel else None,
            "systems": {
                "autopilot": tel.autopilot.model_dump(mode="json"),
                "parking_brake": tel.parking_brake,
                "engines_running": tel.engines_running,
                "gear_down": tel.gear_down,
                "flaps_index": tel.flaps_index,
                "fuel_gal": tel.fuel_gal,
                "fuel_lb": tel.fuel_lb,
                "fuel_flow_gph": tel.fuel_flow_gph,
            }
            if tel
            else None,
            "landing": (
                {
                    "at": view.landing.at.isoformat(),
                    "fpm": view.landing.fpm,
                    "peak_g": view.landing.peak_g,
                }
                if view.landing is not None
                else None
            ),
            "simbrief": {
                "origin": plan.origin,
                "destination": plan.destination,
                "route": plan.route,
                "route_nm": plan.route_nm,
                "departure_at": plan.departure_at.isoformat() if plan.departure_at else None,
                "arrival_at": plan.arrival_at.isoformat() if plan.arrival_at else None,
                "block_fuel": plan.block_fuel,
                "fuel_units": plan.fuel_units,
            }
            if plan is not None
            else None,
            "attribution": self.manifest.attribution,
        }

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        if action_id != "import_simbrief":
            await super().on_action(action_id, ctx)
            return
        if ctx.source not in {"api", "input"}:
            raise ActionError("Import SimBrief from the web interface or a display control")
        alias = self.config.simbrief_username
        if alias is None or self._importing:
            raise ActionError("Set a SimBrief alias in Flight Simulator settings before importing")
        self._importing = True
        try:
            self._plan = await import_latest(alias)
            self._plan_at = ctx.now
            if self._now is None:
                self._now = ctx.now
        except SimBriefImportError as exc:
            raise ActionError(str(exc)) from None
        finally:
            self._importing = False

    def on_input(self, event: InputEvent) -> bool:
        if event.action in {"next", "previous"}:
            self._page = (self._page + (1 if event.action == "next" else -1)) % len(PAGES)
            return True
        if event.action == "home":
            self._page = PAGES.index(self.config.default_page)
            return True
        return False

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        view = self._view(ctx.now)
        page = PAGES[self._page]
        card = (
            view.landing
            if self.config.show_landing_card and view.landing and view.landing.on_card(ctx.now)
            else None
        )
        if ctx.profile is RenderProfile.MATRIX:
            matrix.draw(canvas, ctx, view, page, card)
        else:
            hires.draw(canvas, ctx, view, page, card)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None
