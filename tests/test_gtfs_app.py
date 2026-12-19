"""Departures in the plugin lifecycle, app schema, and independent virtual displays."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from pixelhub.apps.gtfs import GtfsApp, GtfsConfig
from pixelhub.providers.gtfs import Realtime, Timetable, parse_feed
from pixelhub.sdk import RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.apiclient import hub_of, running, wait_for
from tests.test_gtfs import EPOCH, NOW, TABLE, URL, feed

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "https://user:code@example.org/feed",
        "https://example.org/key?token=abc",
        "https://localhost/x",
        "https://127.0.0.1/x",
        "file:///feed",
        "https://example.org/x#private",
    ],
)
def test_only_public_https_settings(url: str) -> None:
    with pytest.raises(ValidationError):
        GtfsConfig(source="Custom", feed_url=url, stop_id="A")


async def test_demo_requires_no_subscription() -> None:
    t = AppTester(GtfsApp(GtfsConfig()), NOW)
    await t.start()
    assert not t.subscriptions
    assert t.app.state()["simulated"]
    assert t.app.state()["departures"][0]["status"] == "estimated"
    for w, h, p in [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
    ]:
        assert t.render(w, h, profile=p).image.getbbox()


@pytest.mark.parametrize("age", [0, 121, -601])
async def test_repeated_old_or_future_feed_cannot_look_live(age: int) -> None:
    msg = feed()
    msg.header.timestamp = EPOCH - age
    msg.entity[0].trip_update.stop_time_update.add(stop_id="stop").departure.time = EPOCH + 220
    app = GtfsApp(GtfsConfig(source="Custom", stop_id="stop", feed_url=URL))
    tester = AppTester(
        app, NOW, data={Realtime.id: snapshot(parse_feed(msg.SerializeToString()), NOW)}
    )
    await tester.start()
    result = app.state()
    assert result["status"] == {0: "ok", 121: "stale", -601: "error"}[age]
    assert result["stale"] is (age > 0)
    assert len(result["departures"]) == (0 if age else 1)
    assert "example.org" not in str(result)
    await tester.stop()
    assert tester.subscriptions[Realtime.id].closed


async def test_table_required_until_available_and_expired_rows_removed() -> None:
    msg = feed()
    msg.entity[0].trip_update.stop_time_update.add(stop_id="stop").departure.delay = 20
    config = GtfsConfig(source="MassDOT", stop_id="stop")
    app = GtfsApp(config)
    tester = AppTester(app, NOW, data={Realtime.id: parse_feed(msg.SerializeToString())})
    await tester.start()
    assert not app.state()["departures"]
    tester.subscriptions[Timetable.id].set(TABLE)
    result = app.state()
    assert result["stop"] == "Centre"
    assert result["attribution"] == "MassDOT"
    assert result["departures"][0]["when"] == (NOW + timedelta(seconds=80)).isoformat()
    tester.now = NOW + timedelta(seconds=90)
    await app.update(UpdateContext(tester.now, lambda: None))
    assert not app.state()["departures"]
    await tester.stop()
    assert tester.subscriptions[Timetable.id].closed


def test_distinct_display_stops_share_the_feed(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot()) as client:
        client.put("/api/settings/data", json={"simulate": True})
        paths = []
        for stop in ("70076", "5848"):
            target = client.post(
                "/api/targets/virtual", json={"profile": "led-128x64", "name": stop}
            ).json()["id"]
            base = f"/api/targets/{target}"
            path = base + "/apps/gtfs/config"
            paths.append(path)
            response = client.put(path, json={"config": {"source": "MassDOT", "stop_id": stop}})
            assert response.status_code == 200, response.text
            assert client.put(
                base, json={"name": stop, "assignment": {"kind": "app", "app": "gtfs"}}
            ).is_success
        assert [client.get(path).json()["config"]["stop_id"] for path in paths] == ["70076", "5848"]
        assert client.get("/api/apps/gtfs").json()["config"]["source"] == "Demo"

        def counts(provider: str) -> list[int]:
            return sorted(
                s.subscribers
                for s in hub_of(client).providers.statuses()
                if s.provider_id == provider
            )

        wait_for(lambda: counts(Realtime.id) == [2])
        assert counts(Timetable.id) == [1, 1]
