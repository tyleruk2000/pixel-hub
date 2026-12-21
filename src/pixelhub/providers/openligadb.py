"""Current round of community football reports, without badges or third-party media."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, RootModel

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

ATTRIBUTION = "OpenLigaDB (ODbL 1.0)"
LINK = "https://www.openligadb.de/"
BASE = "https://api.openligadb.de"
HEADERS = {"User-Agent": "PixelHub/0.1 (+https://github.com/tyleruk2000/pixel-hub/issues)"}
Score = Annotated[int, Field(strict=True, ge=0, le=999)]
Name = Annotated[str, Field(min_length=1, max_length=48)]
FULL_TIME = 2
League = Literal["bl1", "bl2", "bl3"]


class Game(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True, extra="forbid")
    home: Name
    away: Name
    home_score: Score | None = None
    away_score: Score | None = None
    status: Literal["scheduled", "live", "reported", "final", "postponed"]
    start: AwareDatetime | None = None
    period: str | None = Field(default=None, max_length=16)


class _Team(BaseModel):
    name: str = Field(alias="teamName")
    short: str | None = Field(default=None, alias="shortName")


class _Result(BaseModel):
    kind: int = Field(alias="resultTypeID")
    home: Score = Field(alias="pointsTeam1")
    away: Score = Field(alias="pointsTeam2")


class _Goal(BaseModel):
    home: Score = Field(alias="scoreTeam1")
    away: Score = Field(alias="scoreTeam2")


class _Group(BaseModel):
    round_number: int = Field(alias="groupOrderID")


class _Match(BaseModel):
    season: int = Field(alias="leagueSeason")
    group: _Group
    team1: _Team
    team2: _Team
    kickoff: AwareDatetime = Field(alias="matchDateTimeUTC")
    finished: bool = Field(alias="matchIsFinished")
    updated: datetime = Field(alias="lastUpdateDateTime")
    results: list[_Result] = Field(alias="matchResults")
    goals: list[_Goal]

    def game(self) -> Game:
        home = away = None
        result = next((r for r in self.results if r.kind == FULL_TIME), None)
        if self.finished:
            if result:
                home, away = result.home, result.away
        elif self.goals:
            goal = max(self.goals, key=lambda g: g.home + g.away)
            home, away = goal.home, goal.away
        elif self.results:
            last = self.results[-1]
            home, away = last.home, last.away
        return Game(
            home=self.team1.short or self.team1.name,
            away=self.team2.short or self.team2.name,
            start=self.kickoff,
            home_score=home,
            away_score=away,
            status="final" if self.finished else ("reported" if home is not None else "scheduled"),
        )


class SimulatedGames:
    def sample(self, now: datetime) -> tuple[Game, ...]:
        return (
            Game(
                home="Harriers",
                away="Falcons",
                home_score=3,
                away_score=2,
                status="live",
                period="2nd half",
            ),
            Game(
                home="Rovers",
                away="United",
                home_score=1,
                away_score=1,
                status="live",
                period="Half time",
            ),
            Game(
                home="City",
                away="Wanderers",
                status="scheduled",
                start=now.replace(second=0, microsecond=0) + timedelta(hours=2),
            ),
            Game(home="Tigers", away="Rangers", status="final", home_score=0, away_score=4),
        )


class OpenLiga(Provider[tuple[Game, ...]]):
    id = "openligadb"
    source = "OpenLigaDB"
    refresh_interval = timedelta(seconds=65)
    stale_after = timedelta(minutes=5)
    min_request_interval = timedelta(seconds=60)
    backoff_base = timedelta(minutes=2)
    backoff_max = timedelta(hours=4)

    def __init__(self, league: League) -> None:
        self._league = league
        self._matches: list[_Match] = []
        self._check = False

    @property
    def params(self) -> tuple[League]:
        return (self._league,)

    async def fetch(self, client: httpx.AsyncClient) -> tuple[Game, ...]:
        # Only one request per poll. A change token schedules a full fetch on
        # the *next* slot. Leave time between clients with independent jitter.
        if self._matches and self._check:
            first = self._matches[0]
            key = f"{self._league}/{first.season}/{first.group.round_number}"
            token = await get_json(
                client, f"{BASE}/getlastchangedate/{key}", RootModel[datetime], headers=HEADERS
            )
            changed = token.root != max(m.updated for m in self._matches)
        else:
            matches = await get_json(
                client,
                f"{BASE}/getmatchdata/{self._league}",
                RootModel[list[_Match]],
                headers=HEADERS,
                max_bytes=512 * 1024,
            )
            self._matches = matches.root
            changed = False
        now = datetime.now(UTC)
        pending = [
            m.kickoff
            for m in self._matches
            if not m.finished and m.kickoff > now - timedelta(hours=3)
        ]
        soon = min(pending, default=now + timedelta(hours=6)) - now
        poll = timedelta(seconds=61 + secrets.randbelow(12))
        self.refresh_interval = poll if changed else max(poll, min(soon, timedelta(hours=6)))
        self.stale_after = self.refresh_interval + timedelta(minutes=3)
        self._check = bool(pending and not changed and soon <= poll)
        return tuple(m.game() for m in self._matches)

    def simulated(self) -> SimulatedGames:
        return SimulatedGames()
