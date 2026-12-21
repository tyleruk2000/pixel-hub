"""iRacing: a sim dash and timing pages from the PixelHub Sim Bridge (docs/iracing.md).

Data comes from the bridge on the gaming PC through the ``sim-bridge`` push
provider. ``update`` runs once a second: it measures fuel per lap, notices
flags, sessions and going on track, raises events for the owner's triggers and
keeps a summary of the last session (for the idle screen and e-paper). Frames
are drawn at 10 fps from the latest sample, so 15-20 telemetry messages a second
never drive rendering directly.
"""

from __future__ import annotations

import contextlib
import dataclasses
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from pixelhub.apps.iracing import hires, matrix
from pixelhub.apps.iracing.config import PAGES, IRacingConfig, Page
from pixelhub.apps.iracing.model import NONE, FlagState, FuelTracker, flag_state, fuel_plan
from pixelhub.apps.iracing.model import relative as relative_rows
from pixelhub.apps.iracing.model import standings as standings_rows
from pixelhub.apps.iracing.view import Summary, Units, View
from pixelhub.integrations.simbridge.feed import SIM_BRIDGE, SimBridgeFeed
from pixelhub.integrations.simbridge.state import IRacingView, SimState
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
from pixelhub.sdk.data import DataState
from pixelhub.sdk.events import PriorityName
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import next_minute
from pixelhub.sdk.storage import StorageError
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from pixelhub.integrations.simbridge.protocol import IRacingTelemetry

FLAG_CARD_S = 3.0
ON_TRACK_HOLD_S = 30
FLAG_PRIORITY: dict[str, PriorityName] = {
    "black": "high",
    "red": "high",
    "meatball": "high",
    "caution": "high",
    "yellow": "high",
    "checkered": "high",
}


