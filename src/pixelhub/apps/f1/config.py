"""The F1 app's settings, rendered as a form in the web UI."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pixelhub.providers.f1.openf1 import FIRST_YEAR, SessionSpec

Screen = Literal["countdown", "timetable", "drivers", "constructors", "result", "map"]
SCREENS: tuple[Screen, ...] = ("countdown", "timetable", "drivers", "constructors", "result", "map")
Playback = Literal["stopped", "playing", "paused"]
Speed = Literal[1, 2, 5, 10, 20, 60]


def _all_screens() -> list[Screen]:
    return list(SCREENS)


class F1Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screens: list[Screen] = Field(
        default_factory=_all_screens,
        min_length=1,
        description="Season screens to rotate through when no session is being replayed.",
        json_schema_extra={"uniqueItems": True},
    )
    page_seconds: int = Field(default=10, ge=3, le=120, description="Seconds per page.")
    standings_rows: int = Field(
        default=10, ge=5, le=30, description="How many drivers and teams the standings list."
    )
    playback: Playback = Field(
        default="stopped",
        description="Historical replay (free OpenF1 data). 'paused' loads the session first, "
        "so 'playing' can start in step with a recording; 'stopped' then 'playing' restarts.",
    )
    replay_season: int | None = Field(
        default=None,
        ge=FIRST_YEAR,
        le=2100,
        description=f"Season to replay ({FIRST_YEAR} onwards). Empty: the latest completed race.",
    )
    replay_round: int | None = Field(
        default=None, ge=1, le=30, description="Round to replay. Empty: that season's last one."
    )
    replay_session: Literal["race", "sprint"] = Field(default="race")
    speed: Speed = Field(default=1, description="Playback speed (times real time).")
    delay_s: int = Field(
        default=0,
        ge=-600,
        le=3600,
        description="Broadcast sync: seconds the data lags (positive) or leads (negative) "
        "playback, to line it up with a TV recording. Changing it does not reload anything.",
    )
    gap: Literal["interval", "leader"] = Field(
        default="interval", description="Leaderboard gap: to the car ahead, or to the leader."
    )
    rows: Literal["paged", "top"] = Field(
        default="paged", description="Leaderboard: page through the field, or show the top five."
    )
    map_every: int = Field(
        default=4,
        ge=0,
        le=20,
        description="During a replay, show the circuit map after this many leaderboard pages "
        "(0: never).",
    )
    car_dots: bool = Field(
        default=True,
        description="Cars on the replay map. Downloads the session's car locations once "
        "(about 50 MB over a few minutes for a race).",
    )
    cards: bool = Field(
        default=True, description="Full-screen cards for safety cars, red flags and the finish."
    )
    live_timing: bool = Field(
        default=False,
        description="LIVE TIMING REQUIRES A PAID OPENF1 SUBSCRIPTION (everything else is free). "
        "Store your OpenF1 login under Settings > API credentials as 'openf1_username' and "
        "'openf1_password'. Unverified against the paid service.",
    )
    session_alert_minutes: int = Field(
        default=10,
        ge=0,
        le=240,
        description="Raise an 'f1.session_start' event this many minutes before each session "
        "(for Automation triggers; 0: off).",
    )

    @model_validator(mode="after")
    def _round_needs_season(self) -> F1Config:
        if self.replay_round is not None and self.replay_season is None:
            raise ValueError("replay_round needs replay_season")
        return self

    @property
    def spec(self) -> SessionSpec:
        return SessionSpec(
            year=self.replay_season,
            round=self.replay_round,
            kind="Sprint" if self.replay_session == "sprint" else "Race",
        )
