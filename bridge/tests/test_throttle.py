from __future__ import annotations

import pytest

from pixelhub_bridge.protocol import Sample
from pixelhub_bridge.throttle import Rates, Throttle


def s(kind: str, data: dict[str, object], at: float) -> Sample:
    return Sample("iracing", kind, data, at)  # type: ignore[arg-type]


def test_telemetry_is_capped_and_change_based_with_a_keepalive() -> None:
    throttle = Throttle(Rates(telemetry_hz=10))
    sent = [t / 100 for t in range(0, 300) if throttle.admit(s("telemetry", {"rpm": t // 5}, t / 100))]
    assert len(sent) == 30  # 3 s at 10 Hz: changing every 50 ms, capped by the rate
    quiet = Throttle(Rates(telemetry_hz=10, keepalive_s=1.0))
    times = [t / 100 for t in range(0, 300) if quiet.admit(s("telemetry", {"rpm": 1}, t / 100))]
    assert times == [0.0, 1.0, 2.0]  # unchanged: once a second, so the server knows it is alive


def test_events_always_pass_and_forget_resets_a_sim() -> None:
    throttle = Throttle()
    assert all(throttle.admit(s("event", {"type": "lap"}, 0.0)) for _ in range(5))
    assert throttle.admit(s("session", {"a": 1}, 0.0))
    assert not throttle.admit(s("session", {"a": 1}, 0.1))
    throttle.forget("iracing")
    assert throttle.admit(s("session", {"a": 1}, 0.2))


def test_rates_are_bounded() -> None:
    with pytest.raises(ValueError, match="telemetry_hz"):
        Rates(telemetry_hz=60)
    with pytest.raises(ValueError, match="standings_hz"):
        Rates(standings_hz=10)
