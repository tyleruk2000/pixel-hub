"""Weather, airport weather and HF conditions: every page at 128x64 and 64x32 from
recorded real payloads, plus the empty, stale and simulated states."""

from __future__ import annotations

import zoneinfo
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps.hfconditions import HfConditionsApp, HfConfig
from pixelhub.apps.metar import MetarApp, MetarConfig
from pixelhub.apps.weather import WeatherApp, WeatherConfig
from pixelhub.providers.aviationweather import StationReports, parse_metar_json, parse_taf_json
from pixelhub.providers.openmeteo import SimulatedForecast, parse_forecast_json
from pixelhub.providers.swpc import parse_payloads
from pixelhub.sdk import AppPlugin, Location, Preferences
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pixelhub.render import Canvas

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 11, 29, 0, 30, 4, tzinfo=UTC)
LONDON = Preferences(
    timezone=zoneinfo.ZoneInfo("Europe/London"), location=Location("London", 51.51, -0.13)
)
SIZES = ((128, 64), (64, 32))


def text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def forecast() -> Any:
    return parse_forecast_json(text("openmeteo_forecast.json"))


def reports() -> StationReports:
    return StationReports(
        metars=parse_metar_json(text("awc_metar.json")), tafs=parse_taf_json(text("awc_taf.json"))
    )


def space() -> Any:
    return parse_payloads(
        text("swpc_10cm_flux.json"),
        text("swpc_planetary_k_index.json"),
        text("swpc_noaa_scales.json"),
        text("swpc_xray_flares_latest.json"),
    )


async def render(
    app: AppPlugin[Any],
    data: Mapping[str, object],
    width: int,
    height: int,
    *,
    at: datetime = NOW,
    preferences: Preferences = LONDON,
) -> Canvas:
    tester = AppTester(app, now=NOW, preferences=preferences, data=data)
    await tester.start()
    return tester.render(width, height, now=at)


# -- weather -------------------------------------------------------------------------------

WEATHER_PAGES = ("now", "details", "hourly", "daily")


def weather_time(page: str) -> datetime:
    # Pages flip every 8 s; NOW falls on "details" (index 1), so step from there.
    offset = (WEATHER_PAGES.index(page) - 1) % len(WEATHER_PAGES)
    return NOW + timedelta(seconds=8 * offset)


@pytest.mark.parametrize("page", WEATHER_PAGES)
@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_weather_pages(tmp_path: Path, page: str, width: int, height: int) -> None:
    data = {"open-meteo": snapshot(forecast(), NOW - timedelta(minutes=5))}
    canvas = await render(WeatherApp(WeatherConfig()), data, width, height, at=weather_time(page))
    assert_golden(canvas.image, f"weather_{page}_{width}x{height}", tmp_path)


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_weather_without_location_asks_for_one(
    tmp_path: Path, width: int, height: int
) -> None:
    tester = AppTester(WeatherApp(WeatherConfig()), now=NOW, preferences=Preferences())
    await tester.start()
    assert tester.subscriptions == {}  # nothing fetched for a guessed place
    assert_golden(tester.render(width, height).image, f"weather_noloc_{width}x{height}", tmp_path)


async def test_weather_simulated_and_imperial(tmp_path: Path) -> None:
    sim = SimulatedForecast(51.51, -0.13).sample(NOW)
    data = {"open-meteo": snapshot(sim, NOW, simulated=True)}
    app = WeatherApp(WeatherConfig(units="imperial"))
    canvas = await render(app, data, 128, 64, at=weather_time("now"))
    assert_golden(canvas.image, "weather_sim_imperial_128x64", tmp_path)
    state = app.state()
    assert state["simulated"] is True
    assert state["units"] == "imperial"
    assert state["attribution"].startswith("Weather data by Open-Meteo.com")


