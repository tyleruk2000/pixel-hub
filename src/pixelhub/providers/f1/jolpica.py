"""The F1 season from the Jolpica F1 API (the Ergast-compatible successor).

Four small documents per refresh from ``https://api.jolpi.ca/ergast/f1``:
the season schedule with every session time, driver standings, constructor
standings and the last race's result. No key; 4 requests/s burst and 500/hour
sustained for anonymous use; data CC BY-NC-SA 4.0 (non-commercial, credit
Jolpica). Refreshed hourly: 4 requests an hour. See docs/data-sources.md.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from importlib import resources
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

BASE = "https://api.jolpi.ca/ergast/f1"
ATTRIBUTION = "Schedule and results: Jolpica F1 API (CC BY-NC-SA 4.0)"
ATTRIBUTION_URL = "https://github.com/jolpica/jolpica-f1"

SESSION_FIELDS: tuple[tuple[str, str], ...] = (
    ("FirstPractice", "FP1"),
    ("SecondPractice", "FP2"),
    ("ThirdPractice", "FP3"),
    ("SprintQualifying", "SQ"),
    ("Sprint", "SPRINT"),
    ("Qualifying", "QUALI"),
)
"""Jolpica field -> short session name. The race itself is ``RACE``."""


# -- the model -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SessionTime:
    name: str
    """``FP1``, ``FP2``, ``FP3``, ``SQ``, ``SPRINT``, ``QUALI`` or ``RACE``."""
    start: datetime | None
    """None if Jolpica gives a date without a time (shown as the date only)."""
    day: datetime
    """Midnight UTC of the session's date."""


@dataclass(frozen=True, slots=True)
class Race:
    round: int
    name: str
    circuit_id: str
    circuit_name: str
    locality: str
    country: str
    sessions: tuple[SessionTime, ...]
    """In time order, ending with the race."""

    @property
    def start(self) -> datetime | None:
        return self.sessions[-1].start if self.sessions else None


@dataclass(frozen=True, slots=True)
class DriverStanding:
    position: int | None
    code: str
    name: str
    team: str
    constructor_id: str
    points: float
    wins: int


@dataclass(frozen=True, slots=True)
class ConstructorStanding:
    position: int | None
    constructor_id: str
    name: str
    points: float
    wins: int


@dataclass(frozen=True, slots=True)
class ResultEntry:
    position: int | None
    position_text: str
    """``1`` ... or ``R`` (retired), ``D`` (disqualified), ``W`` (withdrawn)."""
    code: str
    team: str
    constructor_id: str
    grid: int | None
    laps: int | None
    status: str
    time: str | None
    """Winner's race time, else the gap (``+0.639``); None when not classified on time."""
    points: float


@dataclass(frozen=True, slots=True)
class RaceResult:
    round: int
    name: str
    circuit_id: str
    entries: tuple[ResultEntry, ...]


@dataclass(frozen=True, slots=True)
class Season:
    year: int
    races: tuple[Race, ...]
    standings_round: int | None
    drivers: tuple[DriverStanding, ...]
    constructors: tuple[ConstructorStanding, ...]
    last_result: RaceResult | None

    def next_race(self, now: datetime) -> Race | None:
        """The first race whose race session has not finished (two hours after the start)."""
        for race in self.races:
            start = race.start or race.sessions[-1].day + timedelta(days=1)
            if start + timedelta(hours=2) > now:
                return race
        return None

    def race(self, round_: int) -> Race | None:
        return next((r for r in self.races if r.round == round_), None)


# -- wire format ---------------------------------------------------------------------------


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class _When(_Wire):
    date: str
    time: str | None = None


class _Location(_Wire):
    locality: str = ""
    country: str = ""


class _Circuit(_Wire):
    circuit_id: str = Field(alias="circuitId")
    circuit_name: str = Field(default="", alias="circuitName")
    location: _Location = Field(default_factory=_Location, alias="Location")


class _Driver(_Wire):
    code: str | None = None
    family_name: str = Field(default="", alias="familyName")
    permanent_number: str | None = Field(default=None, alias="permanentNumber")


