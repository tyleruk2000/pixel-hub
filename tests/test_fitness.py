"""Imported sessions only. No GPS, owner credentials or activity titles."""

from __future__ import annotations

import json
import runpy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from pixelhub.apps.fitness import FitnessApp, FitnessConfig
from pixelhub.integrations.custom.push import PushFeed, PushIn, normalise
from pixelhub.integrations.custom.webhooks import WebhookStore
from pixelhub.integrations.settings import PushSource
from pixelhub.sdk import Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester
from tests.apiclient import running
from tests.fakes import FakeClock
from tests.golden import assert_golden

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
LOCAL = Preferences(timezone=ZoneInfo("America/New_York"))
DATA = [
    {"at": "2026-12-14T02:00:00Z", "sport": "Ride", "metres": 50000, "seconds": 7300},
    {"at": "2026-12-14T05:00:00Z", "sport": "Run", "metres": 5000, "seconds": 1390},
    {"at": "2026-12-16T10:00:00Z", "sport": "Run", "metres": 8250, "seconds": 2400},
]


def test_tcx_scrubs_private_data_and_sums_laps(tmp_path: Path) -> None:
    converter = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "tools/fitness/import_tcx.py")
    )
    path = tmp_path / "morning.tcx"
    text = """<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
    <Activities><Activity Sport="Running"><Id>2026-12-14T05:00:00Z</Id>
    <Lap><TotalTimeSeconds>700</TotalTimeSeconds><DistanceMeters>2000</DistanceMeters>
    <Track><Trackpoint><DistanceMeters>123</DistanceMeters><Position>private</Position></Trackpoint></Track></Lap>
    <Lap><TotalTimeSeconds>690</TotalTimeSeconds><DistanceMeters>3000</DistanceMeters></Lap>
    <Notes>private</Notes></Activity></Activities></TrainingCenterDatabase>"""
    path.write_text(text)
    payload = converter["convert"]([path, path])
    assert payload["activities"] == [{**DATA[1], "at": "2026-12-14T05:00:00+00:00"}]
    assert "private" not in json.dumps(payload)
    PushIn(data=payload)
    for bad in [
        text.replace("690", "nan"),
        text.replace("690", "-1"),
        "<!DOCTYPE x>" + text,
        text.replace("Running", "Unknown"),
    ]:
        path.write_text(bad)
        with pytest.raises(ValueError, match=r".+"):
            converter["convert"]([path])
    for dest in [
        "https://good.invalid/api/push/key?secret=1",
        "http://remote/api/push/key",
        "https://user@host/api/push/key",
    ]:
        with pytest.raises(ValueError, match=r".+"):
            converter["check_destination"](dest)


async def start_feed(app: FitnessApp, doc: object) -> AppTester:
    tester = AppTester(app, NOW, preferences=LOCAL, data={"push": doc})
    feed = PushFeed(WebhookStore(lambda: NOW), PushSource(id="training", name="Training"))
    await app.start(replace(tester.context(), _resolve_source=lambda _: feed))
    await app.update(UpdateContext(NOW, lambda: None, LOCAL))
    return tester


async def test_local_week_scope_expiry_and_independent_race() -> None:
    app = FitnessApp(
        FitnessConfig(push_key="training", goal_km=25, goal_minutes=120, race_date="2026-12-20")
    )
    doc = normalise(PushIn(data={"activities": DATA}, ttl=600), NOW)
    tester = await start_feed(app, doc)
    state = app.state()
    assert state["week_start"] == "2026-12-14"
    assert state["distance_km"] == 13.25
    assert state["duration_seconds"] == 3790
    assert state["sessions"] == 2
    assert state["goal_percent"] == 53
    assert state["race_days"] == 2
    assert [a["sport"] for a in state["recent"]] == ["Run", "Run", "Ride"]
    assert "training" not in json.dumps(state)
    await app.update(UpdateContext(NOW + timedelta(minutes=10), lambda: None, LOCAL))
    assert app.state()["distance_km"] is None
    assert app.state()["race_days"] == 2
    await tester.stop()
    assert tester.subscriptions["push"].closed


