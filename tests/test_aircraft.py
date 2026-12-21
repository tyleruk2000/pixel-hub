"""Aircraft overhead: providers parsed from recorded payloads, request shapes, the
geometry, the simulated traffic, every screen at 128x64 and 64x32, and events.

Fixtures: ``adsblol_point_jfk.json`` and ``adsblol_point_lhr_night.json`` are real
adsb.lol answers (trimmed); ``receiver_aircraft.json`` holds the same real aircraft
objects in the readsb ``aircraft.json`` envelope (``now`` in seconds), as a local
receiver serves them; ``adsbdb_callsign_edv5204.json`` is a real adsbdb answer.
``opensky_states_documented_shape.json`` is NOT a recording (the OpenSky API was not
reachable): it follows the documented state-vector array layout with values
converted from the adsb.lol aircraft.
"""

from __future__ import annotations

import dataclasses
import json
import zoneinfo
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from pixelhub.apps.aircraft import AircraftApp, AircraftConfig
from pixelhub.apps.aircraft_art import Silhouette, arrow, silhouette
from pixelhub.apps.aircraft_events import fields_near, movements
from pixelhub.apps.aircraft_sky import (
    Filters,
    distance_text,
    route_progress,
    silhouette_for,
    sky,
)
from pixelhub.apps.aircraft_status import (
    ACCENTS,
    CIVIL,
    accent,
    altitude_words,
    compact_altitude,
    compact_rate,
    status,
)
from pixelhub.providers import ProviderManager
from pixelhub.providers.adsb import (
    AdsbExchangeTraffic,
    AdsbLolTraffic,
    ReceiverTraffic,
    SimulatedTraffic,
    Traffic,
    parse_readsb_json,
    query_radius_nm,
)
from pixelhub.providers.adsb_routes import RouteLookup, parse_adsbdb_json
from pixelhub.providers.aircraft_types import type_name
from pixelhub.providers.airlines import airline_for
from pixelhub.providers.aviationweather import StationReports, parse_metar_json
from pixelhub.providers.geo import bearing_deg, compass_point, destination, distance_km
from pixelhub.providers.netguard import BlockedURLError
from pixelhub.providers.opensky import OpenSkyTraffic, bounding_box, parse_opensky_json
from pixelhub.sdk import AppEvent, Location, Preferences, UpdateContext, load_font
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.providers.fakes import FakeClock, settle

FIXTURES = Path(__file__).resolve().parent / "fixtures"
JFK = Preferences(location=Location("JFK", 40.64, -73.78), units="imperial")
LHR = Preferences(location=Location("Heathrow", 51.47, -0.45))
SIZES = ((128, 64), (64, 32))


def text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def jfk() -> Traffic:
    return parse_readsb_json(text("adsblol_point_jfk.json"))


AT = datetime(2026, 11, 29, 0, 56, 0, tzinfo=UTC)


@dataclass
class EventTester(AppTester):
    """AppTester that records ``ctx.emit_event`` calls."""

    events: list[AppEvent] = field(default_factory=list)

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(), _emit_event=self.events.append, app_id=self.app.manifest.id
        )


async def render(
    config: AircraftConfig,
    data: Mapping[str, object],
    size: tuple[int, int],
    *,
    prefs: Preferences = JFK,
    at: datetime | None = None,
) -> Any:
    when = at or jfk().observed_at or AT
    tester = AppTester(AircraftApp(config), now=when, preferences=prefs, data=data)
    await tester.start()
    return tester.render(*size, now=when).image


def page_time(page: int, pages: int, dwell: int = 8) -> datetime:
    base = jfk().observed_at or AT
    start = base - timedelta(seconds=base.timestamp() % (dwell * pages))
    return start + timedelta(seconds=dwell * page)


# -- parsing ------------------------------------------------------------------------------


