"""The iRacing adapter and normaliser against the pure-Python SDK fake."""

from __future__ import annotations

from typing import Any

import pytest

from pixelhub_bridge.fakes import FakeIrsdk
from pixelhub_bridge.sources import iracing_normalise as norm
from pixelhub_bridge.sources.base import SourceLostError
from pixelhub_bridge.sources.iracing import IRacingSource
from pixelhub_bridge.synth import PIT_LAP, PLAYER_IDX, RaceStint

RACE = RaceStint()


def vars_get(values: dict[str, Any]) -> norm.Get:
    return values.get


def test_invalid_markers_become_none() -> None:
    data = norm.telemetry(
        vars_get(
            {
                "Speed": 50.0,
                "Gear": 4,
                "RPM": 7000.0,
                "LapLastLapTime": -1.0,
                "LapBestLapTime": 0.0,
                "LapDeltaToBestLap": 0.4,
                "LapDeltaToBestLap_OK": False,
                "SessionTimeRemain": 604800.0,
                "SessionLapsRemainEx": 32767,
                "SessionFlags": 0x8 | 0x100,
                "PlayerCarInPitStall": False,
                "LFwearM": 0.5,
            }
        )
    )
    assert data["lap_last_s"] is None and data["lap_best_s"] is None
    assert data["delta_best_s"] is None
    assert data["session_time_remain_s"] is None and data["session_laps_remain"] is None
    assert data["session_flags"] == 0x108
    assert data["tyres"] is None  # only in the stall
    assert data["track_surface"] == -1  # not reported


def test_tyres_only_in_the_stall_outer_first() -> None:
    values: dict[str, object] = {"PlayerCarInPitStall": True}
    for corner in ("LF", "RF", "LR", "RR"):
        for i, side in enumerate("LMR"):
            values[f"{corner}wear{side}"] = 0.5 + i / 10
            values[f"{corner}tempC{side}"] = 80.0 + i
    tyres = norm.telemetry(vars_get(values))["tyres"]
    assert tyres["lf"]["wear_pct"] == [50.0, 60.0, 70.0]  # L is the outside of a left tyre
    assert tyres["rf"]["wear_pct"] == [70.0, 60.0, 50.0]  # R is the outside of a right tyre
    assert tyres["rr"]["temp_c"] == [82.0, 81.0, 80.0]


def test_session_info_yaml() -> None:
    session = norm.session(RACE.session_info(), 2)
    assert session["track_name"] == "Road Atlanta"
    assert session["track_length_km"] == 4.09
    assert session["session_type"] == "Race" and session["session_laps"] == 16
    assert session["session_time_s"] is None  # "unlimited"
    assert session["incident_limit"] == 17
    assert (session["shift_first_rpm"], session["shift_rpm"]) == (7200.0, 8800.0)
    assert session["wind_kph"] == 7.6
    player = next(d for d in session["drivers"] if d["is_player"])
    assert player["car_idx"] == PLAYER_IDX and player["licence"] == "A 3.41"
    assert player["class_color"] == "#ffda59" and player["licence_color"] == "#0153db"
    pace = next(d for d in session["drivers"] if d["car_idx"] == 0)
    assert pace["is_pace_car"]
    other = norm.session(RACE.session_info(), 0)
    assert other["session_type"] == "Practice" and other["session_time_s"] == 600.0
    assert norm._colour("0xFFDA59") == "#ffda59" and norm._colour(True) is None


def test_adapter_lifecycle_and_samples() -> None:
    now = [0.0]
    sdk = FakeIrsdk(RACE, lambda: now[0], start_at=1.0)
    source = IRacingSource(lambda: sdk)
    assert source.available() == (True, "test SDK")
    assert not source.open()  # not running yet
    now[0] = 2.0
    assert source.open()
    samples = source.read(2.0)
    kinds = [s.kind for s in samples]
    assert kinds[:3] == ["session", "telemetry", "standings"]
    standings = next(s for s in samples if s.kind == "standings").data["cars"]
    assert 0 not in {c["car_idx"] for c in standings}  # the pace car is left out
    assert len(standings) == 20 and sdk.freezes == 1 and sdk.frozen is None
    assert [s.kind for s in source.read(2.1)] == ["session", "telemetry"]  # standings at 2 Hz
    now[0] = RACE.duration + 5
    with pytest.raises(SourceLostError):
        source.read(now[0])
    source.close()


def test_pit_and_lap_events() -> None:
    now = [0.0]
    source = IRacingSource(lambda: FakeIrsdk(RACE, lambda: now[0]))
    assert source.open()
    events: list[dict[str, Any]] = []
    t = 0.0
    while t < 260:
        now[0] = t
        events += [s.data for s in source.read(t) if s.kind == "event"]
        t += 0.1
    types = [e["type"] for e in events]
    assert types == ["lap", "lap", "pit_entry", "lap", "pit_exit"]
    assert events[2]["lap"] == PIT_LAP
    assert events[0]["lap_time_s"] == pytest.approx(81.29, abs=0.05)