class _Constructor(_Wire):
    constructor_id: str = Field(alias="constructorId")
    name: str = ""


class _Time(_Wire):
    time: str | None = None


class _Result(_Wire):
    position: str | None = None
    position_text: str = Field(default="", alias="positionText")
    points: str = "0"
    driver: _Driver = Field(alias="Driver")
    constructor: _Constructor = Field(alias="Constructor")
    grid: str | None = None
    laps: str | None = None
    status: str = ""
    time: _Time | None = Field(default=None, alias="Time")


class _Race(_Wire):
    season: str
    round: str
    race_name: str = Field(alias="raceName")
    circuit: _Circuit = Field(alias="Circuit")
    date: str
    time: str | None = None
    results: list[_Result] = Field(default_factory=list, alias="Results")


class _RaceTable(_Wire):
    season: str | None = None
    races: list[dict[str, Any]] = Field(alias="Races")


class _DriverStanding(_Wire):
    position: str | None = None
    points: str = "0"
    wins: str = "0"
    driver: _Driver = Field(alias="Driver")
    constructors: list[_Constructor] = Field(default_factory=list, alias="Constructors")


class _ConstructorStanding(_Wire):
    position: str | None = None
    points: str = "0"
    wins: str = "0"
    constructor: _Constructor = Field(alias="Constructor")


class _StandingsList(_Wire):
    season: str
    round: str
    driver_standings: list[_DriverStanding] = Field(
        default_factory=list, alias="DriverStandings"
    )
    constructor_standings: list[_ConstructorStanding] = Field(
        default_factory=list, alias="ConstructorStandings"
    )


class _StandingsTable(_Wire):
    lists: list[_StandingsList] = Field(alias="StandingsLists")


class _MRData(_Wire):
    race_table: _RaceTable | None = Field(default=None, alias="RaceTable")
    standings_table: _StandingsTable | None = Field(default=None, alias="StandingsTable")


class Envelope(_Wire):
    mr_data: _MRData = Field(alias="MRData")


# -- building ------------------------------------------------------------------------------


def _int(text: str | None) -> int | None:
    try:
        return int(text) if text not in (None, "") else None
    except ValueError:
        return None


def _float(text: str | None) -> float:
    try:
        return float(text or 0)
    except ValueError:
        return 0.0


def _when(date: str, time: str | None, name: str) -> SessionTime:
    day = datetime.fromisoformat(date).replace(tzinfo=UTC)
    start = None
    if time:
        start = datetime.fromisoformat(f"{date}T{time.replace('Z', '+00:00')}")
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
    return SessionTime(name, start, day)


def _race(raw: dict[str, Any]) -> Race:
    race = _Race.model_validate(raw)
    sessions = [
        _when(when.date, when.time, name)
        for field, name in SESSION_FIELDS
        if field in raw
        for when in (_When.model_validate(raw[field]),)
    ]
    sessions.sort(key=lambda s: s.start or s.day)
    sessions.append(_when(race.date, race.time, "RACE"))
    return Race(
        round=int(race.round),
        name=race.race_name,
        circuit_id=race.circuit.circuit_id,
        circuit_name=race.circuit.circuit_name,
        locality=race.circuit.location.locality,
        country=race.circuit.location.country,
        sessions=tuple(sessions),
    )


def _code(driver: _Driver) -> str:
    return (driver.code or driver.family_name[:3] or driver.permanent_number or "---").upper()


