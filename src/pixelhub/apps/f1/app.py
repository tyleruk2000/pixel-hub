"""Formula 1 (unofficial): countdown, timetable, standings, results, circuit maps and
historical race playback in step with a TV recording.

Season data comes from Jolpica F1, session timing from OpenF1's free historical
data. Live timing is optional and **requires a paid OpenF1 subscription**.
Not associated with Formula 1 companies or the FIA: no logos, plain team names,
three-letter driver codes and team colours.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pixelhub.apps.f1 import native, transport
from pixelhub.apps.f1.config import F1Config, Screen
from pixelhub.apps.f1.palette import STATUS_RULE, STATUS_TEXT, team_colour
from pixelhub.apps.f1.race import CARD_SECONDS, RaceMoment, TrackStatus, crossed, moment
from pixelhub.apps.f1.race_screens import (
    board_page,
    board_pages,
    draw_board,
    draw_card,
    draw_chequered_rule,
    draw_compact_board,
    draw_race_map,
    lap_text,
    ticker,
)
from pixelhub.apps.f1.season_screens import (
    RESULT_ROWS,
    NextSession,
    constructor_rows,
    draw_circuit,
    draw_countdown,
    draw_ranked,
    draw_timetable,
    driver_rows,
    local_day_time,
    next_session,
    result_rows,
    short_name,
    table_pages,
    zone_name,
)
from pixelhub.apps.f1.track import Outline, outline_for
from pixelhub.apps.native import PROFILES, RotatingPage, paper_time
from pixelhub.providers.f1 import jolpica, openf1
from pixelhub.providers.f1.jolpica import JolpicaSeason, Season
from pixelhub.providers.f1.openf1 import (
    SECRET_PASSWORD,
    SECRET_USERNAME,
    OpenF1Cars,
    OpenF1Live,
    OpenF1Session,
)
from pixelhub.providers.f1.recording import CarPositions, Recording
from pixelhub.sdk import (
    RGB,
    ActionError,
    AppAction,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    Freshness,
    HealthStatus,
    Preferences,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
)
from pixelhub.sdk.hires import style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.screen import ACCENT, CAUTION, LABEL
from pixelhub.sdk.widgets import page_index

APP_ID = "f1"
STORAGE_KEY = "transport"
LIVE_BEFORE = timedelta(minutes=30)
LIVE_AFTER = timedelta(minutes=30)
"""Live timing is shown from this long before a session until this long after it."""
ATTRIBUTION = f"{jolpica.ATTRIBUTION}; {openf1.ATTRIBUTION}. Unofficial."
Page = tuple[Screen, int]
"""A screen name and its page within that screen."""


class F1App(RotatingPage[F1Config]):
    manifest = AppManifest(
        profiles=PROFILES,
        id=APP_ID,
        name="Formula 1 (unofficial)",
        description=(
            "Next-session countdown, weekend timetable, standings, results, circuit maps "
            "and historical race replays (free). Live timing requires a paid OpenF1 "
            "subscription; everything else is free. Unofficial: not associated with "
            "Formula 1 companies or the FIA."
        ),
        icon="flag",
        icon_art=(
            "#.#.#..",
            ".#.#.#.",
            "#.#.#..",
            ".#.#.#.",
            "#......",
            "#......",
            "#......",
        ),
        category=AppCategory.SPORT,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        refresh_interval=1.0,
        frame_interval=0.1,
        required_providers=(JolpicaSeason.id, OpenF1Session.id, OpenF1Cars.id, OpenF1Live.id),
        attribution=ATTRIBUTION,
        attribution_url=openf1.ATTRIBUTION_URL,
        actions=(
            AppAction(id="play", label="Play replay", icon="play", when="can_play", input="select"),
            AppAction(id="pause", label="Pause", icon="pause", when="can_pause", input="select"),
            AppAction(id="restart", label="Restart", icon="reset", when="replaying"),
            AppAction(id="stop", label="Stop replay", icon="stop", when="replaying"),
            AppAction(id="slower", label="Slower", icon="minus", when="can_slow"),
            AppAction(id="faster", label="Faster", icon="plus", when="can_speed_up"),
            AppAction(id="delay_down_10", label="Sync -10 s", when="replaying"),
            AppAction(id="delay_down_1", label="Sync -1 s", when="replaying"),
            AppAction(id="delay_up_1", label="Sync +1 s", when="replaying"),
            AppAction(id="delay_up_10", label="Sync +10 s", when="replaying"),
        ),
    )
    Config = F1Config

    def __init__(self, config: F1Config) -> None:
        super().__init__(config)
        self._season: DataSubscription[Season] | None = None
        self._session: DataSubscription[Recording] | None = None
        self._cars: DataSubscription[CarPositions] | None = None
        self._live: DataSubscription[Recording] | None = None
        self._live_problem: str | None = None
        self._ctx: AppContext | None = None
        self._last_t: float | None = None
        self._now: datetime | None = None
        """When ``update`` last ran: ``state()`` has no clock of its own."""
        self._announced: set[str] = set()
        self._tr = transport.stopped(config.spec.params)

    # -- lifecycle -----------------------------------------------------------------------

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._now = ctx.now
        cfg = self.config
        self._season = ctx.subscribe(JolpicaSeason())
        stored = transport.from_json(ctx.storage.get(STORAGE_KEY))
        self._tr = transport.adopt(stored, cfg.spec.params)
        if self._tr.state != "stopped":
            self._subscribe_session(ctx)
        self._live_problem = None
        if cfg.live_timing:
            username, password = ctx.secret(SECRET_USERNAME), ctx.secret(SECRET_PASSWORD)
            if (username and password) or ctx.is_simulated(OpenF1Live.id):
                self._live = ctx.subscribe(OpenF1Live(username, password))
            else:
                self._live_problem = "NO LOGIN"

    def _subscribe_session(self, ctx: AppContext) -> None:
        cfg = self.config
        if self._session is None:
            self._session = ctx.subscribe(OpenF1Session(cfg.spec))
        if self._cars is None and cfg.car_dots and cfg.map_every > 0:
            self._cars = ctx.subscribe(OpenF1Cars(cfg.spec))

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        tr, rec, now = self._tr, self._rec(), ctx.now
        steps = {"slower": -1, "faster": 1}
        delays = {"delay_down_10": -10, "delay_down_1": -1, "delay_up_1": 1, "delay_up_10": 10}
        moves = {
            "play": transport.play,
            "pause": transport.pause,
            "restart": transport.restart,
            "stop": transport.stop,
        }
        if action_id in moves:
            tr = moves[action_id](tr, rec, now)
        elif action_id in steps:
            tr = transport.with_speed(tr, steps[action_id], rec, now)
        elif action_id in delays:
            tr = transport.with_delay(tr, delays[action_id])
        else:
            raise ActionError(f"no replay action {action_id!r}")
        if tr.state != "stopped":
            self._subscribe_session(ctx)
            if self._rec() is not None:
                tr = tr.anchor(now)
        else:  # no more downloads for a replay nobody watches
            for sub in (self._session, self._cars):
                if sub is not None:
                    sub.close()
            self._session = self._cars = None
        self._set_transport(tr, ctx)

    def _set_transport(self, tr: transport.Transport, ctx: AppContext | None) -> None:
        self._tr = tr
        storage = ctx.storage if ctx is not None else None
        if storage is not None:
            storage.set(STORAGE_KEY, transport.to_json(tr))

    async def stop(self) -> None:
        for sub in (self._season, self._session, self._cars, self._live):
            if sub is not None:
                sub.close()
        self._season = self._session = self._cars = self._live = None
        self._ctx = None

    async def update(self, ctx: UpdateContext) -> None:
        """Anchor a pending replay once its data is in, and raise events."""
        self._now = ctx.now
        if self._rec() is not None and self._tr.pending:
            self._set_transport(self._tr.anchor(ctx.now), self._ctx)
        self._session_events(ctx.now)
        board = self._board(ctx.now)
        if board is None:
            self._last_t = None
            return
        rec, t = board
        source = OpenF1Live.id if rec is self._live_rec(ctx.now) else OpenF1Session.id
        if self._ctx and self._ctx.is_simulated(source):
            self._last_t = None
            return
        if self._last_t is not None:
            for kind, message in crossed(rec, self._last_t, t):
                at = moment(rec, message.t)
                winner = at.cars[0].code if at.cars else None
                title = {
                    "safety_car": "VIRTUAL SAFETY CAR"
                    if "VIRTUAL" in message.text
                    else "SAFETY CAR",
                    "red_flag": "RED FLAG",
                    "finish": f"{winner} WINS" if winner else "CHEQUERED FLAG",
                }[kind]
                self._emit(
                    f"f1.{kind}",
                    title,
                    detail=f"{short_name(rec.session.meeting_name)} LAP {message.lap or '-'}",
                    priority="high" if kind != "finish" else "normal",
                    dedupe_key=f"f1:{rec.session.session_key}:{kind}:{message.t:.0f}",
                )
        self._last_t = t

    def _session_events(self, now: datetime) -> None:
        lead = self.config.session_alert_minutes
        snap = self._season.snapshot if self._season else None
        if lead == 0 or snap is None or snap.simulated:
            return
        season = snap.value
        nxt = next_session(season, now)
        if nxt is None or nxt.under_way or nxt.session.start is None:
            return
        if nxt.session.start - timedelta(minutes=lead) <= now:
            key = f"f1:{season.year}:{nxt.race.round}:{nxt.session.name}"
            if key not in self._announced:
                self._announced.add(key)
                self._emit(
                    "f1.session_start",
                    f"{nxt.session.name} STARTS",
                    detail=short_name(nxt.race.name),
                    priority="normal",
                    dedupe_key=key,
                )

    def _emit(self, kind: str, title: str, *, detail: str, priority: str, dedupe_key: str) -> None:
        """The one place app events leave (``AppContext.emit_event``)."""
        if self._ctx is not None:
            self._ctx.emit_event(
                kind,
                title,
                detail=detail,
                priority="high" if priority == "high" else "normal",
                hold_s=30,
                dedupe_key=dedupe_key,
            )

    # -- data ----------------------------------------------------------------------------

    def _rec(self) -> Recording | None:
        snap = self._session.snapshot if self._session is not None else None
        return snap.value if snap is not None else None

    def _live_rec(self, now: datetime) -> Recording | None:
        snap = self._live.snapshot if self._live is not None else None
        if snap is None:
            return None
        rec = snap.value
        live = rec.origin - LIVE_BEFORE <= now <= rec.time(rec.end) + LIVE_AFTER
        return rec if live else None

    def _board(self, now: datetime) -> tuple[Recording, float] | None:
        """The recording on screen and where in it, if live timing or a replay is on."""
        live = self._live_rec(now)
        if live is not None:
            return live, live.offset(now)
        rec, tr = self._rec(), self._tr
        if rec is None or tr.state == "stopped":
            return None
        return rec, tr.position(rec, now)

    # -- state ---------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        now = self._now
        season = self._season.snapshot if self._season is not None else None
        base: dict[str, Any] = {
            "attribution": ATTRIBUTION,
            "unofficial": True,
            "live_timing": {
                "enabled": self.config.live_timing,
                "requires_paid_subscription": True,
                "problem": self._live_problem or self._live_error(),
            },
        }
        if season is not None:
            base["season"] = season_state(season.value, season.simulated, season.fetched_at)
        board = self._board(now) if now is not None else None
        tr = self._tr
        index = transport.SPEEDS.index(tr.speed) if tr.speed in transport.SPEEDS else 0
        base["playback"] = {
            "state": tr.state,
            "speed": tr.speed,
            "delay_s": tr.delay,
            "pending": tr.pending,
        }
        base |= {
            "replaying": tr.state != "stopped",
            "can_play": tr.state != "playing",
            "can_pause": tr.state == "playing",
            "can_slow": tr.state != "stopped" and index > 0,
            "can_speed_up": tr.state != "stopped" and index < len(transport.SPEEDS) - 1,
        }
        if board is not None:
            rec, t = board
            live = now is not None and self._live_rec(now) is not None
            sub = self._live if live else self._session
            snap = sub.snapshot if sub is not None else None
            base["session"] = session_state(
                rec, moment(rec, t), live=live, simulated=bool(snap and snap.simulated)
            )
        return base

    def _live_error(self) -> str | None:
        if self._live is None:
            return None
        error = self._live.status().last_error
        if error and ("rejected" in error or "refused" in error):
            return "LOGIN REJECTED"
        return error

    def health(self) -> HealthStatus:
        problem = self._live_problem or self._live_error()
        if self.config.live_timing and problem:
            return HealthStatus.degraded(f"live timing: {problem.lower()}")
        return HealthStatus.ok()

    # -- rendering -----------------------------------------------------------------------

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        problem = (self._live_problem or self._live_error()) if self.config.live_timing else None
        if problem in ("NO LOGIN", "LOGIN REJECTED"):
            body = draw_page(canvas, ctx, style, title="F1 live timing", context="Paid service")
            draw_page_notice(
                canvas,
                style,
                body,
                problem,
                ["Check the OpenF1 account in Settings and its subscription."],
            )
            return
        live = self._live_rec(ctx.now)
        if live or self._tr.state != "stopped":
            self._native_race(canvas, ctx, live)
            return
        data = Freshness.of(self._season, ctx.now)
        snap = self._season.snapshot if self._season else None
        if not snap:
            body = draw_page(canvas, ctx, style, title="F1 season", data=data)
            draw_page_data_notice(canvas, style, body, data)
            return
        season = snap.value
        pages = self._season_pages(season, ctx.now)
        if not pages:
            body = draw_page(
                canvas, ctx, style, title=f"F1 {season.year}", data=data, updated=snap.fetched_at
            )
            draw_page_notice(canvas, style, body, "No scheduled sessions")
            return
        screen, page = pages[self.page(ctx, self.config.page_seconds, len(pages))]
        nxt = next_session(season, ctx.now)
        title, context, footer = self._season_frame(
            screen, season, nxt, ctx.preferences, compact=False
        )
        body = draw_page(
            canvas,
            ctx,
            style,
            title=title,
            context=context,
            footer=footer,
            data=data,
            updated=snap.fetched_at,
        )
        if nxt and screen in {"countdown", "map", "timetable"}:
            native.weekend(canvas, ctx, body, nxt, screen)
        else:
            limit = self.config.standings_rows
            if screen == "drivers":
                rows = driver_rows(season, limit)
            elif screen == "constructors":
                rows = constructor_rows(season, limit)
            elif season.last_result:
                rows = result_rows(season.last_result)
            else:
                rows = []
            native.standings(canvas, style, body, rows, screen, page=page)

    def _native_race(self, canvas: Canvas, ctx: RenderContext, live: Recording | None) -> None:
        style = style_for(ctx)
        sub = self._live if live else self._session
        data = Freshness.of(sub, ctx.now)
        board = self._board(ctx.now)
        if not board:
            body = draw_page(canvas, ctx, style, title="F1 replay", data=data)
            draw_page_data_notice(canvas, style, body, data)
            return
        rec, t = board
        speed = 1.0 if live else self._tr.speed
        now = moment(rec, t, card_window=CARD_SECONDS * speed)
        outline = outline_for(circuit_key=rec.session.circuit_key)
        mode = "LIVE" if live else self._mode_label(self._tr)
        if not live and mode not in {"REPLAY", "PAUSED"}:
            mode = f"REPLAY {mode}"
        footer, _ = ticker(now, rec)
        if not live and (wait := self._tr.starts_in(ctx.now)) > 0:
            footer = f"Sync delay · data in {wait:.0f}s"
        elif self._tr.pending:
            footer = "Starting"
        body = draw_page(
            canvas,
            ctx,
            style,
            title=rec.session.meeting_name
            if style.eink and canvas.width < canvas.height
            else short_name(rec.session.meeting_name),
            context=f"{mode} {lap_text(now)}",
            status=STATUS_RULE[now.status],
            footer=footer,
            data=data,
            updated=sub.snapshot.fetched_at if sub and sub.snapshot else None,
        )
        if self.config.cards and now.card is not None:
            native.race_card(canvas, style, body, now.card.text)
            return
        slots = self._race_slots(outline)
        pages = board_pages(len(now.cars), top=self.config.rows == "top", compact=False)
        # Keep every leaderboard page reachable even when the circuit interrupts.
        cycle = slots * max(1, 2 * (pages - 1))
        pos = self.page(ctx, self.config.page_seconds, len(cycle))
        if cycle[pos] == "map" and outline:
            cars = self._cars.snapshot.value if self._cars and self._cars.snapshot else None
            if cars and cars.session_key != rec.session.session_key:
                cars = None
            native.circuit(canvas, style, body, outline, now=now, cars=cars)
            return
        index = board_page(cycle[:pos].count("board"), pages)
        native.leaderboard(
            canvas,
            style,
            body,
            now,
            index,
            to_leader=self.config.gap == "leader",
            started=now.t >= rec.start,
        )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        compact = frame_layout(canvas.width, canvas.height).compact
        problem = self._live_problem or self._live_error() if self.config.live_timing else None
        if problem in ("NO LOGIN", "LOGIN REJECTED"):
            body = draw_frame(canvas, ctx, title="F1 LIVE", context="PAID", rule=CAUTION)
            detail = (
                ["ADD OPENF1 LOGIN", "SETTINGS > API CREDENTIALS"]
                if problem == "NO LOGIN"
                else ["CHECK OPENF1 LOGIN", "PAID SUBSCRIPTION NEEDED"]
            )
            if compact:
                detail = ["OPEN SETTINGS" if problem == "NO LOGIN" else "CHECK SETTINGS"]
            draw_notice(canvas, body, problem, detail, color=CAUTION)
            return
        if self._live_rec(ctx.now) is not None or self._tr.state != "stopped":
            self._render_race(canvas, ctx, compact=compact)
            return
        self._render_season(canvas, ctx, compact=compact)

    # -- race (replay or live) -------------------------------------------------------------

    def _render_race(self, canvas: Canvas, ctx: RenderContext, *, compact: bool) -> None:
        live = self._live_rec(ctx.now)
        sub = self._live if live is not None else self._session
        data = Freshness.of(sub, ctx.now)
        board = self._board(ctx.now)
        if board is None:
            state = self._tr.state
            context = (
                {"playing": "PLAY", "paused": "PAUSE", "stopped": "STOP"}[state]
                if compact
                else state.upper()
            )
            body = draw_frame(canvas, ctx, title="F1 REPLAY", context=context, data=data)
            draw_data_notice(canvas, body, data)
            return
        rec, t = board
        tr = self._tr
        speed = 1.0 if live is not None else tr.speed
        now = moment(rec, t, card_window=CARD_SECONDS * speed)
        outline = outline_for(circuit_key=rec.session.circuit_key)
        mode = "LIVE" if live is not None else self._mode_label(tr)
        title = short_name(rec.session.meeting_name)
        if rec.session.session_name != "Race":
            title += " SPRINT"
        context = f"{mode} {lap_text(now)}"
        if compact:  # the lap matters most; the SIM tag may take the context's place
            title, context = lap_text(now), mode
        footer, footer_color = ticker(now, rec)
        pending = tr.pending
        if live is None and (wait := tr.starts_in(ctx.now)) > 0:
            footer, footer_color = f"SYNC DELAY: DATA IN {wait:.0f}S", LABEL
        elif pending:
            footer, footer_color = "STARTING", LABEL
        body = draw_frame(
            canvas,
            ctx,
            title=title,
            context=context,
            rule=STATUS_RULE[now.status],
            footer=footer,
            footer_color=footer_color,
            data=data,
        )
        layout = frame_layout(canvas.width, canvas.height)
        if now.status is TrackStatus.FINISHED and data.has_data and layout.rule_y is not None:
            draw_chequered_rule(canvas, layout.rule_y)
        if self.config.cards and now.card is not None:
            draw_card(canvas, body, now.card, now, compact=compact)
            return
        self._draw_race_body(canvas, body, rec, now, outline=outline, wall=ctx.now, compact=compact)

    def _draw_race_body(
        self,
        canvas: Canvas,
        body: Rect,
        rec: Recording,
        now: RaceMoment,
        *,
        outline: Outline | None,
        wall: datetime,
        compact: bool,
    ) -> None:
        """The leaderboard page or the map, by page slot."""
        slots = self._race_slots(outline)
        k = int(wall.timestamp() // self.config.page_seconds)
        if slots[k % len(slots)] == "map" and outline is not None:
            cars = self._cars.snapshot.value if self._cars and self._cars.snapshot else None
            if cars is not None and cars.session_key != rec.session.session_key:
                cars = None
            note = "CARS LOADING" if cars is None and self._cars is not None else None
            draw_race_map(canvas, body, outline, now, cars, compact=compact, note=note)
            return
        seen = (k // len(slots)) * slots.count("board") + slots[: k % len(slots)].count("board")
        top = self.config.rows == "top"
        pages = board_pages(len(now.cars), top=top, compact=compact)
        page = 0 if top else board_page(seen, pages)
        to_leader = self.config.gap == "leader"
        started = now.t >= rec.start
        if compact:
            draw_compact_board(canvas, body, now, page, to_leader=to_leader, started=started)
        else:
            draw_board(canvas, body, now, page, to_leader=to_leader, top=top, started=started)

    def _race_slots(self, outline: Outline | None) -> list[str]:
        every = self.config.map_every
        if every == 0 or outline is None:
            return ["board"]
        return ["board"] * every + ["map"]

    def _mode_label(self, tr: transport.Transport) -> str:
        if tr.state == "paused":
            return "PAUSED"
        return "REPLAY" if tr.speed == 1 else f"{tr.speed:g}X"

    # -- season ----------------------------------------------------------------------------

    def _season_pages(self, season: Season, now: datetime) -> list[Page]:
        pages: list[Page] = []
        nxt = next_session(season, now)
        limit = self.config.standings_rows
        for screen in self.config.screens:
            count = self._screen_pages(screen, season, nxt, limit)
            pages += [(screen, i) for i in range(count)]
        return pages

    def _screen_pages(
        self, screen: Screen, season: Season, nxt: NextSession | None, limit: int
    ) -> int:
        if screen in ("countdown", "timetable"):
            return 1 if nxt is not None else 0
        if screen == "drivers":
            return table_pages(min(limit, len(season.drivers))) if season.drivers else 0
        if screen == "constructors":
            return table_pages(min(limit, len(season.constructors))) if season.constructors else 0
        if screen == "result":
            result = season.last_result
            return table_pages(min(RESULT_ROWS, len(result.entries))) if result else 0
        race = nxt.race if nxt else None
        return 1 if race is not None and outline_for(race.circuit_id) is not None else 0

    def _render_season(self, canvas: Canvas, ctx: RenderContext, *, compact: bool) -> None:
        data = Freshness.of(self._season, ctx.now)
        snap = self._season.snapshot if self._season is not None else None
        if snap is None:
            body = draw_frame(canvas, ctx, title="F1", context="UNOFFICIAL", data=data)
            draw_data_notice(canvas, body, data)
            return
        season = snap.value
        pages = self._season_pages(season, ctx.now)
        if not pages:
            body = draw_frame(canvas, ctx, title=f"F1 {season.year}", data=data)
            draw_notice(canvas, body, "SEASON OVER", [f"SEE YOU IN {season.year + 1}"])
            return
        screen, page = pages[page_index(ctx.now, self.config.page_seconds, len(pages))]
        nxt = next_session(season, ctx.now)
        prefs = ctx.preferences
        title, context, footer = self._season_frame(screen, season, nxt, prefs, compact=compact)
        body = draw_frame(
            canvas, ctx, title=title, context=context, footer=footer, data=data, rule=ACCENT
        )
        limit = self.config.standings_rows
        if screen == "countdown" and nxt is not None:
            draw_countdown(canvas, body, nxt, ctx.now, prefs, compact=compact)
        elif screen == "timetable" and nxt is not None:
            draw_timetable(canvas, body, nxt.race, ctx.now, prefs, compact=compact)
        elif screen == "drivers":
            draw_ranked(canvas, body, driver_rows(season, limit), page, compact=compact)
        elif screen == "constructors":
            draw_ranked(canvas, body, constructor_rows(season, limit), page, compact=compact)
        elif screen == "result" and season.last_result is not None:
            draw_ranked(canvas, body, result_rows(season.last_result), page, compact=compact)
        elif screen == "map" and nxt is not None:
            outline = outline_for(nxt.race.circuit_id)
            if outline is not None:
                draw_circuit(canvas, body, outline, _map_lines(nxt, prefs), compact=compact)

    @staticmethod
    def _season_frame(
        screen: Screen,
        season: Season,
        nxt: NextSession | None,
        prefs: Preferences,
        *,
        compact: bool,
    ) -> tuple[str, str, str]:
        after = f"R{season.standings_round}" if season.standings_round else ""
        if not compact and after:
            after = f"AFTER {after}"
        rounds = len(season.races)
        if screen in ("countdown", "timetable", "map") and nxt is not None:
            race = nxt.race
            title = short_name(race.name)
            if screen == "countdown":
                context = f"NEXT {nxt.session.name}" if not compact else nxt.session.name
            elif screen == "timetable":
                context = f"R{race.round}/{rounds}"
            else:
                context = "CIRCUIT" if not compact else "MAP"
            start = race.start
            if start is None:
                return title, context, f"ROUND {race.round} OF {rounds}"
            day, clock = local_day_time(start, prefs)
            return title, context, f"RACE {day} {clock} {zone_name(start, prefs)}"
        if screen == "drivers":
            return "DRIVERS", after, f"{season.year} STANDINGS  JOLPICA F1"
        if screen == "constructors":
            return "TEAMS", after, f"{season.year} STANDINGS  JOLPICA F1"
        result = season.last_result
        name = short_name(result.name) if result else ""
        return "RESULT", f"R{result.round}" if result else "", f"{name}  JOLPICA F1"


def _map_lines(nxt: NextSession, prefs: Preferences) -> list[tuple[str, RGB]]:
    race = nxt.race
    lines: list[tuple[str, RGB]] = [
        (f"ROUND {race.round}", LABEL),
        (race.locality.upper(), team_colour()),
    ]
    if race.start is not None:
        day, clock = local_day_time(race.start, prefs)
        lines.append((f"{day} {clock}", LABEL))
    return lines


def season_state(season: Season, simulated: bool, fetched_at: datetime) -> dict[str, Any]:  # noqa: FBT001
    def when(at: datetime | None) -> str | None:
        return at.isoformat() if at is not None else None

    nxt = next_session(season, fetched_at)
    return {
        "year": season.year,
        "simulated": simulated,
        "fetched_at": fetched_at.isoformat(),
        "next_session": None
        if nxt is None
        else {
            "round": nxt.race.round,
            "race": nxt.race.name,
            "session": nxt.session.name,
            "start": when(nxt.session.start),
            "under_way": nxt.under_way,
        },
        "races": [
            {
                "round": r.round,
                "name": r.name,
                "circuit_id": r.circuit_id,
                "country": r.country,
                "sessions": [{"name": s.name, "start": when(s.start)} for s in r.sessions],
            }
            for r in season.races
        ],
        "standings_round": season.standings_round,
        "drivers": [
            {
                "position": d.position,
                "code": d.code,
                "team": d.team,
                "points": d.points,
                "wins": d.wins,
            }
            for d in season.drivers
        ],
        "constructors": [
            {"position": c.position, "team": c.name, "points": c.points, "wins": c.wins}
            for c in season.constructors
        ],
        "last_result": None
        if season.last_result is None
        else {
            "round": season.last_result.round,
            "race": season.last_result.name,
            "classification": [
                {
                    "position": e.position_text,
                    "code": e.code,
                    "team": e.team,
                    "time": e.time,
                    "status": e.status,
                    "points": e.points,
                }
                for e in season.last_result.entries
            ],
        },
    }


def session_state(
    rec: Recording, now: RaceMoment, *, live: bool, simulated: bool
) -> dict[str, Any]:
    s = rec.session
    return {
        "live": live,
        "session_key": s.session_key,
        "name": s.meeting_name,
        "session": s.session_name,
        "year": s.year,
        "circuit": s.circuit_name,
        "simulated": simulated,
        "time": rec.time(now.t).isoformat(),
        "lap": now.lap,
        "total_laps": now.total_laps,
        "track_status": now.status.value,
        "track_status_text": STATUS_TEXT[now.status],
        "message": now.message.text if now.message else None,
        "classification": [
            {
                "position": c.position,
                "number": c.number,
                "code": c.code,
                "team": c.team,
                "gap_to_leader": c.gap,
                "interval": c.interval,
                "lap": c.lap,
                "compound": c.compound,
                "tyre_age": c.tyre_age,
                "in_pit": c.in_pit,
            }
            for c in now.cars
        ],
    }