async def test_weather_config_overrides_location() -> None:
    app = WeatherApp(WeatherConfig(location_name="Paris", latitude=48.86, longitude=2.35))
    tester = AppTester(app, now=NOW, preferences=LONDON, data={"open-meteo": forecast()})
    await tester.start()
    assert tester.subscriptions["open-meteo"].key.params == (48.86, 2.35)
    state = app.state()
    assert state["location"] == "PARIS"
    assert state["current"]["temperature"] == 10  # 10.5 rounds half to even
    assert len(state["daily"]) == 6
    await tester.stop()
    assert tester.subscriptions["open-meteo"].closed


def test_weather_config_needs_both_coordinates() -> None:
    with pytest.raises(ValueError, match="both"):
        WeatherConfig(latitude=1.0)


# -- airport weather -----------------------------------------------------------------------


@pytest.mark.parametrize(("page", "seconds"), [("metar", 0), ("taf", 12), ("taf2", 24)])
@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_metar_pages(
    tmp_path: Path, page: str, seconds: int, width: int, height: int
) -> None:
    data = {"aviationweather": snapshot(reports(), NOW - timedelta(minutes=2))}
    app = MetarApp(MetarConfig(stations=["EGLL", "KJFK"]))
    # 12-s pages; pick a time whose page index is 0, 1, 2 (EGLL METAR, TAF 1/2, TAF 2/2).
    base = NOW - timedelta(seconds=NOW.timestamp() % (12 * 60))
    canvas = await render(app, data, width, height, at=base + timedelta(seconds=seconds))
    assert_golden(canvas.image, f"metar_{page}_{width}x{height}", tmp_path)


async def test_metar_imperial_and_state(tmp_path: Path) -> None:
    app = MetarApp(MetarConfig(stations=["kjfk"], units="imperial", show_taf=False))
    data = {"aviationweather": snapshot(reports(), NOW)}
    canvas = await render(app, data, 128, 64)
    assert_golden(canvas.image, "metar_kjfk_imperial_128x64", tmp_path)
    [station] = app.state()["stations"]
    assert station["station"] == "KJFK"
    assert station["metar"]["visibility"] == "10SM+"
    assert station["metar"]["category"] == "VFR"
    assert station["metar"]["category_indicative"] is False
    assert station["taf"] is None


@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_metar_without_stations(tmp_path: Path, width: int, height: int) -> None:
    canvas = await render(MetarApp(MetarConfig()), {}, width, height)
    assert_golden(canvas.image, f"metar_empty_{width}x{height}", tmp_path)


def test_metar_station_list_accepts_text() -> None:
    assert MetarConfig.model_validate({"stations": "egll, kjfk egll"}).stations == ["EGLL", "KJFK"]
    with pytest.raises(ValueError, match="ICAO"):
        MetarConfig(stations=["LONDON"])


# -- HF conditions -------------------------------------------------------------------------


@pytest.mark.parametrize(("page", "seconds"), [("bands", 0), ("space", 10)])
@pytest.mark.parametrize(("width", "height"), SIZES)
async def test_hf_pages(tmp_path: Path, page: str, seconds: int, width: int, height: int) -> None:
    data = {"noaa-swpc": snapshot(space(), NOW - timedelta(minutes=3))}
    base = NOW - timedelta(seconds=NOW.timestamp() % 20)
    app = HfConditionsApp(HfConfig(callsign="m0abc"))
    canvas = await render(app, data, width, height, at=base + timedelta(seconds=seconds))
    assert_golden(canvas.image, f"hf_{page}_{width}x{height}", tmp_path)


async def test_hf_state_marks_estimates() -> None:
    app = HfConditionsApp(HfConfig(bands=["12-10", "80-40"]))
    tester = AppTester(app, now=NOW, preferences=LONDON, data={"noaa-swpc": space()})
    await tester.start()
    state = app.state()
    assert state["bands_are_estimates"] is True
    assert [b["band"] for b in state["bands"]] == ["80-40", "12-10"]
    assert state["space_weather"]["a_index"] == 22


async def test_hf_waiting_for_data(tmp_path: Path) -> None:
    canvas = await render(HfConditionsApp(HfConfig()), {"noaa-swpc": None}, 128, 64)
    assert_golden(canvas.image, "hf_waiting_128x64", tmp_path)