def build_season(schedule: Envelope, drivers: Envelope, teams: Envelope, last: Envelope) -> Season:
    table = schedule.mr_data.race_table
    races = tuple(_race(r) for r in table.races) if table else ()
    year = int(table.season) if table and table.season else 0
    driver_list = _standings(drivers)
    team_list = _standings(teams)
    result = None
    last_table = last.mr_data.race_table
    if last_table and last_table.races:
        raw = _Race.model_validate(last_table.races[0])
        result = RaceResult(
            round=int(raw.round),
            name=raw.race_name,
            circuit_id=raw.circuit.circuit_id,
            entries=tuple(
                ResultEntry(
                    position=_int(r.position),
                    position_text=r.position_text,
                    code=_code(r.driver),
                    team=r.constructor.name,
                    constructor_id=r.constructor.constructor_id,
                    grid=_int(r.grid),
                    laps=_int(r.laps),
                    status=r.status,
                    time=r.time.time if r.time else None,
                    points=_float(r.points),
                )
                for r in raw.results
            ),
        )
    return Season(
        year=year,
        races=races,
        standings_round=_int(driver_list.round) if driver_list else None,
        drivers=tuple(
            DriverStanding(
                position=_int(d.position),
                code=_code(d.driver),
                name=d.driver.family_name,
                team=d.constructors[-1].name if d.constructors else "",
                constructor_id=d.constructors[-1].constructor_id if d.constructors else "",
                points=_float(d.points),
                wins=_int(d.wins) or 0,
            )
            for d in (driver_list.driver_standings if driver_list else [])
        ),
        constructors=tuple(
            ConstructorStanding(
                position=_int(c.position),
                constructor_id=c.constructor.constructor_id,
                name=c.constructor.name,
                points=_float(c.points),
                wins=_int(c.wins) or 0,
            )
            for c in (team_list.constructor_standings if team_list else [])
        ),
        last_result=result,
    )


def _standings(envelope: Envelope) -> _StandingsList | None:
    table = envelope.mr_data.standings_table
    return table.lists[0] if table and table.lists else None


def parse_season(schedule: str, drivers: str, teams: str, last: str) -> Season:
    """Build from recorded response bodies (tests, the simulation)."""
    return build_season(*(Envelope.model_validate_json(body) for body in (schedule, drivers, teams, last)))


# -- simulation ----------------------------------------------------------------------------


@cache
def recorded_season() -> Season:
    """The 2026 season as recorded on 2026-11-29 (bundled, trimmed)."""
    text = resources.files("pixelhub.providers.f1").joinpath("data/season_sim.json").read_text()
    raw = json.loads(text)
    return parse_season(*(json.dumps(raw[k]) for k in ("schedule", "drivers", "teams", "last")))


SIM_ANCHOR_ROUND = 22
"""The recorded race the simulated season is shifted around (whole weeks)."""


def _shift(season: Season, delta: timedelta) -> Season:
    def move(s: SessionTime) -> SessionTime:
        return replace(s, start=s.start + delta if s.start else None, day=s.day + delta)

    return replace(
        season,
        races=tuple(replace(r, sessions=tuple(move(s) for s in r.sessions)) for r in season.races),
    )


class SimulatedSeason:
    """The recorded season moved by whole weeks so that its round 22 weekend is always
    the next one: countdowns and timetables show every state, deterministically."""

    def sample(self, now: datetime) -> Season:
        season = recorded_season()
        anchor = season.race(SIM_ANCHOR_ROUND)
        if anchor is None or anchor.start is None:
            return season
        first = anchor.sessions[0].start or anchor.sessions[0].day
        # The previous race finishes about a week before ``first``: shift so that ``now``
        # falls between the previous race and the end of the anchor weekend.
        weeks = (now - (first - timedelta(days=5))) // timedelta(days=7)
        return _shift(season, timedelta(days=7 * weeks))


# -- the provider --------------------------------------------------------------------------


class JolpicaSeason(Provider[Season]):
    id = "jolpica"
    refresh_interval = timedelta(hours=1)
    stale_after = timedelta(hours=6)
    timeout = timedelta(seconds=30)
    backoff_base = timedelta(seconds=60)
    source = "api.jolpi.ca"
    pause = 0.3
    """Seconds between the four requests (tests set 0)."""

    async def fetch(self, client: httpx.AsyncClient) -> Season:
        # Sequential: well inside the 4 requests/s burst limit.
        bodies = []
        for path in ("current", "current/driverstandings", "current/constructorstandings"):
            bodies.append(await get_json(client, f"{BASE}/{path}.json", Envelope))
            await asyncio.sleep(self.pause)
        bodies.append(await get_json(client, f"{BASE}/current/last/results.json", Envelope))
        return build_season(*bodies)

    def simulated(self) -> SimulatedSeason:
        return SimulatedSeason()
