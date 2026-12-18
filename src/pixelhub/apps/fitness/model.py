"""Summaries of imported activities. Calendar boundaries follow the hub time zone."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from pixelhub.sdk import Preferences


class FitnessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    push_key: str = Field(
        default="",
        pattern="^(?:[a-z0-9][a-z0-9_-]{0,31})?$",
        title="Activity push key ID",
        description="Create a push key in Settings and send your own Strava TCX exports "
        "using the Fitness importer.",
    )
    goal_km: float = Field(
        default=0,
        ge=0,
        le=10000,
        multiple_of=0.01,
        title="Weekly distance goal (km)",
        description="Zero hides the goal.",
    )
    goal_minutes: int = Field(default=0, ge=0, le=10080, title="Weekly time goal (minutes)")
    race_name: str = Field(default="Race day", min_length=1, max_length=24)
    race_date: str = Field(
        default="", description="Optional race day in the hub time zone, YYYY-MM-DD."
    )
    simulate: bool = Field(
        default=False, description="Preview offline sample activities labelled SIM."
    )

    @field_validator("race_date")
    @classmethod
    def _date(cls, value: str) -> str:
        return date.fromisoformat(value).isoformat() if value else ""


class Activity(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    at: AwareDatetime
    sport: Literal["Run", "Ride", "Other"]
    metres: float = Field(strict=True, ge=0, le=10_000_000)
    seconds: float = Field(strict=True, ge=0, le=10_000_000)


class Import(BaseModel):
    model_config = ConfigDict(extra="forbid")
    activities: list[Activity] = Field(min_length=1, max_length=80)


@dataclass(frozen=True, slots=True)
class Session:
    day: str
    sport: str
    distance_km: float
    duration_seconds: int


@dataclass(frozen=True, slots=True)
class Week:
    week_start: str = ""
    distance_km: float | None = None
    duration_seconds: int | None = None
    sessions: int | None = None
    recent: tuple[Session, ...] = ()
    goal_percent: float | None = None
    time_percent: float | None = None
    race_days: int | None = None
    simulated: bool = False
    updated: str | None = None


def _demo(now: datetime) -> list[Activity]:
    return [
        Activity(at=now - timedelta(days=day), sport=sport, metres=distance, seconds=seconds)
        for day, sport, distance, seconds in (
            (0, "Run", 7200, 2120),
            (1, "Ride", 16400, 2460),
            (3, "Run", 5000, 1395),
        )
    ]


def summarise(
    now: datetime,
    prefs: Preferences,
    config: FitnessConfig,
    activities: list[Activity],
    *,
    updated: datetime | None = None,
    simulated: bool = False,
) -> Week:
    today = prefs.localize(now).date()
    monday = today - timedelta(days=today.weekday())
    if simulated:
        activities = _demo(now)
        updated = now
    if any(a.at > (updated or now) for a in activities) or len({a.at for a in activities}) != len(
        activities
    ):
        activities = []
    recent = sorted(activities, key=lambda a: a.at, reverse=True)
    week = [a for a in recent if prefs.localize(a.at).date() >= monday]
    distance = sum(a.metres for a in week) / 1000 if week else None
    duration = round(sum(a.seconds for a in week)) if week else None
    days = (date.fromisoformat(config.race_date) - today).days if config.race_date else -1
    return Week(
        week_start=monday.isoformat(),
        distance_km=distance,
        duration_seconds=duration,
        sessions=len(week) or None,
        recent=tuple(
            Session(
                prefs.localize(a.at).date().isoformat(), a.sport, a.metres / 1000, round(a.seconds)
            )
            for a in recent[:3]
        ),
        goal_percent=round(distance * 100 / config.goal_km, 1)
        if distance is not None and config.goal_km
        else None,
        time_percent=round(duration * 100 / (60 * config.goal_minutes), 1)
        if duration is not None and config.goal_minutes
        else None,
        race_days=days if days >= 0 else None,
        simulated=simulated,
        updated=updated.isoformat() if updated and recent else None,
    )
