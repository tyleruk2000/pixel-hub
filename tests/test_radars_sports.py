from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from PIL import Image
from pydantic import ValidationError

from pixelhub.apps.marine_radar import MarineRadarApp, MarineRadarConfig
from pixelhub.apps.sports import SportsApp, SportsConfig
from pixelhub.apps.weather_radar import WeatherRadarApp, WeatherRadarConfig
from pixelhub.providers.openligadb import OpenLiga
from pixelhub.providers.rainviewer import RainViewer
from pixelhub.sdk import InputEvent, Location, Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester
from tests.test_hires_apps import assert_paper

NOW = datetime(2026, 12, 19, 14, 0, tzinfo=UTC)
PREFS = Preferences(timezone=UTC, location=Location("London", 51.5, -0.1))
HOST = "https://tilecache.rainviewer.com"


async def test_radar_latest_frame_mask_and_cache() -> None:
    paths = []
    host = HOST

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.rainviewer.com":
            return httpx.Response(
                200,
                json={
                    "host": host,
                    "radar": {
                        "past": [
                            {"path": "/v2/radar/123abc", "time": int(NOW.timestamp())},
                            {"path": "/v2/radar/older", "time": int(NOW.timestamp()) - 600},
                        ]
                    },
                },
            )
        assert request.url.host == "tilecache.rainviewer.com"
        paths.append(request.url.path)
        img = Image.new("RGBA", (256, 256))
        if "coverage" in request.url.path:
            img.paste((0, 0, 0, 255), (0, 0, 128, 256))
        else:
            img.paste((10, 20, 230, 255), (0, 0, 256, 128))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return httpx.Response(200, content=buf.getvalue())

    provider = RainViewer(51.5, -0.1, 7)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        frame = await provider.fetch(client)
        assert frame.time == NOW
        assert frame.echo_percent == 50
        assert frame.coverage_percent == 50
        assert await provider.fetch(client) == frame
        host = "https://untrusted.example"
        with pytest.raises(ValidationError):
            await provider.fetch(client)
    assert sorted(paths) == [
        "/v2/coverage/0/256/7/51.50/-0.10/0/0_0.png",
        "/v2/radar/123abc/256/7/51.50/-0.10/2/0_0.png",
    ]


async def test_marine_ignores_unlocated_old_and_out_of_range() -> None:
    vessel = {
        "mmsi": 123456789,
        "lat": 51.5,
        "lon": -0.05,
        "last_seen": NOW.isoformat(),
        "speed_kn": 0,
    }
    ships = [
        vessel,
        dict(vessel, lat=None),
        dict(vessel, lon=140),
        dict(vessel, last_seen=(NOW - timedelta(hours=1)).isoformat()),
    ]
    app = MarineRadarApp(MarineRadarConfig(source_id="port"))
    tester = SourceTester(app, NOW, PREFS, data={"custom:port": {"data": ships}})
    await tester.start()
    targets = app.state()["vessels"]
    assert len(targets) == 1
    assert targets[0]["speed_kn"] == 0
    assert targets[0]["bearing_deg"] == pytest.approx(90, abs=0.1)
    assert targets[0]["distance_nm"] == pytest.approx(1.87, abs=0.01)
    await app.update(UpdateContext(NOW + timedelta(minutes=11), lambda: None, PREFS))
    assert app.state()["vessels"] == []
    await tester.stop()
    assert tester.by_key["custom:port"].closed


async def test_sports_live_zero_missing_and_invalid_scores() -> None:
    game = {"home": "Harriers", "away": "Falcons", "status": "live", "home_score": 0}
    app = SportsApp(SportsConfig(source_id="rink"))
    tester = SourceTester(app, NOW, PREFS, data={"custom:rink": {"games": [game]}})
    await tester.start()
    assert app.state()["games"][0]["home_score"] == 0
    assert app.state()["games"][0]["away_score"] is None
    tester.set("custom:rink", {"games": [dict(game, home_score=True)]})
    await app.update(UpdateContext(NOW, lambda: None, PREFS))
    assert app.state()["games"] == []
    assert app.state()["invalid"]
    await tester.stop()
    assert tester.by_key["custom:rink"].closed


async def test_openliga_reports_results_without_claiming_live() -> None:
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if "getlastchangedate" in request.url.path:
            return httpx.Response(200, json="2026-12-18T22:22:26.783")
        game = {
            "group": {"groupOrderID": 14},
            "leagueSeason": 2026,
            "team1": {"teamName": "Blue"},
            "team2": {"teamName": "Red"},
            "matchDateTimeUTC": datetime.now(UTC).isoformat(),
            "matchIsFinished": False,
            "lastUpdateDateTime": "2026-12-18T22:22:26.783",
            "matchResults": [],
            "goals": [{"scoreTeam1": 1, "scoreTeam2": 0}],
        }
        return httpx.Response(
            200,
            json=[
                game,
                dict(
                    game,
                    matchIsFinished=True,
                    matchResults=[
                        {"resultTypeID": 1, "pointsTeam1": 1, "pointsTeam2": 0},
                        {"resultTypeID": 2, "pointsTeam1": 2, "pointsTeam2": 0},
                    ],
                ),
            ],
        )

    provider = OpenLiga("bl1")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        games = await provider.fetch(client)
        assert games[0].status == "reported"
        assert games[0].home_score == 1
        assert games[1].status == "final"
        assert games[1].home_score == 2
        assert provider.refresh_interval >= timedelta(seconds=60)
        assert await provider.fetch(client) == games
        assert calls == ["/getmatchdata/bl1", "/getlastchangedate/bl1/2026/14"]


