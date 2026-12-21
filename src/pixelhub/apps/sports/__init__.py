"""Scoreboard for a local league feed or a public Bundesliga match day."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError

from pixelhub.apps.native import PROFILES, RotatingPage, lettering, paper_time
from pixelhub.apps.sports.match import Goal, celebrate, countdown, new_goal
from pixelhub.providers.openligadb import ATTRIBUTION, LINK, Game, League, OpenLiga, SimulatedGames
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_data_notice,
    draw_frame,
    draw_notice,
    load_font,
)
from pixelhub.sdk.hires import Metrics, Style, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    clock_text,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import HCell, HCol, panel, stack, table
from pixelhub.sdk.screen import CAUTION, TEXT, WIDE_MARGIN_MIN_WIDTH, fit_text
from pixelhub.sdk.sources import (
    CUSTOM_FILE,
    CUSTOM_HTTP,
    SOURCE_ID_PATTERN,
    WEBHOOK,
    CustomSourceRef,
)

_GAMES = TypeAdapter(tuple[Game, ...])
MAX_GAMES = 32
LIVE_MAX_AGE = timedelta(minutes=5)


class SportsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    league: League | None = Field(
        default=None,
        description="Select Bundesliga 1, 2 or 3 for community scores from OpenLigaDB. "
        "Leave empty to use a custom source.",
    )
    source_id: str = Field(
        default="scores",
        pattern=SOURCE_ID_PATTERN,
        title="Custom source ID",
        description="A saved webhook, JSON file or HTTP JSON source containing a games list.",
    )
    team: str = Field(
        default="",
        max_length=48,
        description="Show only teams containing this text. Leave empty for every game.",
    )
    celebrate_goals: bool = Field(
        default=True,
        description="Celebrate a one-goal rise for eight seconds. Turn off for other sports.",
    )
    seconds_per_game: int = Field(default=12, ge=5, le=120)
    simulate: bool = Field(default=False, description="Show SIM games offline.")


def _score(n: int | None) -> str:
    return str(n) if n is not None else "--"


def _status(game: Game, ctx: RenderContext, *, stale: bool) -> str:
    if game.status == "live" and stale:
        return "Last score"
    if game.status == "scheduled" and game.start:
        if game.start <= ctx.now:
            return "Awaiting score"
        if game.start - ctx.now < timedelta(days=1):
            return "In " + countdown(game.start, ctx.now)
        day = ctx.preferences.localize(game.start)
        return f"{day:%d/%m} {clock_text(game.start, ctx)}"
    return game.status.title()


def _games(value: JsonValue) -> tuple[Game, ...] | None:
    games = value.get("games") if isinstance(value, dict) else None
    if not isinstance(games, list) or len(games) > MAX_GAMES:
        return None
    try:
        return _GAMES.validate_python(games)
    except ValidationError:
        return None


class SportsApp(RotatingPage[SportsConfig]):
    manifest = AppManifest(
        id="sports",
        name="Sports match centre",
        category=AppCategory.SPORT,
        description="Live scores from your feed or community football reports from OpenLigaDB. "
        "Scores may be delayed.",
        version="1.1.0",
        author="PixelHub",
        profiles=PROFILES,
        min_width=64,
        min_height=32,
        icon_art=(".#####.", "#######", "#.#.#.#", ".#####.", "...#...", "...#...", ".#####."),
        frame_interval=0.25,
        refresh_interval=5,
        required_providers=(OpenLiga.id, CUSTOM_HTTP, CUSTOM_FILE, WEBHOOK),
        attribution=ATTRIBUTION,
        attribution_url=LINK,
    )
    Config = SportsConfig

    def __init__(self, config: SportsConfig) -> None:
        super().__init__(config)
        self._simulate = config.simulate
        self._source: DataSubscription[JsonValue] | None = None
        self._league: DataSubscription[tuple[Game, ...]] | None = None
        self._games: tuple[Game, ...] = ()
        self._data = Freshness(DataState.WAITING)
        self._goal: Goal | None = None
        self._now: datetime | None = None
        self._updated: datetime | None = None
        self._notice = ""

    async def start(self, ctx: AppContext) -> None:
        self._simulate = self.config.simulate or ctx.all_simulated
        if self._simulate:
            return
        if self.config.league:
            self._league = ctx.subscribe(OpenLiga(self.config.league), render_on_change=False)
        else:
            try:
                self._source = ctx.subscribe_source(
                    CustomSourceRef(source=self.config.source_id), render_on_change=False
                )
            except (LookupError, ValueError, RuntimeError):
                self._source = None

    async def stop(self) -> None:
        if self._source:
            self._source.close()
            self._source = None
        if self._league:
            self._league.close()
            self._league = None
        self._games = ()
        self._updated = None
        self._goal = None
        self._now = None
        self._data = Freshness(DataState.WAITING)

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now
        previous = self._games if self._fresh() else ()
        fetched = self._updated
        self._read(ctx)
        if not self._fresh() or not self.config.celebrate_goals:
            self._goal = None
            return
        if self._goal and (not self._goal.active(ctx.now) or self._goal.game not in self._games):
            self._goal = None
        if fetched and self._updated and fetched < self._updated <= fetched + LIVE_MAX_AGE:
            self._goal = new_goal(previous, self._games, ctx.now) or self._goal

    def _fresh(self) -> bool:
        return (
            self._data.state == DataState.OK and not self._data.simulated and not self._data.error
        )

    def _read(self, ctx: UpdateContext) -> None:
        sub = self._league or self._source
        snap = sub.snapshot if sub else None
        self._data = Freshness.of(sub, ctx.now)
        self._updated = snap.fetched_at if snap else None
        self._notice = ""
        self._games = ()
        if self._simulate or (snap and snap.simulated):
            self._data = Freshness(DataState.OK, simulated=True)
            self._updated = ctx.now.replace(second=0, microsecond=0)
            games = SimulatedGames().sample(ctx.now)
        elif self._source and self._source.snapshot:
            result = _games(self._source.snapshot.value)
            if result is None:
                self._notice = "Check game data"
                self._data = Freshness(DataState.ERROR)
                self._updated = None
                return
            games = result
        elif self._league and self._league.snapshot:
            games = self._league.snapshot.value
        else:
            if not sub:
                self._notice = "Set score feed"
            return
        if (
            snap
            and not snap.simulated
            and any(g.status in {"live", "reported"} for g in games)
            and snap.age(ctx.now) > LIVE_MAX_AGE
        ):
            self._data = Freshness(DataState.STALE, snap.age(ctx.now))
        team = self.config.team.strip().casefold()
        selected = [g for g in games if team in g.home.casefold() or team in g.away.casefold()]
        order = {"live": 0, "reported": 1, "scheduled": 2, "final": 3, "postponed": 4}
        self._games = tuple(sorted(selected, key=lambda g: order[g.status]))
        if not self._games:
            self._notice = "Team not found" if games else "No games"

    @property
    def stale(self) -> bool:
        return self._data.state is DataState.STALE

    def state(self) -> dict[str, Any]:
        return {
            "goal": self._goal.team if self._goal else None,
            "countdowns": [
                countdown(game.start, self._now)
                if self._now
                and game.start
                and game.start > self._now
                and game.status == "scheduled"
                else None
                for game in self._games
            ],
            "games": [game.model_dump(mode="json") for game in self._games],
            "league": self.config.league,
            "simulated": self._data.simulated,
            "stale": self.stale,
            "invalid": self._notice == "Check game data",
            "notice": self._notice or None,
            "fetched_at": self._updated.isoformat() if self._updated else None,
            "attribution": ATTRIBUTION if self._league else None,
            "attribution_url": LINK if self._league else None,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if self._goal and self._goal.active(ctx.now) and ctx.profile != RenderProfile.EINK:
            celebrate(canvas, ctx, self._goal, league=bool(self._league))
            return
        ctx = paper_time(ctx)
        index = self.page(ctx, self.config.seconds_per_game, len(self._games))
        game = self._games[index] if self._games else None
        title = self.config.league.upper() if self.config.league else "Sport"
        status = _status(game, ctx, stale=self.stale) if game else ""
        context = f"{index + 1}/{len(self._games)}" if game else ""
        detail = ["Select a league or source"] if self._notice == "Set score feed" else []
        if ctx.profile is RenderProfile.MATRIX:
            footer = "OpenLigaDB" if self._league else (game.period if game else None)
            body = draw_frame(
                canvas,
                ctx,
                title=status.upper() or title.upper(),
                context=context,
                footer=fit_text(
                    (footer or title).upper(),
                    load_font("4x6"),
                    canvas.width - (22 if self._data.simulated else 4),
                ),
                data=self._data,
            )
            if self._notice:
                draw_notice(canvas, body, self._notice.upper(), ["APP SETTINGS"])
            elif game:
                _led(canvas, body, game)
            else:
                draw_data_notice(canvas, body, self._data)
            return
        style = style_for(ctx)
        body = draw_page(
            canvas,
            ctx,
            style,
            title="Scoreboard",
            context=f"{title}  {context}",
            footer=ATTRIBUTION if self._league else "Team scores",
            data=self._data,
            updated=self._updated,
        )
        if self._notice:
            draw_page_notice(canvas, style, body, self._notice, detail)
        elif game:
            self._page(canvas, style, body, ctx, index=index, status=status)
        else:
            draw_page_data_notice(canvas, style, body, self._data)
        apply_burn_in_shift(canvas, ctx)

    def _page(
        self,
        canvas: Canvas,
        style: Style,
        body: Rect,
        ctx: RenderContext,
        *,
        index: int,
        status: str,
    ) -> None:
        m = Metrics.of(canvas.width, canvas.height)
        game = self._games[index]
        others = [g for i, g in enumerate(self._games) if i != index]
        hero = body
        if others:
            hero, board = stack(body, [1.2, 1.0], gap=m.gap, vertical=not m.wide)
            columns = [HCol(1.1), HCol(1.0, Align.CENTER), HCol(1.1, Align.RIGHT)]
            rows: list[list[str | HCell]] = [
                [
                    g.home,
                    HCell(
                        f"{_score(g.home_score)} : {_score(g.away_score)}"
                        if g.home_score is not None or g.away_score is not None
                        else "--",
                        "strong",
                    ),
                    g.away,
                ]
                for g in others
            ]
            if board.width >= m.em * 18:
                columns.append(HCol(1.6, Align.RIGHT))
                for row, g in zip(rows, others, strict=True):
                    row.append(_status(g, ctx, stale=self.stale))
            size = max(m.label_for(style), min(m.em * 2, board.width // 25, board.height // 6))
            table(canvas, style, board, columns, rows, size=size)
        inner = panel(canvas, style, hero)
        label, scores, teams = stack(inner, [1.0, 2.9, 1.3], gap=m.gap // 2)
        info = "  ·  ".join(filter(None, [status, game.period]))
        lettering(
            canvas,
            style,
            label,
            [info],
            limit=m.em * 2,
            color=style.good if not self.stale and game.status == "live" else style.muted,
        )
        for box, text in zip(
            stack(teams, [1.0, 1.0], vertical=False, gap=m.gap), (game.home, game.away), strict=True
        ):
            lettering(canvas, style, box, [text], limit=m.em * 2)
        left, right = stack(scores, [1.0, 1.0], vertical=False)
        for side, score in ((left, game.home_score), (right, game.away_score)):
            lettering(canvas, style, side, [_score(score)], limit=m.em * 6)
        canvas.vline(right.x, scores.y, scores.height, style.border)


def _led(canvas: Canvas, body: Rect, game: Game) -> None:
    compact = body.height < 2 * load_font("10x20").line_height or body.width < WIDE_MARGIN_MIN_WIDTH
    for row, name, score in zip(
        body.rows(2), (game.home, game.away), (game.home_score, game.away_score), strict=True
    ):
        font = load_font("5x8" if compact else "7x13B")
        digit = load_font("6x10" if compact else "10x20")
        canvas.text(
            row.x,
            row.y + (row.height - font.line_height) // 2,
            fit_text(name.upper(), font, row.width - digit.text_width("888") - 4),
            font,
            TEXT,
        )
        canvas.text(
            row.right,
            row.y + (row.height - digit.line_height) // 2,
            _score(score),
            digit,
            CAUTION,
            align=Align.RIGHT,
        )
