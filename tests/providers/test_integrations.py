"""Open-Meteo, AviationWeather.gov and NOAA SWPC: parsing recorded real payloads,
request shapes, and the documented derivations (flight category, HF estimate)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from pixelhub.providers import ProviderManager
from pixelhub.providers.aviationweather import (
    AviationWeatherReports,
    Cloud,
    FlightCategory,
    SimulatedReports,
    StationReports,
    Visibility,
    flight_category,
    is_us_station,
    parse_metar_json,
    parse_taf_json,
    parse_visibility,
)
from pixelhub.providers.openmeteo import OpenMeteoForecast, SimulatedForecast, parse_forecast_json
from pixelhub.providers.swpc import (
    FAIR,
    GOOD,
    POOR,
    SimulatedSpaceWeather,
    SpaceWeatherProvider,
    estimate_band,
    geomagnetic_state,
    is_daytime,
    parse_payloads,
)
from tests.providers.fakes import FakeClock, settle

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# -- Open-Meteo ----------------------------------------------------------------------------


def test_open_meteo_fixture_parses() -> None:
    f = parse_forecast_json(fixture("openmeteo_forecast.json"))
    assert f.timezone == "Europe/London"
    assert f.current.time == datetime(2026, 11, 29, 0, 15, tzinfo=UTC)
    assert f.current.temperature_c == 10.5
    assert f.current.code == 51
    assert f.current.is_day is False
    assert len(f.hourly) == 24
    assert len(f.daily) == 6
    assert f.daily[0].day == date(2026, 11, 29)
    assert f.daily[0].sunrise is not None
    assert f.daily[0].sunrise.hour == 7


def test_open_meteo_rejects_ragged_series() -> None:
    raw = json.loads(fixture("openmeteo_forecast.json"))
    raw["hourly"]["temperature_2m"].pop()
    with pytest.raises(ValueError, match="different lengths"):
        parse_forecast_json(json.dumps(raw))


async def test_open_meteo_request_and_shared_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=fixture("openmeteo_forecast.json"))

    clock = FakeClock()
    async with ProviderManager(
        clock=clock, transport=httpx.MockTransport(handler), rng=lambda: 1.0
    ) as manager:
        a = manager.subscribe(OpenMeteoForecast(51.5072, -0.1276))
        b = manager.subscribe(OpenMeteoForecast(51.5068, -0.1281))  # same 0.01 grid cell
        await settle()
        assert a.key == b.key
        assert a.snapshot is not None
        assert a.snapshot.value.current.code == 51
    [request] = seen
    query = request.url.params
    assert request.url.host == "api.open-meteo.com"
    assert query["latitude"] == "51.51"
    assert query["timeformat"] == "unixtime"
    assert "weather_code" in query["current"]
    assert query["timezone"] == "auto"
    assert request.headers["user-agent"].startswith("PixelHub/")


def test_simulated_forecast_is_deterministic() -> None:
    at = datetime(2026, 11, 28, 12, 7, tzinfo=UTC)
    source = SimulatedForecast(51.5, 0.0)
    assert source.sample(at) == source.sample(at)
    assert source.sample(at) != source.sample(at + timedelta(hours=3))
    assert len(source.sample(at).hourly) == 24


# -- AviationWeather.gov -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ceiling", "visibility", "expected"),
    [
        (None, 10.0, FlightCategory.VFR),
        (3100, 6.0, FlightCategory.VFR),
        (3000, 10.0, FlightCategory.MVFR),
        (5000, 5.0, FlightCategory.MVFR),
        (999, 10.0, FlightCategory.IFR),
        (5000, 2.9, FlightCategory.IFR),
        (499, 10.0, FlightCategory.LIFR),
        (5000, 0.5, FlightCategory.LIFR),
        (800, 4.0, FlightCategory.IFR),  # the worse of the two
        (None, None, None),
    ],
)
def test_faa_flight_categories(
    ceiling: int | None, visibility: float | None, expected: FlightCategory | None
) -> None:
    assert flight_category(ceiling, visibility) is expected


def test_visibility_formats() -> None:
    assert parse_visibility("10+") == Visibility(statute_miles=10, plus=True)
    assert parse_visibility(3.73).statute_miles == 3.73  # type: ignore[union-attr]
    assert parse_visibility("1 1/2").statute_miles == 1.5  # type: ignore[union-attr]
    assert parse_visibility("") is None
    assert parse_visibility("garbage") is None


def test_metar_fixture_parses() -> None:
    metars = {m.station: m for m in parse_metar_json(fixture("awc_metar.json"))}
    assert set(metars) == {"EDDF", "EGLL", "KDEN", "KJFK", "KSFO"}
    egll = metars["EGLL"]
    assert egll.wind_variable
    assert egll.wind_direction is None
    assert egll.wind_kt == 2
    assert egll.category is FlightCategory.VFR
    assert not egll.category_computed
    assert egll.category_indicative
    assert not metars["KJFK"].category_indicative
    assert egll.raw.startswith("METAR EGLL")
    assert metars["KDEN"].gust_kt == 33
    assert metars["KJFK"].altimeter_inhg == pytest.approx(29.75, abs=0.01)


def test_metar_category_is_computed_when_missing() -> None:
    raw = json.loads(fixture("awc_metar.json"))
    for m in raw:
        m.pop("fltCat", None)
        if m["icaoId"] == "KJFK":
            m["clouds"] = [{"cover": "OVC", "base": 700}]
    metars = {m.station: m for m in parse_metar_json(json.dumps(raw))}
    assert metars["KJFK"].category is FlightCategory.IFR
    assert metars["KJFK"].category_computed
    assert metars["EDDF"].category is FlightCategory.VFR  # CAVOK


def test_taf_groups_inherit_prevailing_conditions() -> None:
    taf = next(t for t in parse_taf_json(fixture("awc_taf.json")) if t.station == "EGLL")
    changes = [p.change for p in taf.periods]
    assert changes[0] is None
    assert "TEMPO" in changes
    assert "PROB" in changes
    assert taf.periods[0].category is FlightCategory.VFR
    # PROB30 2922/3006 0300 FG: 0.19 SM is LIFR whatever the clouds.
    assert taf.periods[-1].category is FlightCategory.LIFR
    assert taf.valid_to - taf.valid_from == timedelta(hours=30)


def test_us_station_prefixes() -> None:
    assert is_us_station("KJFK")
    assert is_us_station("PHNL")
    assert is_us_station("TJSJ")
    assert not is_us_station("EGLL")
    assert not is_us_station("RJTT")


async def test_aviationweather_requests_and_no_content() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/taf"):
            return httpx.Response(204)
        return httpx.Response(200, text=fixture("awc_metar.json"))

    clock = FakeClock()
    async with ProviderManager(
        clock=clock, transport=httpx.MockTransport(handler), rng=lambda: 1.0
    ) as manager:
        sub = manager.subscribe(AviationWeatherReports(["egll", " kjfk", "EGLL"]))
        await clock.advance(5)
        assert sub.snapshot is not None
        reports: StationReports = sub.snapshot.value
        assert reports.metar("EGLL") is not None
        assert reports.tafs == ()
    assert [r.url.path for r in seen] == ["/api/data/metar", "/api/data/taf"]
    assert seen[0].url.params["ids"] == "EGLL,KJFK"
    assert seen[0].url.params["format"] == "json"


def test_simulated_reports_cycle_categories() -> None:
    source = SimulatedReports(["KDEN"], with_taf=True)
    at = datetime(2026, 11, 29, 0, 55, tzinfo=UTC)
    cats = {source.sample(at + timedelta(hours=h)).metars[0].category for h in range(4)}
    assert cats == set(FlightCategory)
    assert source.sample(at).tafs[0].periods
    assert Cloud(cover="OVC", base_ft=700).base_ft == 700


# -- NOAA SWPC -----------------------------------------------------------------------------


def swpc() -> tuple[str, str, str, str]:
    return (
        fixture("swpc_10cm_flux.json"),
        fixture("swpc_planetary_k_index.json"),
        fixture("swpc_noaa_scales.json"),
        fixture("swpc_xray_flares_latest.json"),
    )


def test_swpc_fixtures_parse() -> None:
    sw = parse_payloads(*swpc())
    assert sw.sfi == 101
    assert sw.kp == pytest.approx(3.33)
    assert len(sw.kp_history) == 8
    assert sw.a_index == 22  # mean of the last eight ap values
    assert (sw.r_scale, sw.s_scale, sw.g_scale) == (0, 0, 0)
    assert sw.xray_class is not None
    assert sw.flare_class is not None


async def test_swpc_fetches_four_products() -> None:
    bodies = dict(zip(("10cm-flux", "k-index", "scales", "flares"), swpc(), strict=True))
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        key = next(k for k in bodies if k in request.url.path or k[:5] in request.url.path)
        return httpx.Response(200, text=bodies[key])

    clock = FakeClock()
    async with ProviderManager(
        clock=clock, transport=httpx.MockTransport(handler), rng=lambda: 1.0
    ) as manager:
        sub = manager.subscribe(SpaceWeatherProvider())
        await settle()
        assert sub.snapshot is not None
        assert sub.snapshot.value.sfi == 101
    assert sorted(paths) == sorted(
        [
            "/products/summary/10cm-flux.json",
            "/products/noaa-planetary-k-index.json",
            "/products/noaa-scales.json",
            "/json/goes/primary/xray-flares-latest.json",
        ]
    )


def test_hf_estimate_rules() -> None:
    # Low bands are open by day and night at any flux when quiet.
    assert estimate_band("80-40", 70, 1, 0, day=True) == GOOD
    # High bands need flux, more at night.
    assert estimate_band("12-10", 160, 1, 0, day=True) == GOOD
    assert estimate_band("12-10", 160, 1, 0, day=False) == POOR
    assert estimate_band("17-15", 100, 1, 0, day=True) == FAIR
    # Geomagnetic storms lower everything; radio blackouts hit the day side.
    assert estimate_band("30-20", 160, 4.3, 0, day=True) == FAIR
    assert estimate_band("30-20", 160, 6, 0, day=True) == POOR
    assert estimate_band("30-20", 160, 1, 3, day=True) == POOR
    assert estimate_band("30-20", 160, 1, 3, day=False) == GOOD  # night: no blackout
    assert estimate_band("30-20", None, 1, 0, day=True) is None
    assert geomagnetic_state(2.0) == "QUIET"
    assert geomagnetic_state(5.0) == "STORM"


def test_daytime_from_solar_position() -> None:
    noon = datetime(2026, 11, 28, 12, tzinfo=UTC)
    assert is_daytime(51.5, 0.0, noon)
    assert not is_daytime(51.5, 0.0, noon.replace(hour=22))
    assert is_daytime(-33.9, 151.2, noon.replace(hour=2))  # Sydney mid-afternoon


def test_simulated_space_weather_is_deterministic() -> None:
    at = datetime(2026, 11, 28, 21, 47, tzinfo=UTC)
    source = SimulatedSpaceWeather()
    assert source.sample(at) == source.sample(at)
    kps = {source.sample(at + timedelta(hours=9 * i)).kp for i in range(30)}
    assert max(k for k in kps if k is not None) >= 4  # storms happen in the simulation