class IRacingApp(AppPlugin[IRacingConfig]):
    manifest = AppManifest(
        id="iracing",
        name="iRacing",
        version="0.1.0",
        description="Sim dash with shift lights, delta, fuel estimate and flags; timing, "
        "relative, standings, fuel & tyres and session pages. Needs the PixelHub Sim Bridge "
        "on the PC that runs iRacing.",
        category=AppCategory.SPORT,
        icon_art=("#######", "#.#.#.#", "#######", ".......", "..###..", "..#.#..", "..###.."),
        min_width=64,
        min_height=32,
        refresh_interval=1.0,
        frame_interval=0.1,
        required_providers=(SIM_BRIDGE,),
        profiles=(RenderProfile.MATRIX, RenderProfile.COLOUR, RenderProfile.EINK),
        suits=("led_matrix", "lcd", "eink"),
        attribution="Live data from your own iRacing session via the PixelHub Sim Bridge",
    )
    Config = IRacingConfig

    def __init__(self, config: IRacingConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[SimState] | None = None
        self._ctx: AppContext | None = None
        self._fuel = FuelTracker()
        self._flag: FlagState = NONE
        self._flag_since: datetime | None = None
        self._session_key: tuple[str, int | None] | None = None
        self._summary: Summary | None = None
        self._was_driving = False
        self._session_active = False
        self._finish: datetime | None = None

    # -- lifecycle -----------------------------------------------------------------------

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._sub = ctx.subscribe(SimBridgeFeed("iracing"), render_on_change=False)
        self._summary = _load_summary(ctx.storage.get("summary"))

    async def stop(self) -> None:
        if self._sub is not None:
            self._sub.close()
            self._sub = None

    def _live(self, now: datetime) -> IRacingView | None:
        snap = self._sub.snapshot if self._sub else None
        if snap is None or snap.is_stale(now) or not snap.value.sim_running:
            return None
        view = IRacingView(snap.value)
        return view if view.telemetry is not None else None

    async def update(self, ctx: UpdateContext) -> None:
        live = self._live(ctx.now)
        if live is None:
            self._end_session(ctx.now)
            return
        tel = live.telemetry
        assert tel is not None  # noqa: S101 - _live checked it
        session = live.session
        self._session_active = True
        key = (session.track_name, session.session_num) if session else None
        if key is not None and key != self._session_key:
            if self._session_key is not None:
                self._fuel = FuelTracker()
            self._session_key = key
            self._finish = None
            assert session is not None  # noqa: S101
            self._emit(
                "iracing.session_start",
                f"{session.session_type} at {session.track_name}",
                detail=session.series_name or session.car_name or None,
            )
        self._fuel.feed(tel.lap_completed, tel.fuel_l)
        if tel.on_track:
            self._emit(
                "iracing.on_track",
                "On track",
                detail=session.track_name if session else None,
                hold_s=ON_TRACK_HOLD_S,
                dedupe_key="iracing:on_track",
                priority="normal",
            )
        self._was_driving = tel.on_track
        flag = flag_state(tel.session_flags)
        if flag.key != self._flag.key:
            self._flag, self._flag_since = flag, ctx.now
            if flag.takeover:
                kind = (
                    "iracing.checkered" if flag.key == "checkered" else f"iracing.flag_{flag.key}"
                )
                self._emit(
                    kind,
                    flag.label.title(),
                    detail=_flag_detail(tel),
                    priority=FLAG_PRIORITY.get(flag.key, "normal"),
                    hold_s=15,
                )
        if flag.key == "checkered" and self._finish is None:
            self._finish = ctx.now
        self._remember(live, tel, self._finish)

    def _emit(
        self,
        kind: str,
        title: str,
        *,
        detail: str | None = None,
        priority: PriorityName = "normal",
        hold_s: int | None = None,
        dedupe_key: str | None = None,
    ) -> None:
        if self._ctx is not None and not self._ctx.is_simulated(SIM_BRIDGE):
            self._ctx.emit_event(
                kind,
                title[:48],
                detail=detail[:96] if detail else None,
                priority=priority,
                hold_s=hold_s,
                dedupe_key=dedupe_key,
            )

    def _remember(self, live: IRacingView, tel: IRacingTelemetry, ended: datetime | None) -> None:
        session = live.session
        me = next((d for d in session.drivers if d.is_player), None) if session else None
        snap = self._sub.snapshot if self._sub else None
        summary = Summary(
            simulated=snap.simulated if snap else None,
            track=session.track_name if session else "",
            session_type=session.session_type if session else "",
            position=tel.position or None,
            class_position=tel.class_position or None,
            laps=max(0, tel.lap_completed),
            best_lap_s=tel.lap_best_s,
            incidents=tel.incidents,
            irating=me.irating if me else None,
            licence=me.licence if me else "",
            ended_at=ended,
            recorded_at=snap.fetched_at if snap else None,
        )
        self._save_summary(summary)

    def _save_summary(self, summary: Summary) -> None:
        if summary != self._summary:
            self._summary = summary
            if self._ctx is not None:
                with contextlib.suppress(StorageError):  # too big: keep it in memory only
                    self._ctx.storage.set("summary", _dump_summary(summary))

    def _end_session(self, now: datetime) -> None:
        self._flag, self._flag_since, self._session_key = NONE, None, None
        if not self._session_active:
            return
        self._session_active = False
        self._finish = None
        self._fuel = FuelTracker()
        if self._summary is not None and self._summary.ended_at is None:
            self._save_summary(dataclasses.replace(self._summary, ended_at=now))

    # -- state ---------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        live = IRacingView(snap.value) if snap else None
        tel = live.telemetry if live else None
        plan = fuel_plan(tel, self._fuel) if tel else None
        return {
            "running": bool(snap and snap.value.sim_running),
            "simulated": bool(snap and snap.simulated),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "flag": self._flag.key,
            "telemetry": tel.model_dump() if tel else None,
            "track": live.session.track_name if live and live.session else None,
            "fuel": {
                "per_lap_l": plan.per_lap_l,
                "laps_left": plan.laps_left,
                "to_finish_l": plan.to_finish_l,
                "estimate": True,
            }
            if plan
            else None,
            "last_session": _dump_summary(self._summary) if self._summary else None,
        }

    # -- rendering -----------------------------------------------------------------------

    def _units(self, ctx: RenderContext) -> Units:
        imperial = ctx.preferences.units == "imperial"
        speed = self.config.speed_unit
        fuel = self.config.fuel_unit
        return Units(
            imperial_speed=speed == "mph" or (speed == "auto" and imperial),
            gallons=fuel == "gallons" or (fuel == "auto" and imperial),
        )

    def _view(self, ctx: RenderContext) -> View | None:
        snap = self._sub.snapshot if self._sub else None
        if snap is None or snap.is_stale(ctx.now) or not snap.value.sim_running:
            return None
        live = IRacingView(snap.value)
        tel = live.telemetry
        if tel is None:
            return None
        return View(
            tel=tel,
            session=live.session,
            standings=live.standings,
            plan=fuel_plan(tel, self._fuel),
            units=self._units(ctx),
            relative=relative_rows(live.session, live.standings, tel),
            table=standings_rows(live.session, live.standings, class_only=self.config.class_only),
            simulated=snap.simulated,
            stale=False,
        )

    def page(self, ctx: RenderContext, view: View) -> Page:
        pages = [p for p in PAGES if p in self.config.pages]
        if view.driving and "dash" in pages and not self.config.rotate_while_driving:
            return "dash"
        return pages[page_index(ctx.now, self.config.page_seconds, len(pages))]

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        view = self._view(ctx)
        data = Freshness.of(self._sub, ctx.now)
        if view is None and self._summary is not None:
            # Disconnected screens show the saved session, which can have a
            # different source from the current bridge subscription.
            data = Freshness(DataState.OK, simulated=self._summary.simulated is True)
        if ctx.profile is RenderProfile.EINK:
            style = style_for(ctx)
            hires.summary_page(canvas, ctx, style, self._summary, data, live=view is not None)
            return
        if view is None:
            if ctx.profile is RenderProfile.COLOUR:
                hires.idle(canvas, ctx, style_for(ctx), self._summary, data)
            else:
                matrix.idle(canvas, ctx, self._summary, simulated=data.simulated)
            return
        flag = view.flag
        if (
            self.config.flag_cards
            and flag.takeover
            and self._flag_since is not None
            and self._flag.key == flag.key
            and ctx.now - self._flag_since < timedelta(seconds=FLAG_CARD_S)
            and ctx.profile is RenderProfile.MATRIX
        ):
            matrix.flag_card(canvas, flag, simulated=view.simulated)
            return
        page = self.page(ctx, view)
        if ctx.profile is RenderProfile.COLOUR:
            self._render_colour(canvas, ctx, view, page, data)
        else:
            self._render_matrix(canvas, ctx, view, page, data)

    def _render_matrix(
        self, canvas: Canvas, ctx: RenderContext, view: View, page: Page, data: Freshness
    ) -> None:
        if page == "dash":
            matrix.dash(canvas, ctx, view)
        elif page == "timing":
            matrix.timing(canvas, ctx, view, data)
        elif page in ("relative", "standings"):
            relative = page == "relative"
            matrix.car_table(
                canvas,
                ctx,
                view,
                view.relative if relative else view.table,
                title="RELATIVE" if relative else "STANDINGS",
                relative_gaps=relative,
                data=data,
                page_seconds=self.config.page_seconds,
            )
        elif page == "fuel":
            matrix.fuel(canvas, ctx, view, data)
        else:
            matrix.session(canvas, ctx, view, data)

    def _render_colour(
        self, canvas: Canvas, ctx: RenderContext, view: View, page: Page, data: Freshness
    ) -> None:
        style = style_for(ctx)
        if page == "dash":
            hires.dash(canvas, ctx, view, style)
        elif page == "timing":
            hires.timing(canvas, ctx, view, style, data)
        elif page in ("relative", "standings"):
            relative = page == "relative"
            hires.cars(
                canvas,
                ctx,
                view,
                style,
                data,
                rows=view.relative if relative else view.table,
                relative_gaps=relative,
                page_seconds=self.config.page_seconds,
            )
        elif page == "fuel":
            hires.fuel(canvas, ctx, view, style, data)
        else:
            hires.session(canvas, ctx, view, style, data)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None


def _flag_detail(tel: IRacingTelemetry) -> str:
    return f"Lap {tel.lap} · P{tel.class_position or tel.position or '-'}"


def _dump_summary(summary: Summary) -> dict[str, Any]:
    out = dataclasses.asdict(summary)
    out["ended_at"] = summary.ended_at.isoformat() if summary.ended_at else None
    out["recorded_at"] = summary.recorded_at.isoformat() if summary.recorded_at else None
    return out


def _load_summary(raw: Any) -> Summary | None:  # noqa: ANN401 - stored JSON
    if not isinstance(raw, dict):
        return None
    try:
        values = dict(raw)
        for key in ("ended_at", "recorded_at"):
            stamp = values.get(key)
            values[key] = datetime.fromisoformat(stamp) if stamp else None
        return Summary(**values)
    except (TypeError, ValueError):
        return None
