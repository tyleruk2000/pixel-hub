"""Track a flight: identifiers, the adsb.lol lookup (recorded live answers), quota,
the simulated flight, honest estimates, events, map maths, the bundled basemap and
its builder, and the page in every state and size (goldens)."""

from __future__ import annotations

import dataclasses
import itertools
import json
import sys
import zoneinfo
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from pixelhub.apps.aircraft import AircraftApp, AircraftConfig
from pixelhub.apps.aircraft_track import (
    APPROACH_MIN,
    TrackedFlight,
    Tracker,
    eta_minutes,
    scheduled,
    status,
)
from pixelhub.apps.aircraft_track_view import duration, headline
from pixelhub.providers.adsb import Aircraft, Traffic, parse_readsb_json
from pixelhub.providers.adsb_track import (
    LOOKUP_UNKEYED_MIN,
    Ident,
    SimulatedTrackedFlight,
    TrackedFlightProvider,
    daily_requests,
    parse_ident,
    pick,
)
from pixelhub.providers.geo import distance_km
from pixelhub.sdk import (
    AppEvent,
    HealthState,
    Location,
    Preferences,
    RenderContext,
    RenderProfile,
    UpdateContext,
)
from pixelhub.sdk.basemap import basemap, decode
from pixelhub.sdk.mapping import (
    AzimuthalView,
    clip_polygon,
    fit_azimuthal,
    fit_equirect,
    great_circle,
    split_antimeridian,
    unwrap,
    wrap,
)
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.test_hires_apps import REFERENCE, TWO, assert_paper

if TYPE_CHECKING:
    from collections.abc import Mapping

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
PREFS = Preferences(
    location=Location("London", 51.5, -0.12),
    timezone=zoneinfo.ZoneInfo("Europe/London"),
    units="imperial",
)
FLIGHT = {
    "flight": "BA118",
    "label": "Papa",
    "origin": "BLR",
    "destination": "LHR",
    "arrives": "12:45",
}
SIM = SimulatedTrackedFlight(Ident("callsign", "BAW118"), ("BLR", "LHR"))
BASE = datetime(2026, 11, 29, 0, 0, tzinfo=UTC)
CYCLE = BASE - timedelta(seconds=BASE.timestamp() % SIM.period_s)


def phase_at(fraction: float) -> datetime:
    return CYCLE + timedelta(seconds=SIM.period_s * fraction)


# -- identifiers and the lookup ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("BA118", "callsign", "BAW118"),
        ("ba 0118", "callsign", "BAW118"),
        ("BAW118", "callsign", "BAW118"),
        ("U2 8023", "callsign", "EZY8023"),
        ("EZY48KT", "callsign", "EZY48KT"),
        ("G-YMMH", "reg", "G-YMMH"),
        ("N123AB", "reg", "N123AB"),
        ("reg:D-ANRJ", "reg", "D-ANRJ"),
        ("4CA1D3", "hex", "4ca1d3"),
        ("hex:400123", "hex", "400123"),
    ],
)
def test_identifiers(text: str, kind: str, value: str) -> None:
    assert parse_ident(text) == Ident(kind, value)  # type: ignore[arg-type]


def test_bad_identifiers_are_refused() -> None:
    with pytest.raises(ValueError, match="flight number"):
        parse_ident("not a flight!")
    with pytest.raises(ValueError, match="airport table"):
        TrackedFlight(flight="BA118", origin="ZZZZ")
    with pytest.raises(ValueError, match="HH:MM"):
        TrackedFlight(flight="BA118", arrives="noon")