@pytest.mark.parametrize("name", ["weather_radar", "marine_radar", "sports"])
async def test_boards(name: str, tmp_path: Path) -> None:
    radar = RainViewer(51.5, -0.1, 7).simulated().sample(NOW)
    tester = {
        "weather_radar": AppTester(
            WeatherRadarApp(WeatherRadarConfig()),
            NOW,
            PREFS,
            data={RainViewer.id: snapshot(radar, NOW, simulated=True)},
        ),
        "marine_radar": AppTester(MarineRadarApp(MarineRadarConfig(simulate=True)), NOW, PREFS),
        "sports": AppTester(SportsApp(SportsConfig(simulate=True)), NOW, PREFS),
    }[name]
    await tester.start()
    assert tester.app.state()["simulated"]
    json.dumps(tester.app.state(), allow_nan=False)
    for w, h, profile in [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ]:
        image = tester.render(w, h, profile=profile).image
        if profile is RenderProfile.EINK:
            assert_paper(image)
            assert (
                image.tobytes()
                == tester.render(w, h, NOW + timedelta(seconds=32), profile=profile).image.tobytes()
            )
        assert_golden(image, f"{name}_{w}x{h}", tmp_path)
    await tester.stop()


async def test_old_radar_frame_is_stale_even_when_fetch_is_fresh() -> None:
    provider = RainViewer(51.5, -0.1, 7)
    old = provider.simulated().sample(NOW - timedelta(hours=2))
    tester = AppTester(
        WeatherRadarApp(WeatherRadarConfig()), NOW, PREFS, data={RainViewer.id: snapshot(old, NOW)}
    )
    await tester.start()
    assert tester.app.state()["stale"]
    assert tester.app.state()["frame_at"] == old.time.isoformat()
    assert tester.app.state()["fetched_at"] == NOW.isoformat()
    assert_paper(tester.render(792, 272, profile=RenderProfile.EINK).image)
    await tester.stop()
    assert tester.subscriptions[RainViewer.id].closed


async def test_radar_waits_for_owner_location() -> None:
    tester = AppTester(WeatherRadarApp(WeatherRadarConfig()), NOW)
    await tester.start()
    assert not tester.subscriptions
    assert tester.app.state()["frame_at"] is None
    assert tester.render(64, 32).image.getbbox()
    await tester.stop()


async def test_stale_game_and_team_filter() -> None:
    games = [
        {"home": "One", "away": "Two", "status": "live"},
        {"home": "Four", "away": "Three", "status": "scheduled"},
    ]
    old = snapshot({"games": games}, NOW - timedelta(minutes=6))
    tester = SourceTester(
        SportsApp(SportsConfig(team="tWo")), NOW, PREFS, data={"custom:scores": old}
    )
    await tester.start()
    assert tester.app.state()["stale"]
    assert len(tester.app.state()["games"]) == 1
    assert tester.app.state()["games"][0]["away"] == "Two"
    for profile, w, h in [(RenderProfile.MATRIX, 64, 32), (RenderProfile.EINK, 792, 272)]:
        assert tester.render(w, h, profile=profile).image.getbbox()
    await tester.stop()


async def test_no_data_and_failures_do_not_show_guessed_readings() -> None:
    for value in (None, ConnectionError("private message"), {"wrong": True}):
        for tester in (
            SourceTester(SportsApp(SportsConfig()), NOW, PREFS, data={"custom:scores": value}),
            SourceTester(
                MarineRadarApp(MarineRadarConfig()), NOW, PREFS, data={"custom:ais": value}
            ),
        ):
            await tester.start()
            state = tester.app.state()
            assert state["fetched_at"] is None
            assert not state["simulated"]
            assert "private message" not in json.dumps(state)
            assert tester.render(64, 32).image.getbbox()
            assert_paper(tester.render(792, 272, profile=RenderProfile.EINK).image)
            await tester.stop()


async def test_sports_native_input_keeps_paper_still() -> None:
    tester = AppTester(SportsApp(SportsConfig(simulate=True)), NOW, PREFS)
    await tester.start()
    before = tester.render(128, 64).image.tobytes()
    paper = tester.render(792, 272, profile=RenderProfile.EINK).image.tobytes()
    assert tester.app.on_input(InputEvent(action="next"))
    assert tester.render(128, 64).image.tobytes() != before
    assert tester.render(792, 272, profile=RenderProfile.EINK).image.tobytes() == paper
    assert tester.app.on_input(InputEvent(action="previous"))
    assert tester.render(128, 64).image.tobytes() == before
    await tester.stop()