def test_adsb_lol_payload_parses() -> None:
    traffic = jfk()
    now_ms = json.loads(text("adsblol_point_jfk.json"))["now"]
    assert traffic.observed_at == datetime.fromtimestamp(now_ms / 1000, UTC)
    assert len(traffic.aircraft) == 13
    edv = next(a for a in traffic.aircraft if a.callsign == "EDV5364")
    assert edv.type_code == "CRJ9"
    assert edv.registration == "N830SK"
    assert edv.altitude_ft == 375
    assert edv.vertical_rate_fpm is not None
    assert edv.vertical_rate_fpm < 0
    assert edv.category == "A3"
    grounded = [a for a in traffic.aircraft if a.on_ground]
    assert grounded
    assert all(a.altitude_ft is None for a in grounded)


def test_receiver_envelope_gives_the_same_aircraft() -> None:
    online, local = jfk(), parse_readsb_json(text("receiver_aircraft.json"))
    assert local.aircraft == online.aircraft
    assert local.observed_at is not None
    assert online.observed_at is not None
    assert abs((local.observed_at - online.observed_at).total_seconds()) < 0.01


def test_parser_drops_old_positions_and_flags_emergencies() -> None:
    payload = {
        "now": 1795913749.0,
        "aircraft": [
            {"hex": "AA0001", "lat": 1.0, "lon": 2.0, "seen_pos": 301.0},
            {"hex": "AA0002", "lat": 1.0, "lon": 2.0, "squawk": "7700", "alt_baro": 900},
            {"hex": "AA0003", "flight": "  ", "lat": 1.0, "lon": 2.0, "dbFlags": 1},
            {"hex": "AA0004"},
            {"hex": "AA0005", "lat": 1.0, "lon": 2.0, "altitude": 3000, "speed": 120},
        ],
    }
    traffic = parse_readsb_json(json.dumps(payload))
    assert [a.hex for a in traffic.aircraft] == ["aa0002", "aa0003", "aa0005"]
    assert traffic.aircraft[0].emergency == "emergency"
    assert traffic.aircraft[1].callsign is None
    assert traffic.aircraft[1].military is True
    assert traffic.aircraft[2].altitude_ft == 3000  # older dump1090 keys
    assert traffic.aircraft[2].ground_speed_kt == 120


def test_adsbdb_route_parses() -> None:
    route = parse_adsbdb_json(text("adsbdb_callsign_edv5204.json"))
    assert route is not None
    assert (route.origin.code, route.destination.code) == ("CLT", "LGA")
    assert route.airline == "Endeavor Air"
    assert parse_adsbdb_json('{"response": "unknown callsign"}') is None


def test_opensky_documented_shape_parses() -> None:
    traffic = parse_opensky_json(text("opensky_states_documented_shape.json"))
    assert len(traffic.aircraft) == 4
    first = traffic.aircraft[0]
    assert first.callsign == "EDV5364"
    assert first.category == "A3"
    assert first.altitude_ft == pytest.approx(375, abs=1)
    assert first.ground_speed_kt == pytest.approx(131, abs=1)


def test_opensky_box_is_one_credit() -> None:
    box = bounding_box(51.47, -0.45, query_radius_nm(25))
    area = (box["lamax"] - box["lamin"]) * (box["lomax"] - box["lomin"])
    assert area <= 25  # square degrees: the cheapest credit band


# -- requests ------------------------------------------------------------------------------


async def test_adsb_lol_request_shape_and_quota_floor() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=text("adsblol_point_jfk.json"))

    provider = AdsbLolTraffic(40.64, -73.78, 15, poll=timedelta(seconds=20))
    assert provider.refresh_interval == timedelta(seconds=180)  # no key: 500 a day
    keyed = AdsbLolTraffic(40.64, -73.78, 15, api_key="k", poll=timedelta(seconds=20))
    assert keyed.refresh_interval == timedelta(seconds=20)
    clock = FakeClock()
    async with ProviderManager(clock=clock, transport=httpx.MockTransport(handler)) as manager:
        sub = manager.subscribe(keyed)
        await settle()
        assert sub.snapshot is not None
        assert len(sub.snapshot.value.aircraft) == 13
    assert str(seen[0].url) == "https://api.adsb.lol/v2/point/40.6400/-73.7800/45"
    assert seen[0].headers["x-api-key"] == "k"
    assert "k" not in str(keyed.key)


