from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pixelhub.api.routes.wrapped import Year, observe
from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


def test_record_live_sources_only() -> None:
    now = datetime(2026, 3, 1, tzinfo=UTC)
    year = Year(start=now)
    live = {"fetched_at": now.isoformat(), "simulated": False}
    snapshots: dict[str, Any] = {
        "weather": {**live, "units": "imperial", "current": {"temperature": 50}},
        "aircraft": {**live, "aircraft": [{"hex": "abc"}]},
        "uk_rail": {"stations": [None, {**live, "services": [{"service_id": "123"}]}]},
    }
    observe(year, now, snapshots, ["clock", "clock", "weather"])
    observe(year, now + timedelta(minutes=5), snapshots, ["weather"])
    assert year.aircraft == year.trains == 1
    assert year.high == year.low == 10
    assert year.apps == {"clock": 2, "weather": 2}
    empty = Year(start=now)
    observe(empty, now + timedelta(days=1), snapshots, [])
    assert empty.aircraft is None
    assert empty.trains is None
    observe(empty, now, {"weather": {**snapshots["weather"], "simulated": True}}, [])
    assert empty.high is None


def test_wrapped_requires_opt_in(make_boot: Callable[..., BootConfig]) -> None:
    boot = make_boot()
    path = "/api/wrapped"
    with running(boot) as client:
        assert client.get(path).json() == {"enabled": False, "years": []}
        result = client.put(path, json={"enabled": True})
        assert result.json()["years"][0]["apps"] == {"clock": 1}
    with running(boot) as client:
        assert client.get(path).json()["enabled"]
        assert client.put(path, json={"enabled": False}).json()["years"]
        assert client.put(path, json={"enabled": False, "erase": True}).json()["years"] == []
