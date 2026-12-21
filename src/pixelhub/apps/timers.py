"""Timers: a kitchen timer and a Pomodoro timer, controlled by app actions.

Start, pause, reset and next phase are buttons in the web UI (and on the Overview
while the app shows), ``POST /api/apps/timers/actions/<id>``, the MQTT ``set/action``
command, and a display's select (start/pause) and next inputs. The state machine is
``timer_state``; the state is kept in the app's storage, so it survives restarts.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.apps import timer_state as ts
from pixelhub.apps.hero import Group, draw_hero, draw_word
from pixelhub.apps.native import PROFILES, MinutePage
from pixelhub.render.color import AMBER, ICE, scale
from pixelhub.sdk import (
    RGB,
    ActionError,
    Align,
    AppAction,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    ColorValue,
    Preferences,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_frame,
    drop_fields,
    frame_layout,
)
from pixelhub.sdk.charts import gauge
from pixelhub.sdk.hires import Metrics, cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, clock_text, draw_page, next_minute
from pixelhub.sdk.panels import big_number, stack
from pixelhub.sdk.screen import CAUTION, FAINT, GOOD, LABEL, STALE, TEXT
from pixelhub.sdk.widgets import draw_progress

APP_ID = "timers"
ANNOUNCE_GRACE = timedelta(minutes=2)
"""A phase that ended longer ago than this when noticed raises no event."""
WORK: RGB = (235, 70, 50)
PHASE_COLORS: dict[ts.PhaseKind, RGB] = {"timer": AMBER, "work": WORK, "short": GOOD, "long": ICE}
PHASE_NAMES: dict[ts.PhaseKind, str] = {
    "timer": "TIMER",
    "work": "FOCUS",
    "short": "SHORT BREAK",
    "long": "LONG BREAK",
}
STATUS_WORDS: dict[ts.Status, str] = {
    "stopped": "READY",
    "running": "RUNNING",
    "paused": "PAUSED",
    "waiting": "PHASE DONE",
    "finished": "DONE",
}
DIM = 0.4
STORAGE_KEY = "timer"


class TimersConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: ts.Mode = Field(default="timer", description="Kitchen timer or Pomodoro")
    label: str = Field(default="TIMER", max_length=12, description="Header of the kitchen timer")
    timer_minutes: float = Field(default=10, ge=0.25, le=1440, description="Kitchen timer length")
    work_minutes: int = Field(default=25, ge=1, le=180, description="Pomodoro focus phase")
    short_break_minutes: int = Field(default=5, ge=1, le=60)
    long_break_minutes: int = Field(default=15, ge=1, le=120)
    cycles: int = Field(default=4, ge=1, le=8, description="Focus phases before a long break")
    auto_advance: bool = Field(
        default=True, description="Start the next Pomodoro phase by itself; off: wait for start"
    )
    color: ColorValue = Field(default=TEXT, description="Digit colour")

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:  # noqa: ANN401 - raw stored JSON
        """Before app actions the timer was driven by a ``command`` field."""
        return drop_fields(data, "command")

    def plan(self) -> ts.Plan:
        return ts.Plan(
            self.mode,
            self.timer_minutes * 60,
            self.work_minutes * 60,
            self.short_break_minutes * 60,
            self.long_break_minutes * 60,
            self.cycles,
            self.auto_advance,
        )


def _clock(seconds: float) -> list[Group]:
    whole = int(seconds + 0.999)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    groups = [Group(f"{minutes:02d}", "MIN"), Group(f"{secs:02d}", "SEC")]
    if hours:
        groups.insert(0, Group(f"{hours:02d}", "HRS"))
    return groups


def _mmss(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes:02d}:{secs:02d}"


class TimersApp(MinutePage[TimersConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id=APP_ID,
        name="Timers",
        description="Kitchen timer and Pomodoro with start, pause, reset and next-phase "
        "buttons (here, on the Overview, over MQTT, and select/next on a touch display). "
        "Keeps time across restarts. Raises 'timer.finished' and 'pomodoro.phase': add an "
        "event trigger with this app as source to flash the display (it also keeps the app "
        "running).",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=("..###..", "...#...", ".#####.", "#..#..#", "#..##.#", "#.....#", ".#####."),
        min_width=32,
        min_height=16,
        refresh_interval=1.0,
        frame_interval=1.0,
        actions=(
            AppAction(id="start", label="Start", icon="play", when="can_start", input="select"),
            AppAction(id="pause", label="Pause", icon="pause", when="can_pause", input="select"),
            AppAction(id="reset", label="Reset", icon="reset", when="can_reset"),
            AppAction(id="next", label="Next phase", icon="next", when="can_skip", input="next"),
        ),
    )
    Config = TimersConfig

    def __init__(self, config: TimersConfig) -> None:
        super().__init__(config)
        self._plan = config.plan()
        self._ctx: AppContext | None = None
        self._timer = ts.initial(self._plan)
        self._checked: datetime | None = None
        """Up to when phase ends have been announced."""
        self._state: dict[str, Any] = {}
        # Until start() reads the stored timer: a stopped one (any time will do), so the
        # actions offered before the app first runs are its "ready" ones.
        self._refresh(datetime.fromtimestamp(0, UTC))

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._timer = ts.adopt(ts.from_json(ctx.storage.get(STORAGE_KEY)), self._plan)
        self._refresh(ctx.now)

    async def stop(self) -> None:
        self._ctx = None

    async def on_action(self, action_id: str, ctx: AppContext) -> None:
        transition = {
            "start": ts.start,
            "pause": ts.pause,
            "reset": lambda _state, plan, _now: ts.initial(plan),
            "next": ts.next_phase,
        }.get(action_id)
        if transition is None or (action_id == "next" and self.config.mode != "pomodoro"):
            raise ActionError(f"no timer action {action_id!r}")
        self._timer = transition(self._timer, self._plan, ctx.now)
        self._checked = ctx.now  # phases skipped by the action are not announced
        ctx.storage.set(STORAGE_KEY, ts.to_json(self._timer))
        self._refresh(ctx.now)

    async def update(self, ctx: UpdateContext) -> None:
        since = self._checked or ctx.now
        for phase, end in ts.phase_ends(self._timer, self._plan, since, ctx.now):
            if ctx.now - end <= ANNOUNCE_GRACE:
                self._announce(phase, end)
        self._checked = ctx.now
        self._refresh(ctx.now)

    def _refresh(self, now: datetime) -> None:
        v = ts.view(self._timer, self._plan, now)
        self._state = {
            "mode": self.config.mode,
            "status": v.status,
            "phase": v.kind,
            "phase_index": v.phase,
            "remaining_s": round(v.remaining),
            "length_s": round(v.length),
            "ends_at": v.ends_at.isoformat() if v.ends_at else None,
            "can_start": v.status != "running",
            "can_pause": v.status == "running",
            "can_reset": v.status != "stopped",
            "can_skip": self.config.mode == "pomodoro",
        }

    def _announce(self, phase: int, end: datetime) -> None:
        if self._ctx is None:
            return
        plan = self._plan
        if plan.mode == "timer":
            self._ctx.emit_event(
                "timer.finished",
                f"{self.config.label.upper() or 'TIMER'} DONE",
                detail=f"{_mmss(plan.timer)} TIMER",
                priority="high",
                dedupe_key=f"timer:{end.isoformat()}",
            )
            return
        following = plan.kind(phase + 1)
        title = {"work": "BACK TO FOCUS", "short": "SHORT BREAK", "long": "LONG BREAK"}
        self._ctx.emit_event(
            "pomodoro.phase",
            title.get(following, "POMODORO"),
            detail=f"{PHASE_NAMES[plan.kind(phase)]} DONE",
            dedupe_key=f"pomodoro:{end.isoformat()}",
        )

    def state(self) -> dict[str, Any]:
        return dict(self._state)

    def next_change(self, ctx: RenderContext) -> datetime | None:
        if ctx.profile is not RenderProfile.EINK:
            return None
        end = ts.view(self._timer, self._plan, ctx.now).ends_at
        return min(next_minute(ctx.now), end) if end else next_minute(ctx.now)

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        v = ts.view(self._timer, self._plan, ctx.now)
        pomo = self.config.mode == "pomodoro"
        title = PHASE_NAMES[v.kind].title() if pomo else self.config.label or "Timer"
        tone = style.good if v.status in {"finished", "waiting"} else style.accent
        body = draw_page(
            canvas,
            ctx,
            style,
            title=title,
            context=STATUS_WORDS[v.status],
            status=tone,
            footer=f"Focus · {self._done_in_cycle(v)} / {self._plan.cycles} done"
            if pomo
            else "Kitchen timer",
        )
        dial, details = stack(body, [1.0, 1.55], vertical=m.tall, gap=m.gap)
        radius = min(dial.width, dial.height) * 0.43
        fraction = v.fraction
        remaining = v.remaining
        if style.eink:
            # Anchor the reading to the minute, but recognise a start or phase
            # transition immediately even when it falls between minute ticks.
            if v.ends_at:
                as_of = ctx.now.replace(second=0, microsecond=0)
                remaining = min(v.length, (v.ends_at - as_of).total_seconds())
            fraction = 1 - remaining / v.length
        gauge(
            canvas,
            style,
            dial.x + dial.width / 2,
            dial.y + dial.height / 2,
            radius,
            fraction=fraction,
            color=tone,
            sweep=285,
        )
        big_number(
            canvas,
            style,
            dial.inset(dial.width // 4),
            f"{math.floor(fraction * 100 + 1e-9)}%",
            max_size=m.em * 3,
            align=Align.CENTER,
        )
        reading, caption = stack(details, [1.0, m.em * 2], gap=m.gap)
        text = ":".join(g.value for g in _clock(v.remaining))
        if style.eink:
            text = f"{math.ceil(remaining / 60)} min"
        if v.status in {"finished", "waiting"}:
            text = "Done"
        big_number(
            canvas,
            style,
            reading,
            text,
            max_size=m.em * 8,
            color=style.signal(self.config.color),
            align=Align.CENTER,
        )
        if v.ends_at:
            hint = f"Ends at {clock_text(v.ends_at, ctx)}"
        elif v.status == "waiting":
            hint = "Next · " + PHASE_NAMES[self._plan.kind(v.phase + 1)].title()
        else:
            hint = {"finished": "Time is up", "paused": "Paused", "stopped": "Press start"}.get(
                v.status, ""
            )
        draw_fitted(
            canvas,
            style,
            caption.x + caption.width // 2,
            caption.y + cap(m.em),
            hint,
            width=caption.width,
            size=m.em,
            color=style.muted,
            align=Align.CENTER,
        )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, ctx)
            apply_burn_in_shift(canvas, ctx)
            return
        v = ts.view(self._timer, self._plan, ctx.now)
        pomodoro = self.config.mode == "pomodoro"
        compact = frame_layout(canvas.width, canvas.height).compact
        title = PHASE_NAMES[v.kind] if pomodoro else self.config.label.upper() or "TIMER"
        context = STATUS_WORDS[v.status]
        if pomodoro and compact:
            context = f"{self._done_in_cycle(v) + (v.kind == 'work')}/{self._plan.cycles}"
        body = draw_frame(
            canvas,
            ctx,
            title=title,
            context=context,
            rule=self._rule(v, ctx.now),
            footer=self._footer(v, ctx.preferences),
        )
        bar_height = 1 if compact else 2
        bar = Rect(body.x, body.bottom - bar_height, body.width, bar_height)
        hero = Rect(body.x, body.y, body.width, body.height - bar_height - 1).inset(1, 0)
        if v.status == "finished":
            blink = int(ctx.now.timestamp()) % 2 == 0
            draw_word(canvas, hero.inset(4, 2), "DONE", GOOD if blink else scale(GOOD, DIM))
        else:
            ink = self.config.color if v.status == "running" else scale(self.config.color, 0.55)
            draw_hero(canvas, hero, _clock(v.remaining), ink, LABEL, labels=not compact)
        color = {"paused": CAUTION, "finished": GOOD}.get(v.status, PHASE_COLORS[v.kind])
        if pomodoro and not compact:
            bar = self._draw_cycle_dots(canvas, bar, v)
        draw_progress(canvas, bar, v.fraction, color)

    def _done_in_cycle(self, v: ts.View) -> int:
        """Focus phases completed in the current cycle."""
        position = v.phase % (2 * self._plan.cycles)
        done = (position + 1) // 2
        if v.kind == "work" and v.status == "waiting":
            done += 1
        return done

    def _draw_cycle_dots(self, canvas: Canvas, bar: Rect, v: ts.View) -> Rect:
        """Completed focus phases as dots right of the bar; returns the shortened bar."""
        cycles = self._plan.cycles
        done = self._done_in_cycle(v)
        pitch = 4
        width = cycles * pitch - 2
        left = bar.right - width
        for i in range(cycles):
            current = i == done and v.kind == "work" and v.status in {"running", "paused"}
            ink = WORK if i < done else (scale(WORK, 0.55) if current else FAINT)
            canvas.rect(left + i * pitch, bar.y, 2, bar.height, ink, filled=True)
        return Rect(bar.x, bar.y, bar.width - width - 4, bar.height)

    def _rule(self, v: ts.View, now: datetime) -> RGB:
        if v.status == "stopped":
            return STALE
        if v.status == "paused":
            return CAUTION
        if v.status in {"finished", "waiting"} and int(now.timestamp()) % 2:
            return FAINT
        return PHASE_COLORS[v.kind] if self.config.mode == "pomodoro" else GOOD

    def _footer(self, v: ts.View, preferences: Preferences) -> str:
        plan = self._plan
        if v.status == "finished":
            return f"OVER BY {_mmss(v.over)}"
        if v.status == "waiting":
            return f"START FOR {PHASE_NAMES[plan.kind(v.phase + 1)]}"
        if v.status == "stopped":
            what = f"{_mmss(v.length)} {'FOCUS' if plan.mode == 'pomodoro' else 'TIMER'}"
            return f"{what} - PRESS START"
        if v.status == "paused":
            return f"PAUSED - {_mmss(v.remaining)} LEFT"
        ends = preferences.localize(v.ends_at) if v.ends_at else None
        until = f"ENDS {ends:%H:%M}" if ends else ""
        if plan.mode == "pomodoro":
            nxt = PHASE_NAMES[plan.kind(v.phase + 1)]
            return f"{until}  NEXT {nxt}" if plan.auto_advance else until
        return until
