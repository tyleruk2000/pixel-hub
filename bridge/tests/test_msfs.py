"""SimConnect: data packing, the adapter on the fake simulator, touchdown detection."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from pixelhub_bridge.fakes import FakeSimConnect
from pixelhub_bridge.sources import simconnect as sc
from pixelhub_bridge.sources.base import SourceLostError
from pixelhub_bridge.sources.msfs import (
    MAIN_DATUMS,
    TEXT_DATUMS,
    MsfsSource,
    TouchdownDetector,
    telemetry,
    transponder,
)
from pixelhub_bridge.synth import TOUCHDOWN_FPM, ShortHop

FLIGHT = ShortHop()


def test_native_loader_rejects_non_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(OSError, match="SimConnect requires Windows"):
        sc.CtypesSimConnect(Path("SimConnect.dll"))


def test_pack_and_unpack_round_trip() -> None:
    values: dict[str, object] = {d.key: (7 if d.datatype == sc.INT32 else 1.5) for d in MAIN_DATUMS}
    values |= {d.key: "EGJB" for d in TEXT_DATUMS}
    assert sc.decode(sc.encode(values, MAIN_DATUMS), 0, MAIN_DATUMS) == {
        d.key: values[d.key] for d in MAIN_DATUMS
    }
    packed = sc.encode(values, TEXT_DATUMS)
    assert len(packed) == 256 + 64 * (len(TEXT_DATUMS) - 1)  # no padding between fields
    assert sc.decode(packed, 0, TEXT_DATUMS)["next_wp"] == "EGJB"


def test_transponder_is_bco16_and_normalising_never_invents() -> None:
    assert transponder(0x7000) == "7000" and transponder(0x1200) == "1200"
    assert transponder(0x1288) is None and transponder(None) is None
    data = telemetry({"lat": 10.0, "lon": 190.0, "gps_plan": 0, "com1": 50.0}, {}, paused=False)
    assert data["lon"] == -170.0
    assert data["gps"]["next_waypoint"] is None and data["gps"]["waypoint_distance_nm"] is None
    assert data["radios"]["com1_mhz"] is None
    assert data["fuel_flow_gph"] is None  # no engines reported


def test_touchdown_from_the_sims_touchdown_velocity_then_vertical_speed() -> None:
    detector = TouchdownDetector()
    air = {"on_ground": 0, "vs_fpm": -300.0, "ias_kt": 130.0, "g": 1.0}
    assert detector.feed(air, 0.0) is None
    event = detector.feed({**air, "on_ground": 1, "touchdown_fps": 2.5, "g": 1.3}, 0.05)
    assert event is not None and event["type"] == "touchdown"
    assert event["fpm"] == -150 and event["g"] == 1.3
    assert detector.feed({**air, "on_ground": 0}, 0.5) is None  # a bounce, not a take-off
    assert detector.feed({**air, "on_ground": 1}, 0.6) is None  # within the bounce window
    fallback = TouchdownDetector()
    fallback.feed({**air, "vs_fpm": -210.0}, 0.0)
    assert fallback.feed({**air, "on_ground": 1, "touchdown_fps": 0.0}, 0.1)["fpm"] == -210  # type: ignore[index]
    takeoff = TouchdownDetector()
    takeoff.feed({"on_ground": 1, "ias_kt": 110.0}, 0.0)
    assert takeoff.feed({"on_ground": 0, "ias_kt": 112.0}, 0.1)["type"] == "takeoff"  # type: ignore[index]


def test_adapter_reads_the_fake_simulator_end_to_end() -> None:
    now = [0.0]
    sim = FakeSimConnect(FLIGHT, lambda: now[0], start_at=1.0)
    source = MsfsSource(lambda: sim)
    assert not source.open()  # nothing running
    now[0] = 1.5
    assert source.open()
    assert set(sim.events.values()) == {"Pause", "Sim"}
    assert [n for n, _, _ in sim.definitions[2]][:3] == [
        "PLANE LATITUDE",
        "PLANE LONGITUDE",
        "PLANE ALTITUDE",
    ]
    samples = source.read(1.5)
    assert source.version() == "11.0"
    by_kind: dict[str, Any] = {s.kind: s.data for s in samples}
    assert by_kind["session"]["atc_id"] == "G-PHUB"
    assert by_kind["telemetry"]["on_ground"] is True
    assert by_kind["telemetry"]["radios"]["transponder"] == "7000"
    events = []
    t = 1.5
    while t < FLIGHT.duration + 2:
        now[0] = t
        try:
            events += [s.data for s in source.read(t) if s.kind == "event"]
        except SourceLostError:
            break
        t += 0.05
    else:
        pytest.fail("the simulator never closed")
    assert [e["type"] for e in events] == ["takeoff", "touchdown"]
    assert events[1]["fpm"] == TOUCHDOWN_FPM
