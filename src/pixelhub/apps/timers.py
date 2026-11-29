"""Timers: a kitchen timer and a Pomodoro timer, controlled from the settings form.

See ``timer_state`` for how the ``command`` field drives the state across saves.
"""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.apps import timer_state as ts
from pixelhub.apps.hero import Group, draw_hero, draw_word
from pixelhub.render.color import AMBER, ICE, scale
from pixelhub.sdk import (
    RGB,
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    ColorValue,
    Preferences,
    Rect,
    RenderContext,
    UpdateContext,
    draw_frame,
    frame_layout,
)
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

_tokens = itertools.count(1)


class TimersConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: ts.Command = Field(
        default="stop",
        description="Save to apply. start: run or resume (begins the next Pomodoro phase, "
        "restarts a finished timer); pause: freeze; stop: reset; restart: from the "
        "beginning on every save.",
    )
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


class TimersApp(AppPlugin[TimersConfig]):
    manifest = AppManifest(
        id=APP_ID,
        name="Timers",
        description="Kitchen timer and Pomodoro, controlled from these settings: choose a "
        "command and save. A start/stop button on the display and in the UI arrives with the "
        "planned app-actions API. Raises 'timer.finished' and 'pomodoro.phase': add an event "
        "trigger with this app as source to flash the display (it also keeps the app running).",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.UTILITIES,
        icon_art=("..###..", "...#...", ".#####.", "#..#..#", "#..##.#", "#.....#", ".#####."),
        min_width=32,
        min_height=16,
        refresh_interval=1.0,
        frame_interval=1.0,
    )
    Config = TimersConfig

    def __init__(self, config: TimersConfig) -> None:
        super().__init__(config)
        self._token = next(_tokens)
        self._plan = config.plan()
        self._ctx: AppContext | None = None
        self._state: dict[str, Any] = {}

    def _current(self, now: datetime) -> ts.TimerState:
        """The stored state, with this instance's command applied (without storing it)."""
        return ts.reconcile(ts.load(APP_ID), self._plan, self.config.command, self._token, now)

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        ts.save(APP_ID, self._current(ctx.now))

    async def stop(self) -> None:
        self._ctx = None

    async def update(self, ctx: UpdateContext) -> None:
        state = self._current(ctx.now)
        ts.save(APP_ID, state)
        since = ts.checked(APP_ID) or ctx.now
        for phase, end in ts.phase_ends(state, self._plan, since, ctx.now):
            if ctx.now - end <= ANNOUNCE_GRACE:
                self._announce(phase, end)
        ts.mark_checked(APP_ID, ctx.now)
        v = ts.view(state, self._plan, ctx.now)
        self._state = {
            "mode": self.config.mode,
            "status": v.status,
            "phase": v.kind,
            "phase_index": v.phase,
            "remaining_s": round(v.remaining),
            "length_s": round(v.length),
            "ends_at": v.ends_at.isoformat() if v.ends_at else None,
            "command": self.config.command,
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

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        v = ts.view(self._current(ctx.now), self._plan, ctx.now)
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
            return f"{what} - SET START TO RUN"
        if v.status == "paused":
            return f"PAUSED - {_mmss(v.remaining)} LEFT"
        ends = preferences.localize(v.ends_at) if v.ends_at else None
        until = f"ENDS {ends:%H:%M}" if ends else ""
        if plan.mode == "pomodoro":
            nxt = PHASE_NAMES[plan.kind(v.phase + 1)]
            return f"{until}  NEXT {nxt}" if plan.auto_advance else until
        return until