async def test_adsb_exchange_request_shape() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=text("adsblol_point_jfk.json"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = AdsbExchangeTraffic(40.64, -73.78, 15, api_key="paid")
        traffic = await provider.fetch(client)
    assert len(traffic.aircraft) == 13
    assert seen[0].url.host == "gateway.adsbexchange.com"
    assert seen[0].url.path == "/api/aircraft/v2/lat/40.6400/lon/-73.7800/dist/45"
    assert seen[0].headers["x-api-key"] == "paid"


async def test_opensky_oauth_token_is_fetched_once_and_dropped_on_error() -> None:
    calls: list[str] = []
    fail = {"states": False}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "auth.opensky-network.org":
            assert b"grant_type=client_credentials" in request.content
            return httpx.Response(200, json={"access_token": f"t{len(calls)}", "expires_in": 1800})
        if fail["states"]:
            return httpx.Response(401)
        assert request.headers["authorization"].startswith("Bearer t")
        assert request.url.params["extended"] == "1"
        return httpx.Response(200, text=text("opensky_states_documented_shape.json"))

    provider = OpenSkyTraffic(40.64, -73.78, 15, client_id="id", client_secret="secret")
    assert provider.refresh_interval == timedelta(minutes=1)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await provider.fetch(client)
        await provider.fetch(client)
        assert calls.count("auth.opensky-network.org") == 1
        fail["states"] = True
        with pytest.raises(httpx.HTTPStatusError):
            await provider.fetch(client)
        fail["states"] = False
        await provider.fetch(client)
    assert calls.count("auth.opensky-network.org") == 2
    anonymous = OpenSkyTraffic(40.64, -73.78, 15)
    assert anonymous.refresh_interval == timedelta(minutes=5)


async def test_receiver_url_goes_through_the_ssrf_guard() -> None:
    provider = ReceiverTraffic("http://169.254.169.254/data/aircraft.json", 51.0, 0.0, 10)
    async with httpx.AsyncClient() as client:
        with pytest.raises(BlockedURLError):
            await provider.fetch(client)


async def test_route_lookup_caches_budgets_and_never_raises() -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        callsign = request.url.path.rsplit("/", 1)[-1]
        hits.append(callsign)
        if callsign == "EDV5204":
            return httpx.Response(200, text=text("adsbdb_callsign_edv5204.json"))
        if callsign == "BAD1":
            return httpx.Response(500)
        return httpx.Response(404, json={"response": "unknown callsign"})

    now = [0.0]
    lookup = RouteLookup(clock=lambda: now[0])
    wanted = ["EDV5204", "N200PK", "BAD1", "XYZ9", "AAL1", "UAL2"]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        routes = await lookup.lookup(client, wanted)
        assert [r.callsign for r in routes] == ["EDV5204"]
        assert hits == ["EDV5204", "BAD1", "XYZ9"]  # registrations skipped, 3 per call
        await lookup.lookup(client, wanted)
        assert hits[3:] == ["AAL1", "UAL2"]
        now[0] += 11 * 60  # the failed one is retried after ten minutes, not before
        await lookup.lookup(client, wanted)
        assert hits[5:] == ["BAD1"]


# -- geometry and the sky ------------------------------------------------------------------


def test_great_circle_helpers() -> None:
    assert distance_km(51.5074, -0.1278, 48.8566, 2.3522) == pytest.approx(343.5, abs=0.5)
    assert bearing_deg(51.5074, -0.1278, 48.8566, 2.3522) == pytest.approx(148.1, abs=0.2)
    lat, lon = destination(51.0, 0.0, 90.0, 100.0)
    assert distance_km(51.0, 0.0, lat, lon) == pytest.approx(100.0, abs=0.01)
    assert compass_point(359) == "N"
    assert compass_point(134) == "SE"


def test_distance_text_switches_to_whole_units_at_ten() -> None:
    assert distance_text(9.94, "metric") == "9.9KM"
    assert distance_text(9.97, "metric") == "10KM"
    assert distance_text(18.52, "imperial") == "10NM"


def test_airline_from_callsign() -> None:
    assert airline_for("BAW117") == "British Airways"
    assert airline_for("N200PK") is None
    assert airline_for("ZZZ123") is None


def test_sky_filters_sorts_and_checks_routes() -> None:
    traffic = jfk()
    view = sky(traffic, 40.64, -73.78, Filters(radius_km=10.0))
    assert [s.distance_km for s in view.in_range] == sorted(s.distance_km for s in view.in_range)
    assert all(not s.aircraft.on_ground for s in (*view.in_range, *view.beyond))
    assert view.in_range[0].label == "EDV5364"
    assert view.in_range[0].airline == "Endeavor Air"
    high = sky(traffic, 40.64, -73.78, Filters(radius_km=50.0, min_altitude_ft=5000))
    assert all((s.aircraft.altitude_ft or 0) >= 5000 for s in high.in_range)
    route = parse_adsbdb_json(text("adsbdb_callsign_edv5204.json"))
    assert route is not None
    assert route_progress(route, 40.0, -76.0) is not None  # between Charlotte and New York
    assert route_progress(route, 51.47, -0.45) is None  # London: not on that route


def test_silhouettes_by_category() -> None:
    traffic = SimulatedTraffic(51.47, -0.45).sample(AT)
    kinds = [silhouette_for(a) for a in traffic.aircraft]
    assert kinds == [
        Silhouette.AIRLINER,
        Silhouette.AIRLINER,
        Silhouette.LIGHT,
        Silhouette.HELICOPTER,
        Silhouette.MILITARY,
    ]
    assert (
        silhouette(Silhouette.AIRLINER, 2).width,
        silhouette(Silhouette.AIRLINER, 2).height,
    ) == (15, 15)
    assert arrow(1).width == 7


def test_simulated_traffic_is_deterministic_and_moves() -> None:
    sim = SimulatedTraffic(51.47, -0.45)
    a, b = sim.sample(AT), sim.sample(AT)
    assert a == b
    later = sim.sample(AT + timedelta(seconds=60))
    assert later.aircraft[0].latitude != a.aircraft[0].latitude
    moved = a.advanced(60).aircraft[0]
    assert moved.latitude == pytest.approx(later.aircraft[0].latitude, abs=1e-4)
    assert moved.longitude == pytest.approx(later.aircraft[0].longitude, abs=1e-4)


def old_snapshot() -> Any:
    """The fixture fetched an hour ago, with adsb.lol's 12-minute staleness."""
    at = (jfk().observed_at or AT) - timedelta(hours=1)
    return snapshot(jfk(), at, stale_after=timedelta(minutes=12))


# -- screens -------------------------------------------------------------------------------

PAGES = (("card", 0), ("card2", 1), ("table", 5))


@pytest.mark.parametrize(("name", "page"), PAGES)
@pytest.mark.parametrize("size", SIZES)
async def test_live_pages(tmp_path: Path, name: str, page: int, size: tuple[int, int]) -> None:
    data = {"adsb-lol": snapshot(jfk(), jfk().observed_at or AT)}
    canvas = await render(AircraftConfig(radius=15), data, size, at=page_time(page, 6))
    assert_golden(canvas, f"aircraft_{name}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize("layout", ["classic", "technical"])
@pytest.mark.parametrize("size", SIZES)
async def test_other_layouts(tmp_path: Path, layout: str, size: tuple[int, int]) -> None:
    data = {"adsb-lol": snapshot(jfk(), jfk().observed_at or AT)}
    config = AircraftConfig(radius=15, layout=layout)
    canvas = await render(config, data, size, at=page_time(2, 6))
    assert_golden(canvas, f"aircraft_{layout}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize("layout", ["friendly", "classic", "technical"])
@pytest.mark.parametrize("size", SIZES)
async def test_layouts_with_route(tmp_path: Path, layout: str, size: tuple[int, int]) -> None:
    at = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    sim = SimulatedTraffic(51.47, -0.45).sample(at)
    data = {"adsb-lol": snapshot(sim, at, simulated=True)}
    config = AircraftConfig(show_routes=True, show_table=False, layout=layout)
    canvas = await render(config, data, size, prefs=LHR, at=at)
    assert_golden(canvas, f"aircraft_route_{layout}_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize("size", SIZES)
async def test_sim_with_route(tmp_path: Path, size: tuple[int, int]) -> None:
    at = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
    sim = SimulatedTraffic(51.47, -0.45).sample(at)
    data = {"adsb-lol": snapshot(sim, at, simulated=True)}
    config = AircraftConfig(show_routes=True, show_table=False)
    canvas = await render(config, data, size, prefs=LHR, at=at)
    assert_golden(canvas, f"aircraft_sim_{size[0]}x{size[1]}", tmp_path)


def clear_sky() -> Traffic:
    night = parse_readsb_json(text("adsblol_point_lhr_night.json"))
    airborne = SimulatedTraffic(51.47, -0.45).sample(AT).aircraft[0]
    far = airborne.model_copy(update={"latitude": 51.9, "longitude": -0.2})
    return night.model_copy(update={"aircraft": (*night.aircraft, far)})


@pytest.mark.parametrize("size", SIZES)
async def test_idle_clock(tmp_path: Path, size: tuple[int, int]) -> None:
    data = {"adsb-lol": snapshot(clear_sky(), AT)}
    london = dataclasses.replace(LHR, timezone=zoneinfo.ZoneInfo("Europe/London"))
    canvas = await render(AircraftConfig(idle="clock"), data, size, prefs=london, at=AT)
    assert_golden(canvas, f"aircraft_idle_clock_{size[0]}x{size[1]}", tmp_path)


@pytest.mark.parametrize("size", SIZES)
async def test_idle_nearest_airport_metar(tmp_path: Path, size: tuple[int, int]) -> None:
    reports = StationReports(metars=parse_metar_json(text("awc_metar.json")))
    data = {"adsb-lol": snapshot(clear_sky(), AT), "aviationweather": snapshot(reports, AT)}
    app = AircraftApp(AircraftConfig(idle="nearest_airport_metar"))
    tester = AppTester(app, now=AT, preferences=LHR, data=data)
    await tester.start()
    stations = str(tester.subscriptions["aviationweather"].key.params[0]).split(",")
    assert stations[0] == "EGLL"
    assert len(stations) <= 3
    canvas = tester.render(*size)
    assert_golden(canvas.image, f"aircraft_idle_metar_{size[0]}x{size[1]}", tmp_path)
    assert app.state()["metar_station"] == "EGLL"


async def test_metar_idle_is_only_subscribed_when_chosen() -> None:
    tester = AppTester(AircraftApp(AircraftConfig()), now=AT, preferences=LHR)
    await tester.start()
    assert set(tester.subscriptions) == {"adsb-lol"}


@pytest.mark.parametrize("size", SIZES)
async def test_idle_sky_is_clear(tmp_path: Path, size: tuple[int, int]) -> None:
    night = parse_readsb_json(text("adsblol_point_lhr_night.json"))
    airborne = SimulatedTraffic(51.47, -0.45).sample(AT).aircraft[0]
    far = airborne.model_copy(update={"latitude": 51.9, "longitude": -0.2})
    traffic = night.model_copy(update={"aircraft": (*night.aircraft, far)})
    data = {"adsb-lol": snapshot(traffic, AT)}
    canvas = await render(AircraftConfig(), data, size, prefs=LHR, at=AT)
    assert_golden(canvas, f"aircraft_idle_{size[0]}x{size[1]}", tmp_path)


async def test_emergency_card(tmp_path: Path) -> None:
    traffic = jfk()
    first = sky(traffic, 40.64, -73.78, Filters(radius_km=30)).in_range[0].aircraft
    urgent = first.model_copy(update={"squawk": "7700", "emergency": "emergency"})
    traffic = traffic.model_copy(
        update={"aircraft": tuple(urgent if a is first else a for a in traffic.aircraft)}
    )
    data = {"adsb-lol": snapshot(traffic, traffic.observed_at or AT)}
    canvas = await render(AircraftConfig(radius=15), data, (128, 64), at=page_time(0, 6))
    assert_golden(canvas, "aircraft_emergency_128x64", tmp_path)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("waiting", None),
        ("error", httpx.ConnectError("connection refused")),
        ("stale", old_snapshot()),
    ],
)
async def test_data_states(tmp_path: Path, name: str, data: object) -> None:
    canvas = await render(AircraftConfig(radius=15), {"adsb-lol": data}, (128, 64))
    assert_golden(canvas, f"aircraft_{name}_128x64", tmp_path)


async def test_stale_compact(tmp_path: Path) -> None:
    old = snapshot(
        jfk(), (jfk().observed_at or AT) - timedelta(hours=1), stale_after=timedelta(minutes=12)
    )
    canvas = await render(AircraftConfig(radius=15), {"adsb-lol": old}, (64, 32))
    assert_golden(canvas, "aircraft_stale_64x32", tmp_path)


@pytest.mark.parametrize("size", SIZES)
async def test_needs_location(tmp_path: Path, size: tuple[int, int]) -> None:
    app = AircraftApp(AircraftConfig())
    tester = AppTester(app, now=AT, preferences=Preferences())
    await tester.start()
    assert tester.subscriptions == {}
    assert app.health().status == "degraded"
    assert_golden(tester.render(*size).image, f"aircraft_noloc_{size[0]}x{size[1]}", tmp_path)


async def test_receiver_needs_url_and_paid_source_needs_key(tmp_path: Path) -> None:
    tester = AppTester(AircraftApp(AircraftConfig(source="receiver")), now=AT, preferences=LHR)
    await tester.start()
    assert tester.subscriptions == {}
    assert_golden(tester.render(128, 64).image, "aircraft_noreceiver_128x64", tmp_path)
    paid = AppTester(
        AircraftApp(AircraftConfig(source="adsbexchange-paid")), now=AT, preferences=LHR
    )
    await paid.start()
    assert paid.subscriptions == {}
    keyed = AppTester(
        AircraftApp(AircraftConfig(source="adsbexchange-paid")),
        now=AT,
        preferences=LHR,
        secrets={"adsbexchange_api_key": "k"},
    )
    await keyed.start()
    assert set(keyed.subscriptions) == {"adsbexchange"}


async def test_sources_subscribe_to_their_provider() -> None:
    url = "http://192.168.1.20/tar1090/data/aircraft.json"
    for source, provider_id in (
        ("online", "adsb-lol"),
        ("receiver", "adsb-receiver"),
        ("opensky", "opensky"),
    ):
        config = AircraftConfig(source=source, receiver_url=url)
        tester = AppTester(AircraftApp(config), now=AT, preferences=LHR)
        await tester.start()
        assert set(tester.subscriptions) == {provider_id}


def test_config_validation() -> None:
    with pytest.raises(ValueError, match="http"):
        AircraftConfig(receiver_url="file:///etc/passwd")
    assert AircraftConfig(receiver_url="  ").receiver_url is None


async def test_state_and_overhead_events() -> None:
    at = jfk().observed_at or AT
    data = {"adsb-lol": snapshot(jfk(), at)}
    config = AircraftConfig(radius=15, notify=True, notify_radius=1.5)
    tester = EventTester(AircraftApp(config), now=at, preferences=JFK, data=data)
    await tester.start()
    assert [e.kind for e in tester.events] == ["aircraft.overhead", "aircraft.overhead"]
    first = tester.events[0]
    assert first.title == "EDV5364 OVERHEAD"
    edv = next(a for a in jfk().aircraft if a.callsign == "EDV5364")
    assert first.dedupe_key == f"aircraft:{edv.hex}"
    assert first.detail is not None
    assert "Endeavor Air CRJ9 375FT" in first.detail
    await tester.app.update(_update_context(tester, at + timedelta(seconds=5)))
    assert len(tester.events) == 2  # each aircraft is announced once
    state = tester.app.state()
    assert state["source"] == "online"
    assert state["units"] == "imperial"
    assert state["aircraft"][0]["callsign"] == "EDV5364"
    assert state["aircraft"][0]["silhouette"] == "airliner"
    assert state["last_seen"]["label"] == "EDV5364"
    assert state["attribution"] == ["Aircraft data from adsb.lol (ODbL 1.0)"]
    json.dumps(state)


def _update_context(tester: AppTester, at: datetime) -> UpdateContext:
    return UpdateContext(at, lambda: None, tester.preferences)


# -- v2: words, numbers, colours, ageing, movements ----------------------------------------


def sighting_for(callsign: str, **changes: Any) -> Any:
    """A sighting from the recorded JFK traffic, with fields changed."""
    view = sky(jfk(), 40.64, -73.78, Filters(radius_km=50))
    s = next(x for x in view.in_range if x.label == callsign)
    return dataclasses.replace(s, aircraft=s.aircraft.model_copy(update=changes))


def test_type_names() -> None:
    assert type_name("B789") == "787-9"
    assert type_name("a21n") == "A321neo"
    assert type_name("ZZZZ") == "ZZZZ"  # unknown: the code itself
    assert type_name(None) is None


def test_number_formats() -> None:
    assert compact_altitude(9876, "imperial") == "9.9KFT"
    assert compact_altitude(850, "imperial") == "850FT"
    assert compact_altitude(9876, "metric") == "3010M"
    assert compact_rate(1180, "imperial") == "+1.2KFPM"
    assert compact_rate(-400, "imperial") == "-400FPM"
    assert compact_rate(50, "imperial") == "0"
    assert compact_rate(1200, "metric") == "+6.1M/S"
    assert altitude_words(4120, "imperial") == "4,100 FT"
    assert altitude_words(36000, "metric") == "10,970 M"


def test_status_sentences_come_only_from_data() -> None:
    climbing = status(sighting_for("DAL684"), "imperial")
    assert climbing.phase == "CLIMBING THROUGH 2,100 FT"
    assert climbing.phase_short == "CLIMBING"
    assert climbing.route is None  # no route data: nothing about destinations
    assert climbing.near == "NEAR JFK"
    level = status(sighting_for("DAL684", vertical_rate_fpm=0, altitude_ft=36000), "imperial")
    assert level.phase == "CRUISING AT 36,000 FT"
    ground = status(sighting_for("DAL684", on_ground=True, altitude_ft=None), "imperial")
    assert ground.phase == "ON THE GROUND"
    unknown = status(sighting_for("DAL684", altitude_ft=None, vertical_rate_fpm=None), "imperial")
    assert unknown.phase is None
    assert unknown.candidates()[0].endswith("NM W")


def test_status_line_fits_and_prefers_what_matters() -> None:
    font = load_font("4x6")
    words = status(sighting_for("DAL684"), "imperial")
    assert words.line(font, 200) == "CLIMBING THROUGH 2,100 FT · NEAR JFK · 2.4NM W"
    assert words.line(font, 124) == "CLIMBING THROUGH 2,100 FT"
    assert words.line(font, 62) == "CLIMBING"
    assert all(font.text_width(words.line(font, w)) <= w for w in (40, 62, 100, 124))


def test_arrival_estimate_is_labelled_and_needs_a_route() -> None:
    route = parse_adsbdb_json(text("adsbdb_callsign_edv5204.json"))
    assert route is not None
    s = sighting_for("DAL684", latitude=40.5, longitude=-74.2, vertical_rate_fpm=-900)
    near_lga = dataclasses.replace(s, route=route, progress=0.95)
    words = status(near_lga, "imperial")
    assert words.route is not None
    assert words.route.startswith("ARRIVING NEW YORK ~")
    assert words.route.endswith("MIN EST")
    departing = dataclasses.replace(near_lga, progress=0.05)
    climbing = dataclasses.replace(
        departing, aircraft=departing.aircraft.model_copy(update={"vertical_rate_fpm": 1500})
    )
    assert status(climbing, "imperial").route == "OUT OF CHARLOTTE"
    cruising = dataclasses.replace(
        near_lga, aircraft=near_lga.aircraft.model_copy(update={"vertical_rate_fpm": 0})
    )
    plain = status(cruising, "imperial")
    assert plain.route == "TO NEW YORK"
    assert all("NEW YORK" not in c for c in plain.candidates(route_shown=True))


def test_accent_colours() -> None:
    assert accent(sighting_for("DAL684")) == ACCENTS["DAL"]
    assert accent(sighting_for("DAL684"), by_airline=False) == CIVIL
    assert accent(sighting_for("DAL684", emergency="emergency")) == (235, 45, 45)
    assert accent(sighting_for("N200PK")) == CIVIL


def test_aircraft_not_heard_recently_are_dropped() -> None:
    traffic = jfk()
    old = traffic.aircraft[0].model_copy(update={"seen_s": 90.0})
    traffic = traffic.model_copy(update={"aircraft": (old, *traffic.aircraft[1:])})
    kept = sky(traffic, 40.64, -73.78, Filters(radius_km=50, max_seen_s=60))
    assert old.hex not in {s.aircraft.hex for s in (*kept.in_range, *kept.beyond)}
    lenient = sky(traffic, 40.64, -73.78, Filters(radius_km=50, max_seen_s=120))
    assert old.hex in {s.aircraft.hex for s in lenient.in_range}


def test_landing_and_takeoff_movements_near_heathrow() -> None:
    fields = fields_near(51.47, -0.45, 25)
    assert fields[0].icao == "EGLL"
    base = SimulatedTraffic(51.47, -0.45).sample(AT).aircraft[0]
    on_final = base.model_copy(
        update={
            "hex": "400001",
            "callsign": "BAW117",
            "latitude": 51.4775,
            "longitude": -0.30,  # about 6 nm east of the field, lined up with 27R
            "altitude_ft": 1500,
            "vertical_rate_fpm": -700,
            "track_deg": 270.0,
            "ground_speed_kt": 140,
        }
    )
    departed = base.model_copy(
        update={
            "hex": "400002",
            "callsign": "EZY48KT",
            "latitude": 51.4775,
            "longitude": -0.56,  # 5 km west, climbing out on 27
            "altitude_ft": 1800,
            "vertical_rate_fpm": 2500,
            "track_deg": 270.0,
            "ground_speed_kt": 170,
        }
    )
    cruising = base.model_copy(update={"hex": "400003", "altitude_ft": 36000})
    traffic = Traffic(aircraft=(on_final, departed, cruising), observed_at=AT)
    events = {e.kind: e for e in movements(traffic, fields, "imperial")}
    assert set(events) == {"aircraft.landing", "aircraft.takeoff"}
    assert events["aircraft.landing"].title == "BAW117 LANDING LHR"
    assert "RWY 27" in events["aircraft.landing"].detail
    assert "EST" in events["aircraft.landing"].detail
    assert events["aircraft.takeoff"].title == "EZY48KT DEPARTED LHR"


async def test_movement_events_are_emitted_once() -> None:
    config = AircraftConfig(notify_movements=True)
    base = SimulatedTraffic(51.47, -0.45).sample(AT).aircraft[0]
    on_final = base.model_copy(
        update={
            "latitude": 51.4775,
            "longitude": -0.30,
            "altitude_ft": 1500,
            "vertical_rate_fpm": -700,
            "track_deg": 270.0,
            "ground_speed_kt": 140,
        }
    )
    data = {"adsb-lol": snapshot(Traffic(aircraft=(on_final,), observed_at=AT), AT)}
    tester = EventTester(AircraftApp(config), now=AT, preferences=LHR, data=data)
    await tester.start()
    await tester.app.update(_update_context(tester, AT + timedelta(seconds=5)))
    assert [e.kind for e in tester.events] == ["aircraft.landing"]
