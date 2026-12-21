"""Airport board: the airport table, live-traffic classification and ETA maths, the
AeroDataBox schedule provider, every screen at 128x64 and 64x32, state and events.

Fixtures: ``adsblol_point_jfk_airport.json`` is a real adsb.lol answer (30 nm around
JFK, 2026-11-29 01:44 UTC, 20:44 local: JFK, LGA and EWR traffic);
``adsblol_point_lhr_night.json`` is a real answer at Heathrow during the night curfew.
``aerodatabox_fids_documented_shape.json`` is NOT a recording (no AeroDataBox key was
available): it follows the FIDS contract in AeroDataBox's OpenAPI document (v1.15),
with illustrative flights.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from pixelhub.apps.airport_board import AirportBoardApp, AirportBoardConfig
from pixelhub.apps.airport_screens import remark
from pixelhub.apps.airport_traffic import (
    Phase,
    angle_between,
    classify,
    cross_track_km,
    eta_minutes,
    lined_up,
)
from pixelhub.providers.adsb import (
    SimulatedTraffic,
    Traffic,
    TrafficProvider,
    parse_readsb_json,
)
from pixelhub.providers.aerodatabox import (
    AeroDataBoxFids,
    Schedule,
    SimulatedSchedule,
    calls_per_day,
    parse_fids_json,
    units_per_month,
)
from pixelhub.providers.airline_codes import callsigns_for
from pixelhub.providers.airports import AirportInfo, airports_near, find_airport
from pixelhub.sdk import AppEvent, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SIZES = ((128, 64), (64, 32))
KEY = {"aerodatabox_api_key": "k"}
NOON = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
SCHEDULE_NOW = datetime(2026, 11, 29, 14, 12, tzinfo=UTC)


def text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def jfk_traffic() -> Traffic:
    return parse_readsb_json(text("adsblol_point_jfk_airport.json"))


JFK_AT = jfk_traffic().observed_at or NOON


def airport(code: str) -> AirportInfo:
    found = find_airport(code)
    assert found is not None
    return found


def jfk_schedule() -> Schedule:
    return parse_fids_json("KJFK", text("aerodatabox_fids_documented_shape.json"))


@dataclass
class EventTester(AppTester):
    events: list[AppEvent] = field(default_factory=list)

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(), _emit_event=self.events.append, app_id=self.app.manifest.id
        )


async def render(
    config: AirportBoardConfig,
    data: Mapping[str, object],
    size: tuple[int, int],
    at: datetime,
    secrets: Mapping[str, str] | None = None,
) -> Image.Image:
    tester = AppTester(AirportBoardApp(config), now=at, data=data, secrets=secrets or {})
    await tester.start()
    return tester.render(*size, now=at).image


# -- the airport table and codes -----------------------------------------------------------


def test_airport_table_lookup_by_icao_and_iata() -> None:
    lhr = airport("EGLL")
    assert airport("lhr") is lhr
    assert (lhr.iata, lhr.city, lhr.elevation_ft) == ("LHR", "London", 83)
    assert [r.ends for r in lhr.runways] == [("09L", "27R"), ("09R", "27L")]
    assert find_airport("ZZZZ") is None
    near = [a.icao for a in airports_near(lhr.latitude, lhr.longitude, 50)]
    assert near[0] == "EGLL"
    assert {"EGKK", "EGLC"} <= set(near)


def test_runway_ends_and_parallels() -> None:
    lhr = airport("EGLL")
    assert lined_up(lhr, 268) == "27"  # parallels: the number only, never a guessed L/R
    assert lined_up(lhr, 180) is None
    ams = airport("EHAM")
    assert lined_up(ams, 222) == "22"
    assert lined_up(ams, 60) == "06"


def test_flight_numbers_to_callsigns() -> None:
    assert callsigns_for("BA 0117") == ("BA117", "BAW117", "CFE117", "EFW117")
    assert callsigns_for("BAW37J") == ("BAW37J",)
    assert callsigns_for("b6501")[1] == "JBU501"
    assert callsigns_for("  ") == ()


# -- maths and classification --------------------------------------------------------------


def test_eta_and_geometry() -> None:
    assert eta_minutes(10.0, 162) == pytest.approx(10 / (162 * 1.852) * 60)
    assert eta_minutes(10.0, 20) is None  # too slow to say
    assert eta_minutes(10.0, None) is None
    assert angle_between(350, 10) == 20
    assert angle_between(90, 270) == 180
    lhr = airport("EGLL")
    assert cross_track_km(51.47, -1.0, 90.0, lhr) < 1.0  # due west, flying east: on the line
    assert cross_track_km(51.60, -1.0, 90.0, lhr) == pytest.approx(14.5, abs=0.5)


def test_jfk_traffic_is_split_between_new_york_airports() -> None:
    traffic = jfk_traffic()
    jfk = airport("KJFK")
    near = airports_near(jfk.latitude, jfk.longitude, 90)
    board = classify(traffic, jfk, 60.0, 10000, near)
    assert [m.label for m in board.arrivals] == ["JBU501", "BAW37J", "SWA1677", "AAL2225"]
    assert [m.phase for m in board.arrivals[:2]] == [Phase.FINAL, Phase.FINAL]
    assert board.arrivals[0].eta_min is not None
    assert board.arrivals[0].eta_min < board.arrivals[1].eta_min  # type: ignore[operator]
    assert [m.label for m in board.departures] == ["RAM201N", "ANZ1", "UAL2003"]
    assert board.landing_runway == "31"
    assert len(board.on_ground) == 37
    lga = classify(traffic, airport("KLGA"), 60.0, 10000, near)
    assert "RPA5605" in [m.label for m in lga.arrivals]  # LaGuardia's, not JFK's
    assert lga.landing_runway == "22"
    assert not {m.label for m in lga.arrivals} & {m.label for m in board.arrivals}


def test_altitude_gate_and_radius() -> None:
    traffic = jfk_traffic()
    jfk = airport("KJFK")
    low = classify(traffic, jfk, 60.0, 5000)
    assert all(m.height_ft <= 5000 for m in low.arrivals)
    small = classify(traffic, jfk, 10.0, 10000)
    assert all(m.distance_km <= 10 for m in (*small.arrivals, *small.departures))


# -- the schedule provider -----------------------------------------------------------------


def test_fids_documented_shape_parses() -> None:
    schedule = jfk_schedule()
    deps = schedule.departures
    assert [f.number for f in deps] == ["LH903", "BA178", "AF1381", "IB3171"]  # cargo dropped
    ba = deps[1]
    assert ba.codeshares == ("AA6135",)
    assert (ba.gate, ba.terminal, ba.other_code, ba.other_name) == ("A10", "5", "LHR", "London")
    assert ba.scheduled.utcoffset() == timedelta(hours=-5)
    assert ba.scheduled.strftime("%H:%M") == "09:20"  # airport-local
    assert deps[0].runway_time is not None
    arrs = schedule.arrivals
    assert [f.number for f in arrs] == ["EI158", "BA117", "LX318", "BA1445"]
    assert arrs[1].callsign == "BAW37J"


def test_remarks_read_like_a_fids() -> None:
    deps = {f.number: f for f in jfk_schedule().departures}
    arrs = {f.number: f for f in jfk_schedule().arrivals}
    assert remark(deps["BA178"]).text == "BOARDING"
    assert remark(deps["AF1381"]).text == "DLY 10:10"
    assert remark(deps["IB3171"]).text == "CANCELLED"
    assert remark(deps["LH903"]).text == "DEP 09:09"
    assert remark(arrs["EI158"]).text == "LND 08:49"
    assert remark(arrs["BA117"]).text == "APPROACH"
    assert remark(arrs["BA117"], Phase.FINAL).text == "FINAL"
    assert remark(arrs["LX318"]).text == "DLY 10:05"
    assert remark(arrs["BA1445"]).text == "SCHEDULED"  # no live information: not "on time"


def test_request_budget() -> None:
    assert calls_per_day(timedelta(minutes=240)) == 6
    assert units_per_month(timedelta(minutes=240)) == 360  # within the 400-unit free plan
    assert units_per_month(timedelta(minutes=15)) == 5760


@pytest.mark.parametrize(
    ("gateway", "host", "header"),
    [
        ("rapidapi", "aerodatabox.p.rapidapi.com", "x-rapidapi-key"),
        ("apimarket", "prod.api.market", "x-api-market-key"),
        ("direct", "api.aerodatabox.com", "x-api-key"),
    ],
)
async def test_fids_request_shape(gateway: Any, host: str, header: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=text("aerodatabox_fids_documented_shape.json"))

    provider = AeroDataBoxFids(
        airport("KJFK"), api_key="secret", gateway=gateway, refresh=timedelta(minutes=240)
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        schedule = await provider.fetch(client)
    assert len(schedule.arrivals) == 4
    request = seen[0]
    assert request.url.host == host
    assert request.url.path.endswith("/flights/airports/icao/KJFK")
    assert request.headers[header] == "secret"
    params = request.url.params
    assert (params["direction"], params["withCodeshared"], params["withCargo"]) == (
        "Both",
        "true",
        "false",
    )
    assert (params["offsetMinutes"], params["durationMinutes"]) == ("-60", "480")
    assert "secret" not in str(provider.key)


def test_simulated_schedule_is_deterministic_and_covers_statuses() -> None:
    sim = SimulatedSchedule(airport("EGLL"))
    a, b = sim.sample(NOON), sim.sample(NOON)
    assert a == b
    statuses = {f.status for f in (*a.departures, *a.arrivals)}
    assert {"Departed", "Boarding", "GateClosed", "Arrived", "Approaching", "Canceled"} <= statuses
    assert all(f.number.startswith("ZZ") for f in a.departures)


# -- config --------------------------------------------------------------------------------


def test_config_validation() -> None:
    assert AirportBoardConfig(airport="lhr").airport == "LHR"
    with pytest.raises(ValueError, match="ICAO"):
        AirportBoardConfig(airport="LONDON")
    with pytest.raises(ValueError, match="not in the airport table"):
        AirportBoardConfig(airport="ZZZZ")
    with pytest.raises(ValueError, match="http"):
        AirportBoardConfig(receiver_url="file:///etc/passwd")
    assert AirportBoardConfig(watch="ba 117, BAW37J").watch == ["BA117", "BAW37J"]


# -- screens -------------------------------------------------------------------------------


@pytest.mark.parametrize("show", ["arrivals", "departures"])
@pytest.mark.parametrize("size", SIZES)
async def test_live_boards(tmp_path: Path, show: Any, size: tuple[int, int]) -> None:
    config = AirportBoardConfig(airport="KJFK", show=show)
    image = await render(config, {"adsb-lol": jfk_traffic()}, size, JFK_AT)
    assert_golden(image, f"airport_live_{show}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize("size", SIZES)
async def test_live_idle_at_night(tmp_path: Path, size: tuple[int, int]) -> None:
    night = parse_readsb_json(text("adsblol_point_lhr_night.json"))
    at = night.observed_at or NOON
    image = await render(AirportBoardConfig(), {"adsb-lol": night}, size, at)
    assert_golden(image, f"airport_idle_{size[0]}x{size[1]}", tmp_path)


async def test_live_simulated(tmp_path: Path) -> None:
    sim = SimulatedTraffic(51.4707, -0.4599).sample(NOON)
    data = {"adsb-lol": snapshot(sim, NOON, simulated=True)}
    image = await render(AirportBoardConfig(show="arrivals"), data, (128, 64), NOON)
    assert_golden(image, "airport_live_sim_128x64", tmp_path)


@pytest.mark.parametrize("show", ["arrivals", "departures"])
@pytest.mark.parametrize("size", SIZES)
async def test_scheduled_boards_with_live_hint(
    tmp_path: Path, show: Any, size: tuple[int, int]
) -> None:
    config = AirportBoardConfig(
        airport="KJFK", show=show, schedule_source="aerodatabox-paid", page_seconds=120
    )
    data = {"aerodatabox": jfk_schedule(), "adsb-lol": jfk_traffic()}
    image = await render(config, data, size, SCHEDULE_NOW, KEY)
    assert_golden(image, f"airport_sched_{show}_{size[0]}x{size[1]}", tmp_path)


async def test_scheduled_simulated(tmp_path: Path) -> None:
    sched = SimulatedSchedule(airport("EGLL")).sample(NOON)
    config = AirportBoardConfig(show="departures", schedule_source="aerodatabox-paid")
    data = {"aerodatabox": snapshot(sched, NOON, simulated=True), "adsb-lol": None}
    image = await render(config, data, (128, 64), NOON, KEY)
    assert_golden(image, "airport_sched_sim_128x64", tmp_path)


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://example.invalid")
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError("refused", request=request, response=response)


@pytest.mark.parametrize(
    ("name", "config", "data", "secrets"),
    [
        ("waiting", AirportBoardConfig(), {"adsb-lol": None}, {}),
        ("error", AirportBoardConfig(), {"adsb-lol": httpx.ConnectError("refused")}, {}),
        ("nokey", AirportBoardConfig(schedule_source="aerodatabox-paid"), {}, {}),
        (
            "rejected",
            AirportBoardConfig(schedule_source="aerodatabox-paid"),
            {"aerodatabox": _http_error(403)},
            KEY,
        ),
        ("noreceiver", AirportBoardConfig(live_source="receiver"), {}, {}),
    ],
)
async def test_states(
    tmp_path: Path, name: str, config: AirportBoardConfig, data: Any, secrets: Any
) -> None:
    image = await render(config, data, (128, 64), NOON, secrets)
    assert_golden(image, f"airport_{name}_128x64", tmp_path)


@pytest.mark.parametrize("size", SIZES)
async def test_stale(tmp_path: Path, size: tuple[int, int]) -> None:
    old = snapshot(jfk_traffic(), JFK_AT - timedelta(hours=1), stale_after=timedelta(minutes=12))
    config = AirportBoardConfig(airport="KJFK", show="arrivals")
    image = await render(config, {"adsb-lol": old}, size, JFK_AT)
    assert_golden(image, f"airport_stale_{size[0]}x{size[1]}", tmp_path)


async def test_no_flights_and_no_outbound(tmp_path: Path) -> None:
    empty = Schedule(airport="KJFK")
    config = AirportBoardConfig(airport="KJFK", schedule_source="aerodatabox-paid")
    image = await render(config, {"aerodatabox": empty}, (128, 64), NOON, KEY)
    assert_golden(image, "airport_sched_empty_128x64", tmp_path)
    jfk = jfk_traffic()
    arrivals_only = jfk.model_copy(
        update={"aircraft": tuple(a for a in jfk.aircraft if (a.vertical_rate_fpm or 0) < 300)}
    )
    config = AirportBoardConfig(airport="KJFK", show="departures")
    image = await render(config, {"adsb-lol": arrivals_only}, (128, 64), JFK_AT)
    assert_golden(image, "airport_live_nooutbound_128x64", tmp_path)


# -- lifecycle, state, events --------------------------------------------------------------


async def test_subscriptions_per_source() -> None:
    tester = AppTester(AirportBoardApp(AirportBoardConfig()), now=NOON)
    await tester.start()
    assert set(tester.subscriptions) == {"adsb-lol"}
    provider = tester.subscriptions["adsb-lol"].provider
    assert isinstance(provider, TrafficProvider)
    assert provider.radius_nm == 33  # the watched 60 km, not three times it
    scheduled = AirportBoardConfig(schedule_source="aerodatabox-paid", live_source="off")
    tester = AppTester(AirportBoardApp(scheduled), now=NOON, secrets=KEY)
    await tester.start()
    assert set(tester.subscriptions) == {"aerodatabox"}
    url = "http://192.168.1.20/data/aircraft.json"
    receiver = AirportBoardConfig(live_source="receiver", receiver_url=url)
    tester = AppTester(AirportBoardApp(receiver), now=NOON)
    await tester.start()
    assert set(tester.subscriptions) == {"adsb-receiver"}
    nokey = AirportBoardApp(AirportBoardConfig(schedule_source="aerodatabox-paid"))
    await AppTester(nokey, now=NOON).start()
    assert nokey.health().status == "degraded"


async def test_state_and_watched_arrival_events() -> None:
    config = AirportBoardConfig(
        airport="JFK", watch=["BAW37J", "B6501", "AA1"], schedule_source="aerodatabox-paid"
    )
    data = {"adsb-lol": jfk_traffic(), "aerodatabox": jfk_schedule()}
    tester = EventTester(AirportBoardApp(config), now=SCHEDULE_NOW, data=data, secrets=KEY)
    await tester.start()
    assert sorted(e.title for e in tester.events) == ["BAW37J ON FINAL", "JBU501 ON FINAL"]
    assert all(e.kind == "airport.arrival" for e in tester.events)
    assert {e.dedupe_key for e in tester.events} == {"airport:KJFK:BAW37J", "airport:KJFK:JBU501"}
    await tester.app.update(UpdateContext(SCHEDULE_NOW + timedelta(seconds=10), lambda: None))
    assert len(tester.events) == 2  # announced once
    state = tester.app.state()
    json.dumps(state)
    assert state["airport"]["iata"] == "JFK"
    assert state["live"]["times_are_estimates"] is True
    assert state["live"]["landing_runway_est"] == "31"
    ba = next(f for f in state["scheduled"]["arrivals"] if f["number"] == "BA117")
    assert ba["live_phase"] == "FINAL"  # one aircraft with that callsign: a safe match
    assert "aerodatabox_api_key" not in json.dumps(state)
    assert state["attribution"][0] == "Aircraft data from adsb.lol (ODbL 1.0)"


async def test_ambiguous_callsign_gets_no_live_hint() -> None:
    schedule = jfk_schedule()
    twin = schedule.arrivals[1].model_copy(update={"number": "BA9999"})
    doubled = schedule.model_copy(update={"arrivals": (*schedule.arrivals, twin)})
    config = AirportBoardConfig(airport="KJFK", schedule_source="aerodatabox-paid")
    data = {"adsb-lol": jfk_traffic(), "aerodatabox": doubled}
    tester = AppTester(AirportBoardApp(config), now=SCHEDULE_NOW, data=data, secrets=KEY)
    await tester.start()
    assert all(f["live_phase"] is None for f in tester.app.state()["scheduled"]["arrivals"])


@pytest.mark.parametrize("simulated", ["adsb-lol", "aerodatabox"])
async def test_mixed_sources_only_raise_genuine_arrivals(simulated: str) -> None:
    config = AirportBoardConfig(
        airport="JFK", watch=["BAW37J", "B6501", "AA1"], schedule_source="aerodatabox-paid"
    )
    data = {
        "adsb-lol": snapshot(jfk_traffic(), SCHEDULE_NOW, simulated=simulated == "adsb-lol"),
        "aerodatabox": snapshot(jfk_schedule(), SCHEDULE_NOW, simulated=simulated == "aerodatabox"),
    }
    tester = EventTester(AirportBoardApp(config), now=SCHEDULE_NOW, data=data, secrets=KEY)
    await tester.start()
    assert all(e.kind == "airport.arrival" for e in tester.events)
    expected = (
        ["BA117 ON FINAL"] if simulated == "adsb-lol" else ["BAW37J ON FINAL", "JBU501 ON FINAL"]
    )
    assert sorted(e.title for e in tester.events) == expected
