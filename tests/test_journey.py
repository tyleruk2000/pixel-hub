import json
from datetime import timedelta
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from pixelhub.apps.journey import JourneyApp, JourneyConfig
from pixelhub.apps.journey.reports import Mode
from pixelhub.providers.adsb import Aircraft, Traffic
from pixelhub.providers.raildata import Service, StationBoard
from pixelhub.sdk import RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester
from tests.test_app_catalogue import SCREENS
from tests.test_data_apps import LONDON, NOW
from tests.test_hires_apps import assert_paper


@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
@pytest.mark.parametrize("mode", get_args(Mode))
async def test_offline(
    mode: Mode, width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    tester = AppTester(JourneyApp(JourneyConfig(mode=mode, simulate=True)), NOW, LONDON)
    await tester.start()
    assert tester.app.state()["simulated"]
    assert not tester.subscriptions
    frame = tester.render(width, height, profile=profile).image
    assert frame.getbbox()
    if profile == RenderProfile.EINK:
        assert_paper(frame)
        assert (
            frame.tobytes()
            == tester.render(
                width, height, NOW + timedelta(seconds=40), profile=profile
            ).image.tobytes()
        )
    if mode == "road" or width == 128:
        assert_golden(frame, f"journey_{mode}_{width}x{height}", tmp_path)
    await tester.stop()


async def test_single_aircraft_in_area() -> None:
    aircraft = Aircraft(
        hex="123abc",
        callsign="OAK123",
        registration="G-TEST",
        latitude=51.4,
        longitude=-0.5,
        seen_s=8,
        ground_speed_kt=180,
        altitude_ft=7400,
    )
    app = JourneyApp(JourneyConfig(mode="flight", target="oak123"))
    tester = AppTester(app, NOW, LONDON, data={"adsb-lol": Traffic(aircraft=(aircraft,))})
    await tester.start()
    report = app.state()["report"]
    assert report["id"] == "OAK123"
    assert report["status"] == "7400 ft"
    assert report["progress"] is None
    assert report["position"] == [51.4, -0.5]
    assert tester.render(64, 32).image.getbbox()
    tester.subscriptions["adsb-lol"].set(Traffic(aircraft=(aircraft, aircraft)))
    await app.update(UpdateContext(NOW, lambda: None, LONDON))
    assert app.state()["notice"] == "No match"
    await tester.stop()
    assert tester.subscriptions["adsb-lol"].closed


async def test_exact_uk_service_and_key_privacy() -> None:
    board = StationBoard(
        crs="WNT",
        name="Wandsworth Town",
        kind="departures",
        generated_at=NOW,
        services=(
            Service(place="Waterloo", scheduled="08:00", platform="3", estimate="On time"),
            Service(place="Other", scheduled="08:01"),
        ),
    )
    app = JourneyApp(JourneyConfig(mode="train", target="08:00", station="wnt"))
    tester = AppTester(
        app, NOW, secrets={"rdm_ldb_api_key": "sensitive"}, data={"raildata-ldb": board}
    )
    await tester.start()
    assert "sensitive" not in json.dumps(app.state())
    assert app.state()["report"]["destination"] == "Waterloo"
    assert app.state()["report"]["progress"] is None
    assert_paper(tester.render(792, 272, profile=RenderProfile.EINK).image)
    await tester.stop()


@pytest.mark.parametrize(
    ("config", "notice"),
    [
        (JourneyConfig(), "Set target"),
        (JourneyConfig(mode="train", target="08:00"), "Set station"),
        (JourneyConfig(mode="train", target="08:00", station="WNT"), "Set rail key"),
        (JourneyConfig(mode="flight", target="BAW123"), "Set location"),
        (JourneyConfig(mode="ship", target="123456789"), "Set source"),
        (JourneyConfig(target="road", source_id="unknown"), "Check source"),
    ],
)
async def test_missing_setup(config: JourneyConfig, notice: str) -> None:
    tester = AppTester(JourneyApp(config), NOW)
    await tester.start()
    assert tester.app.state()["notice"] == notice
    assert tester.render(64, 32).image.getbbox()
    assert_paper(tester.render(792, 272, profile=RenderProfile.EINK).image)
    await tester.stop()


async def test_ais_latest_valid_position_by_mmsi() -> None:
    row = {
        "mmsi": 123456789,
        "lat": 51.5,
        "lon": 1,
        "last_seen": NOW.isoformat(),
        "name": "Kite",
        "speed_kn": 0,
    }
    older = {**row, "lat": 51, "last_seen": (NOW - timedelta(minutes=5)).isoformat()}
    ships = [older, dict(row, lat=None), dict(row, mmsi=987654321), row]
    app = JourneyApp(JourneyConfig(mode="ship", target="123456789", source_id="ais"))
    tester = SourceTester(app, NOW, data={"custom:ais": {"data": ships}})
    await tester.start()
    assert app.state()["report"]["position"] == [51.5, 1]
    assert app.state()["report"]["status"] == "0.0 kt"
    tester.set("custom:ais", {"data": [dict(row, mmsi=987654321)]})
    await app.update(UpdateContext(NOW, lambda: None))
    assert app.state()["report"] is None
    await tester.stop()


async def test_timestamped_custom_reports() -> None:
    with pytest.raises(ValidationError):
        JourneyConfig(station="bad!")
    app = JourneyApp(JourneyConfig(target="road", source_id="gps"))
    tester = SourceTester(app, NOW)
    await tester.start()
    assert not app.state()["report"]
    assert tester.render(64, 32).image.getbbox()
    assert_paper(tester.render(792, 272, profile=RenderProfile.EINK).image)
    row = {"id": "road", "observed_at": NOW.isoformat(), "status": "Break", "progress": 0}
    for payload, notice in [
        (dict(row, progress=True), "Check report"),
        (dict(row, position=[181, 30]), "Check report"),
        (dict(row, id="other"), "No match"),
        (dict(row, observed_at=(NOW + timedelta(hours=1)).isoformat()), "Check time"),
        (row, ""),
    ]:
        tester.set("custom:gps", payload)
        await app.update(UpdateContext(NOW, lambda: None))
        assert app.state()["notice"] == notice
    assert app.state()["report"]["progress"] == 0
    await app.update(UpdateContext(NOW + timedelta(minutes=11), lambda: None))
    assert app.state()["stale"]
    assert tester.render(128, 64).image.getbbox()
    await tester.stop()
