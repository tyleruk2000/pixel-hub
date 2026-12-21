"""Countdown and transient goals from two consecutive scoreboards."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil

from pixelhub.apps.native import lettering
from pixelhub.providers.openligadb import Game
from pixelhub.sdk import Align, Canvas, Rect, RenderContext, RenderProfile, load_font
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import CAUTION, GOOD, TEXT, fit_text

COMPACT = 32
GOAL_TIME = timedelta(seconds=8)
MINUTES_PER_HOUR = 60
MINUTES_PER_DAY = 1440


def countdown(start: datetime, now: datetime) -> str:
    minutes = ceil((start - now).total_seconds() / 60)
    if minutes >= MINUTES_PER_DAY:
        days, left = divmod(minutes, MINUTES_PER_DAY)
        return f"{days}d {left // 60}h"
    if minutes >= MINUTES_PER_HOUR:
        hours, left = divmod(minutes, 60)
        return f"{hours}h {left:02d}m"
    return f"{minutes}m"


@dataclass(frozen=True)
class Goal:
    game: Game
    team: str
    at: datetime

    def active(self, now: datetime) -> bool:
        return self.at <= now < self.at + GOAL_TIME


def new_goal(previous: tuple[Game, ...], games: tuple[Game, ...], now: datetime) -> Goal | None:
    for game in games:
        if game.status not in {"live", "reported"}:
            continue
        # Match only the same fixture. A duplicate fixture without a start is ambiguous.
        matches = [
            g for g in games if (g.home, g.away, g.start) == (game.home, game.away, game.start)
        ]
        if len(matches) != 1:
            continue
        before = [
            g for g in previous if (g.home, g.away, g.start) == (game.home, game.away, game.start)
        ]
        if len(before) != 1 or before[0].status not in {"live", "reported"}:
            continue
        old = before[0]
        if old.home_score is None or old.away_score is None:
            continue
        if game.home_score == old.home_score + 1 and game.away_score == old.away_score:
            return Goal(game, game.home, now)
        if game.away_score == old.away_score + 1 and game.home_score == old.home_score:
            return Goal(game, game.away, now)
    return None


def celebrate(canvas: Canvas, ctx: RenderContext, goal: Goal, *, league: bool) -> None:
    """Reserve the centre for the scoring team and the home-away score."""
    w, h = canvas.width, canvas.height
    tick = int((ctx.now - goal.at).total_seconds() * 4)
    unit = max(1, min(w, h) // 64)
    colours = [CAUTION, GOOD, (62, 175, 255), (237, 88, 153)]
    for i in range(50):
        x = (i * i * 19 + tick * 3) % max(1, w // 6)
        y = (i * 37 + tick * (i % 3 + 1) * unit) % h
        canvas.rect(x if i % 2 else w - x - unit, y, unit, 2 * unit, colours[i % 4], filled=True)
    score = f"{goal.game.home_score} - {goal.game.away_score}"
    if ctx.profile == RenderProfile.MATRIX:
        small = load_font("4x6" if h <= COMPACT else "6x10")
        big = load_font("6x10" if h <= COMPACT else "10x20")
        canvas.text(w // 2, 1, "GOAL!", small, GOOD, align=Align.CENTER)
        canvas.text(
            w // 2,
            h // 2 - big.line_height // 2,
            fit_text(goal.team.upper(), big, 2 * w // 3),
            big,
            TEXT,
            align=Align.CENTER,
        )
        canvas.text(w // 2, h - small.line_height - 1, score, small, CAUTION, align=Align.CENTER)
    else:
        style = style_for(ctx)
        m = Metrics.of(w, h)
        title, team, result, caption = stack(Rect(w // 6, 0, 2 * w // 3, h), [1.0, 1.8, 1.4, 0.65])
        lettering(canvas, style, title, ["GOAL!"], limit=m.em * 3, color=GOOD)
        lettering(canvas, style, team, [goal.team], limit=m.em * 5)
        lettering(canvas, style, result, [score], limit=m.em * 4, color=CAUTION)
        lettering(canvas, style, caption, ["OpenLigaDB" if league else "Home • Away"], limit=m.em)
