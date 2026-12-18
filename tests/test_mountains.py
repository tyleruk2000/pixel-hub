"""Mountain forecast conventions and active-only avalanche summaries."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.mountains import MountainsApp, MountainsConfig
from pixelhub.apps.mountains.model import wind_chill
from pixelhub.providers.mountains import Aineva, Bulletins, SummitForecast, Weather
from pixelhub.sdk import Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

NOW = datetime(2026, 12, 18, 12, 30, tzinfo=UTC)
HOUR = timedelta(hours=1)
SLOT = NOW.replace(minute=0)
ZONE = "IT-34-BL-01"
SITE = {"latitude": 46.4, "longitude": 12.0, "elevation_m": 3050}


def config(**kwargs: Any) -> MountainsConfig:
    return MountainsConfig.model_validate({**SITE, **kwargs})


def raw_weather() -> dict[str, Any]:
    return {
        "hourly_units": {
            "time": "unixtime",
            "temperature_2m": "°C",
            "freezing_level_height": "m",
            "wind_speed_10m": "km/h",
            "wind_gusts_10m": "km/h",
            "precipitation_probability": "%",
        },
        "hourly": {
            "time": [int((SLOT + HOUR * i).timestamp()) for i in range(9)],
            "temperature_2m": [-8] * 9,
            "freezing_level_height": [1700] * 9,
            "wind_speed_10m": [20] * 9,
            "wind_gusts_10m": [91, 47, 19, 26, None, 22, 28, 23, 60],
            "precipitation_probability": [10, 15, 25, 25, 20, 15, 10, 25, 30],
        },
    }


def bulletin(
    *, start: datetime = SLOT, zone: str = ZONE, level: str = "considerable"
) -> dict[str, Any]:
    return {
        "lang": "en",
        "publicationTime": (NOW - HOUR).isoformat(),
        "regions": [{"regionID": zone, "name": "Test valley"}],
        "validTime": {"startTime": start.isoformat(), "endTime": (start + 24 * HOUR).isoformat()},
        "dangerRatings": [
            {"mainValue": "low", "validTimePeriod": "earlier"},
            {"mainValue": level, "validTimePeriod": "later"},
        ],
    }


def reports(**options: Any) -> Bulletins:
    return Bulletins.model_validate({"bulletins": [bulletin(**options)]})


async def test_http_contracts_and_schema_guard() -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        if request.url.host == "api.open-meteo.com":
            assert request.url.params["elevation"] == "3050"
            assert request.url.params["timeformat"] == "unixtime"
            assert set(request.url.params["hourly"].split(",")) == set(raw_weather()["hourly"]) - {
                "time"
            }
            return httpx.Response(200, json=raw_weather())
        assert (
            str(request.url)
            == "https://bollettini.aineva.it/albina_files/latest/IT-34_en_CAAMLv6.json"
        )
        return httpx.Response(200, json={"bulletins": [bulletin()]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        assert await SummitForecast(46.4, 12, 3050).fetch(client) == Weather.model_validate(
            raw_weather()
        )
        assert await Aineva().fetch(client) == reports()
    for key, value in [("hourly_units", "mph"), ("hourly", [0]), ("hourly", [True] * 9)]:
        raw = raw_weather()
        raw[key]["wind_speed_10m"] = value
        with pytest.raises(ValidationError):
            Weather.model_validate(raw)


def test_wind_chill_formula_and_domain() -> None:
    assert wind_chill(-8, 20) == pytest.approx(-15.3)
    assert wind_chill(None, 20) is None
    assert wind_chill(12, 35) is None
    assert wind_chill(-8, 4) is None


async def test_hour_ending_values_and_missing_hours_break_matching_runs() -> None:
    app = MountainsApp(config(min_hours=3, max_gust_kmh=35, max_precip_percent=30))
    tester = AppTester(app, NOW, data={SummitForecast.id: Weather.model_validate(raw_weather())})
    await tester.start()
    assert set(tester.subscriptions) == {SummitForecast.id}
    state = app.state()
    assert state["temperature_c"] == -8
    assert state["gust_kmh"] == 47
    assert state["precipitation_percent"] == 15
    assert state["freezing_level_m"] == 1700
    assert state["window"] == {
        "start": (SLOT + 4 * HOUR).isoformat(),
        "end": (SLOT + 7 * HOUR).isoformat(),
    }
    assert state["estimated"]
    assert not state["simulated"]
    await app.update(UpdateContext(NOW + 2 * HOUR, lambda: None))
    assert app.state()["temperature_c"] is None
    assert app.state()["window"] is None
    await tester.stop()
    assert all(sub.closed for sub in tester.subscriptions.values())


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, 3),
        ({"zone": "IT-34-BL-04"}, None),
        ({"level": "unrated"}, None),
        ({"start": SLOT + HOUR}, None),
        ({"start": SLOT - 24 * HOUR}, None),
    ],
)
async def test_only_active_exact_region_known_levels(
    options: dict[str, Any], expected: int | None
) -> None:
    app = MountainsApp(config(avalanche_zone=ZONE))
    tester = AppTester(app, NOW, data={Aineva.id: reports(**options)})
    await tester.start()
    assert app.state()["avalanche_max"] == expected
    assert app.state()["temperature_c"] is None
    tester.subscriptions[Aineva.id].set(snapshot(reports(), NOW - 2 * HOUR, stale_after=HOUR))
    await app.update(UpdateContext(NOW, lambda: None))
    assert app.state()["avalanche_max"] is None


async def test_empty_setup_and_parameter_validation() -> None:
    with pytest.raises(ValidationError):
        MountainsConfig(latitude=2)
    with pytest.raises(ValidationError):
        config(avalanche_zone="*")
    tester = AppTester(MountainsApp(MountainsConfig()), NOW)
    await tester.start()
    assert not tester.subscriptions
    assert tester.app.state()["temperature_c"] is None
    tester.render(64, 32)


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
    app = MountainsApp(config(name="North Peak", avalanche_zone=ZONE, simulate=True))
    tester = AppTester(app, NOW)
    await tester.start()
    assert app.state()["simulated"]
    image = tester.render(width, height, NOW + timedelta(seconds=page * 10), profile=profile).image
    if profile is RenderProfile.EINK:
        assert {color for _, color in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(image, f"mountains_{width}x{height}_{profile.value}_{page}", tmp_path)


async def test_zone_off_and_imperial_units(tmp_path: Path) -> None:
    tester = AppTester(
        MountainsApp(config(name="Peak", simulate=True)),
        NOW,
        preferences=Preferences(units="imperial"),
    )
    await tester.start()
    assert not tester.subscriptions
    assert tester.app.state()["bulletin_url"] is None
    for width, height in ((64, 32), (128, 64)):
        image = tester.render(width, height, NOW + timedelta(seconds=10)).image
        assert_golden(image, f"mountains_{width}x{height}_matrix_no_region", tmp_path)


async def test_no_summit_shows_setup(tmp_path: Path) -> None:
    tester = AppTester(MountainsApp(MountainsConfig()), NOW)
    await tester.start()
    for width, height, profile in (
        (64, 32, RenderProfile.MATRIX),
        (128, 64, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
    ):
        image = tester.render(width, height, profile=profile).image
        assert_golden(image, f"mountains_{width}x{height}_{profile.value}_setup", tmp_path)


async def test_refresh_uses_latest_active_revision_and_rejects_future_publication() -> None:
    low = bulletin(level="low")
    future = bulletin(level="high")
    future["publicationTime"] = (NOW + HOUR).isoformat()
    latest = bulletin(level="moderate")
    latest["publicationTime"] = NOW.isoformat()
    reports = Bulletins.model_validate({"bulletins": [low, future, latest]})
    app = MountainsApp(config(avalanche_zone=ZONE))
    tester = AppTester(app, NOW, data={Aineva.id: snapshot(reports, NOW, simulated=True)})
    await tester.start()
    assert app.state()["avalanche_max"] == 2
    assert app.state()["simulated"]
    assert app.state()["valid_until"] == (SLOT + 24 * HOUR).isoformat()