@pytest.mark.parametrize(
    "bad",
    [
        DATA[0] | {"metres": -1},
        DATA[0] | {"sport": "private"},
        DATA[0] | {"at": "2030-01-01T12:00Z"},
        DATA[0] | {"metres": True},
        DATA[0] | {"route": "secret"},
    ],
)
async def test_malformed_import_is_unknown(bad: dict[str, object]) -> None:
    app = FitnessApp(FitnessConfig(push_key="training"))
    doc = normalise(PushIn(data={"activities": [bad]}), NOW)
    await start_feed(app, doc)
    assert app.state()["sessions"] is None
    assert not app.state()["recent"]


async def test_race_day_without_any_import() -> None:
    with pytest.raises(ValidationError):
        FitnessConfig(race_date="2026-02-29")
    app = FitnessApp(FitnessConfig(race_date="2026-12-18"))
    await AppTester(app, NOW, preferences=LOCAL).start()
    assert app.state()["race_days"] == 0
    await app.update(UpdateContext(NOW + timedelta(days=1), lambda: None, LOCAL))
    assert app.state()["race_days"] is None


@pytest.mark.parametrize(
    ("width", "height", "profile", "page"),
    [
        (128, 64, RenderProfile.MATRIX, 0),
        (64, 32, RenderProfile.MATRIX, 0),
        (128, 64, RenderProfile.MATRIX, 1),
        (64, 32, RenderProfile.MATRIX, 1),
        (296, 128, RenderProfile.EINK, 0),
        (128, 296, RenderProfile.EINK, 0),
        (792, 272, RenderProfile.EINK, 0),
        (272, 792, RenderProfile.EINK, 0),
        (800, 480, RenderProfile.COLOUR, 0),
        (240, 536, RenderProfile.COLOUR, 0),
    ],
)
async def test_golden(
    width: int, height: int, profile: RenderProfile, page: int, tmp_path: Path
) -> None:
    app = FitnessApp(
        FitnessConfig(
            simulate=True,
            goal_km=40,
            goal_minutes=200,
            race_date="2027-01-10",
            race_name="City 10K",
        )
    )
    tester = AppTester(app, NOW, preferences=LOCAL)
    await tester.start()
    assert app.state()["simulated"]
    image = tester.render(width, height, NOW + timedelta(seconds=page * 10), profile=profile).image
    if profile is RenderProfile.EINK:
        assert {color for _, color in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(image, f"fitness_{width}x{height}_{profile.value}_{page}", tmp_path)


def test_scoped_import_reaches_active_app(make_boot: Callable[..., BootConfig]) -> None:

    clock = FakeClock(NOW)
    with running(make_boot(), clock=clock) as client:
        saved = client.put(
            "/api/integrations/sources",
            json={"sources": [{"kind": "push", "id": "runs", "name": "Runs"}]},
        )
        token = saved.json()["new_tokens"]["runs"]
        config = {"push_key": "runs", "goal_km": 25}
        assert client.put("/api/apps/fitness/config", json={"config": config}).status_code == 200
        response = client.post(
            "/api/push/runs",
            json={"data": {"activities": [DATA[2]]}, "ttl": 600},
            headers={"X-PixelHub-Token": token},
        )
        assert response.status_code == 202
        assert client.post("/api/display/active", json={"app": "fitness"}).status_code == 200
        with client.websocket_connect("/ws/display") as live:
            assert live.receive_json()["app"] == "fitness"
            live.receive_bytes()
            assert client.portal is not None
            client.portal.call(clock.advance, 6)
            response = client.get("/api/apps/fitness/state")
            assert response.json()["state"]["distance_km"] == 8.25
            assert token not in response.text