@pytest.mark.parametrize(
    ("ident", "fixture", "path"),
    [
        (Ident("callsign", "CFG017"), "adsblol_callsign_cfg017.json", "/v2/callsign/CFG017"),
        (Ident("reg", "D-ANRJ"), "adsblol_reg_d-anrj.json", "/v2/reg/D-ANRJ"),
        (Ident("hex", "3c7a4a"), "adsblol_hex_3c7a4a.json", "/v2/hex/3c7a4a"),
    ],
)
async def test_lookup_requests_and_recorded_answers(ident: Ident, fixture: str, path: str) -> None:
    """The three lookups, recorded from the live API on 2026-11-29."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=(FIXTURES / fixture).read_text(encoding="utf-8"))

    provider = TrackedFlightProvider(ident, api_key="k")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        traffic = await provider.fetch(client)
    assert seen[0].url.path == path
    assert seen[0].headers["x-api-key"] == "k"
    (plane,) = traffic.aircraft
    assert plane.hex == "3c7a4a"
    assert plane.callsign == "CFG017"
    assert plane.registration == "D-ANRJ"
    assert plane.type_code == "A339"
    assert not plane.on_ground


def test_empty_answer_and_picking_the_freshest() -> None:
    empty = parse_readsb_json('{"ac": [], "msg": "No error", "now": 1795924395501, "total": 0}')
    assert pick(empty, Ident("callsign", "BAW118")) is None
    a = Aircraft(hex="aaaaaa", latitude=0, longitude=0, seen_s=40)
    b = Aircraft(hex="bbbbbb", latitude=0, longitude=0, seen_s=2)
    assert pick(Traffic(aircraft=(a, b)), Ident("callsign", "X")) is b


def test_quota_floor_and_budget() -> None:
    unkeyed = TrackedFlightProvider(Ident("callsign", "BAW118"), poll=timedelta(minutes=1))
    assert unkeyed.refresh_interval == LOOKUP_UNKEYED_MIN
    assert unkeyed.id == "adsb-lol"  # requests are spaced with the area query
    keyed = TrackedFlightProvider(
        Ident("callsign", "BAW118"), api_key="k", poll=timedelta(minutes=1)
    )
    assert keyed.refresh_interval == timedelta(minutes=1)
    assert daily_requests(1, timedelta(minutes=6), None) == 240
    assert daily_requests(2, timedelta(minutes=6), timedelta(minutes=4)) == 840


async def test_health_warns_when_the_free_quota_would_be_exceeded() -> None:
    flights = [TrackedFlight(**FLIGHT), TrackedFlight(flight="BA117")]
    config = AircraftConfig(source="online", tracked=flights)
    tester = AppTester(AircraftApp(config), now=BASE, preferences=PREFS, data={"adsb-lol": None})
    await tester.start()
    health = tester.app.health()
    assert health.status is HealthState.DEGRADED
    assert "quota" in (health.message or "")
    keyed = AppTester(
        AircraftApp(config),
        now=BASE,
        preferences=PREFS,
        data={"adsb-lol": None},
        secrets={"adsb_lol_api_key": "k"},
    )
    await keyed.start()
    assert keyed.app.health().status is HealthState.OK


def test_simulated_flight_phases() -> None:
    def plane(fraction: float) -> Aircraft:
        return SIM.sample(phase_at(fraction)).aircraft[0]

    assert plane(0.02).on_ground
    assert distance_km(plane(0.02).latitude, plane(0.02).longitude, 13.2, 77.7) < 5
    cruise = plane(0.5)
    assert not cruise.on_ground
    assert cruise.altitude_ft == 38000
    assert plane(0.97).on_ground
    assert distance_km(plane(0.97).latitude, plane(0.97).longitude, 51.47, -0.45) < 5


# -- estimates and events -------------------------------------------------------------------------


def test_eta_needs_a_plausible_speed() -> None:
    assert eta_minutes(926.0, 500.0) == pytest.approx(60.0 + APPROACH_MIN)
    assert eta_minutes(926.0, 60.0) is None
    assert eta_minutes(926.0, 900.0) is None
    assert eta_minutes(926.0, None) is None


def test_scheduled_times_pick_the_nearest_day() -> None:
    at = datetime(2026, 11, 29, 23, 30, tzinfo=UTC)  # 23:30 in London
    assert scheduled("00:15", at, PREFS) == datetime(
        2026, 11, 30, 0, 15, tzinfo=zoneinfo.ZoneInfo("Europe/London")
    )
    assert scheduled("22:00", at, PREFS) == datetime(
        2026, 11, 29, 22, 0, tzinfo=zoneinfo.ZoneInfo("Europe/London")
    )
    assert scheduled(None, at, PREFS) is None


def track(fractions: list[float]) -> tuple[Tracker, list[str]]:
    tracker = Tracker()
    events: list[str] = []
    for f in fractions:
        at = phase_at(f)
        events += tracker.observe(SIM.sample(at), at, None)
    return tracker, events


def test_tracker_sees_departure_and_landing_only_when_observed() -> None:
    _, events = track([0.02, 0.1, 0.5, 0.97])
    assert events == ["departed", "landed"]
    tracker, events = track([0.5])  # first seen in the air: no departure time made up
    assert events == []
    assert tracker.departed_at is None


def test_status_is_honest() -> None:
    flight = TrackedFlight(**FLIGHT)
    tracker, _ = track([0.5])
    seen = phase_at(0.5)
    st = status(flight, tracker, seen, PREFS)
    assert st.phase == "airborne"
    assert st.eta is not None
    assert st.flown_km is not None
    assert st.left_km is not None
    total = distance_km(13.2, 77.7, 51.47, -0.45)
    assert st.flown_km + st.left_km == pytest.approx(total, rel=0.01)
    assert st.delay_min is not None
    lost = status(flight, tracker, seen + timedelta(minutes=30), PREFS)
    assert lost.phase == "lost"
    assert lost.eta is None  # no estimate from an old position
    assert lost.near is not None


@dataclasses.dataclass
class EventTester(AppTester):
    events: list[AppEvent] = dataclasses.field(default_factory=list)

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(), _emit_event=self.events.append, app_id="aircraft"
        )


async def test_events_come_from_observations_and_are_raised_once() -> None:
    config = AircraftConfig(tracked=[TrackedFlight(**FLIGHT)], landing_soon_minutes=60)
    first = phase_at(0.02)
    tester = EventTester(AircraftApp(config), now=first, preferences=PREFS, data={"adsb-lol": None})
    await tester.start()
    (track,) = tester.app._tracks.tracks
    for f in (0.02, 0.1, 0.8, 0.85, 0.86, 0.97, 0.98):
        at = phase_at(f)
        track.sub.set(snapshot(SIM.sample(at), at, simulated=True))  # type: ignore[attr-defined]
        tester.now = at
        await tester.app.update(UpdateContext(at, lambda: None, PREFS))
    assert [e.kind for e in tester.events] == [
        "aircraft.tracked_departed",
        "aircraft.tracked_landing_soon",
        "aircraft.tracked_landed",
    ]
    assert tester.events[1].title.startswith("Papa lands in ~")


def test_headline_words() -> None:
    assert duration(173, paper=False) == "2 h 53"
    assert duration(173, paper=True) == "2 h 55"  # paper rounds up, never early
    assert duration(42, paper=True) == "45 min"
    flight = TrackedFlight(**FLIGHT)
    tracker, _ = track([0.5])
    ctx = RenderContext(phase_at(0.5), 10, 10, 100, lambda: None, PREFS)
    text, estimate = headline(status(flight, tracker, phase_at(0.5), PREFS), ctx, paper=False)
    assert text.startswith("Papa lands in ~")
    assert estimate


# -- map maths ---------------------------------------------------------------------------------


def test_great_circle_and_antimeridian() -> None:
    arc = great_circle((51.47, -0.45), (40.64, -73.78), 64)
    assert arc[0] == pytest.approx((51.47, -0.45), abs=1e-6)
    assert arc[-1] == pytest.approx((40.64, -73.78), abs=1e-6)
    assert max(lat for lat, _ in arc) > 51.9  # bows north of both ends
    pacific = great_circle((37.6, -122.4), (35.77, 140.39), 32)
    lons = [lon for _, lon in unwrap(pacific, -150.0)]
    assert all(abs(b - a) < 10 for a, b in itertools.pairwise(lons))
    pieces = split_antimeridian(pacific)
    assert len(pieces) == 2
    assert pieces[0][-1][1] == pytest.approx(-180.0)
    assert pieces[1][0][1] == pytest.approx(180.0)
    assert wrap(190.0) == -170.0
    assert wrap(-190.0) == 170.0


def test_fitting_and_projections() -> None:
    rect = Rect(0, 0, 400, 200)
    arc = great_circle((-33.95, 151.18), (51.47, -0.45), 64)
    view = fit_equirect(arc, rect, pad=10)
    for lat, lon in arc:
        x, y = view.xy(lat, lon)
        assert -0.5 <= x <= 400.5
        assert -0.5 <= y <= 200.5
    lat, lon = view.latlon(*view.xy(10.0, 100.0))
    assert (lat, lon) == pytest.approx((10.0, 100.0))
    az = AzimuthalView(51.47, -0.45, 0.1, 200, 100)
    x, y = az.xy(60.46, -0.45)  # 1000 km due north
    assert (x, y) == pytest.approx((200, 0), abs=0.5)
    fitted = fit_azimuthal(arc, rect, pad=10)
    xs = [fitted.xy(*p)[0] for p in arc]
    assert min(xs) >= 9.5
    assert max(xs) <= 390.5


def test_polygon_clipping() -> None:
    square = [(-10.0, -10.0), (10.0, -10.0), (10.0, 10.0), (-10.0, 10.0)]
    clipped = clip_polygon(square, (0, 0, 5, 5))
    assert sorted(set(clipped)) == [(0, 0), (0, 5), (5, 0), (5, 5)]
    assert clip_polygon(square, (20, 20, 30, 30)) == []
    inside = [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0)]
    assert clip_polygon(inside, (0, 0, 5, 5)) == inside


# -- basemap -----------------------------------------------------------------------------------


def test_bundled_basemaps() -> None:
    small, detailed = basemap("110m"), basemap("50m")
    assert len(small.land) > 100
    assert len(detailed.land) > len(small.land)
    assert small.coast
    assert small.borders
    london = next(p for p in small.places if p.name == "London")
    assert (london.latitude, london.longitude) == pytest.approx((51.5, -0.12), abs=0.1)
    for ring in small.land[:20]:
        assert all(-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0 for lon, lat in ring)
    sizes = [
        (Path(__file__).resolve().parent.parent / f"src/pixelhub/sdk/data/basemap_{s}.bin")
        .stat()
        .st_size
        for s in ("110m", "50m")
    ]
    assert sizes[0] < 300 * 1024
    assert sizes[1] < 300 * 1024


def test_builder_on_synthetic_natural_earth_files(tmp_path: Path) -> None:
    sys.path.insert(0, str(SCRIPTS))
    import build_basemap  # noqa: PLC0415

    square = [[0, 0], [10, 0], [10, 0.001], [10, 10], [0, 10], [0, 0]]
    countries = {
        "features": [{"geometry": {"type": "Polygon", "coordinates": [square]}, "properties": {}}]
    }
    line = {
        "features": [
            {
                "geometry": {"type": "LineString", "coordinates": [[0, 0], [5, 0.0001], [10, 0]]},
                "properties": {},
            }
        ]
    }
    places = {
        "features": [
            {
                "geometry": {"type": "Point", "coordinates": [5, 5]},
                "properties": {"name": "Middle", "scalerank": 1, "pop_max": 9},
            }
        ]
    }
    for stem, data in (
        ("admin_0_countries", countries),
        ("coastline", line),
        ("admin_0_boundary_lines_land", line),
        ("populated_places_simple", places),
    ):
        (tmp_path / f"ne_110m_{stem}.geojson").write_text(json.dumps(data), encoding="utf-8")
    found = decode(build_basemap.build("110m", tmp_path))
    (ring,) = found.land
    assert len(ring) == 4  # the near-collinear point and the closing duplicate are gone
    assert (10.0, 10.0) in ring
    assert found.coast == (((0.0, 0.0), (10.0, 0.0)),)  # simplified to its ends
    assert found.places[0].name == "Middle"
    assert (found.places[0].latitude, found.places[0].longitude) == (5.0, 5.0)


# -- the page ----------------------------------------------------------------------------------

STATES = {"air": 0.5, "climb": 0.07, "ground": 0.02, "landed": 0.97}


async def page(state: str, name: str, *, flights: Mapping[str, object] = FLIGHT) -> Any:
    width, height, profile = REFERENCE[name]
    at = phase_at(STATES.get(state, 0.5))
    data: dict[str, object] = {"adsb-lol": snapshot(SIM.sample(at), at, simulated=True)}
    now = at + timedelta(minutes=1)
    if state == "lost":
        now = at + timedelta(minutes=40)
    elif state == "waiting":
        data = {"adsb-lol": None}
    config = AircraftConfig(view="track", tracked=[TrackedFlight(**flights)])  # type: ignore[arg-type]
    tester = AppTester(AircraftApp(config), now=at, preferences=PREFS, data=data)
    await tester.start()
    image = tester.render(width, height, now, profile=profile).image
    if profile is RenderProfile.EINK:
        assert_paper(image)
    return image


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_track_page(tmp_path: Path, name: str) -> None:
    assert_golden(await page("air", name), f"track_air_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
@pytest.mark.parametrize("state", ["climb", "ground", "landed", "lost", "waiting"])
async def test_track_states(tmp_path: Path, state: str, name: str) -> None:
    assert_golden(await page(state, name), f"track_{state}_{name}", tmp_path)


@pytest.mark.parametrize("size", [(128, 64), (64, 32)])
async def test_track_matrix(tmp_path: Path, size: tuple[int, int]) -> None:
    at = phase_at(0.5)
    config = AircraftConfig(view="track", tracked=[TrackedFlight(**FLIGHT)])
    tester = AppTester(
        AircraftApp(config),
        now=at,
        preferences=PREFS,
        data={"adsb-lol": snapshot(SIM.sample(at), at, simulated=True)},
    )
    await tester.start()
    assert_golden(tester.render(*size).image, f"track_matrix_{size[0]}x{size[1]}", tmp_path)


async def test_track_paper_changes_every_five_minutes_at_most() -> None:
    at = phase_at(0.5).replace(second=0, microsecond=0)
    at -= timedelta(minutes=at.minute % 5)
    config = AircraftConfig(view="track", tracked=[TrackedFlight(**FLIGHT)])
    tester = AppTester(
        AircraftApp(config),
        now=at,
        preferences=PREFS,
        data={"adsb-lol": snapshot(SIM.sample(at), at, simulated=True)},
    )
    await tester.start()
    frames = {
        tester.render(
            792, 272, at + timedelta(seconds=s), profile=RenderProfile.EINK
        ).image.tobytes()
        for s in (1, 70, 180, 299)
    }
    assert len(frames) == 1
    wake = tester.app.next_change(
        tester.render_context(792, 272, at + timedelta(seconds=70), profile=RenderProfile.EINK)
    )
    assert wake == at + timedelta(minutes=5)


async def test_tracked_flights_as_the_idle_page() -> None:
    at = phase_at(0.5)
    config = AircraftConfig(idle="tracked", tracked=[TrackedFlight(**FLIGHT)])
    empty = Traffic(aircraft=(), observed_at=at)
    tester = AppTester(
        AircraftApp(config), now=at, preferences=PREFS, data={"adsb-lol": snapshot(empty, at)}
    )
    await tester.start()
    tracked = tester.render(800, 480, profile=RenderProfile.COLOUR).image
    plain = AppTester(
        AircraftApp(AircraftConfig()),
        now=at,
        preferences=PREFS,
        data={"adsb-lol": snapshot(empty, at)},
    )
    await plain.start()
    assert tracked.tobytes() != plain.render(800, 480, profile=RenderProfile.COLOUR).image.tobytes()
