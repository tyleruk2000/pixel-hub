"""Satellite passes: CelesTrak parsing and requests, the astronomy against published
references, pass prediction against Skyfield, every screen, state and events.

``celestrak_gp_25544.json`` is a real CelesTrak answer (ISS, epoch 2026-11-28
17:59 UTC). Reference passes were computed with Skyfield 1.55 (dev-only cross-check,
not a dependency) from the same elements for central London.
"""

from __future__ import annotations

import dataclasses
import json
import math
import zoneinfo
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from pixelhub.apps.orbit import (
    Observer,
    ecef_to_geodetic,
    geodetic_to_ecef,
    gmst,
    is_sunlit,
    julian_date,
    look_angles,
    subsolar_point,
    sun_eci,
    sun_elevation,
)
from pixelhub.apps.passes import Orbit, find_passes, ground_track, position_at
from pixelhub.apps.satellite_catalog import CATALOG
from pixelhub.apps.satellite_screens import clock, countdown, tle_age
from pixelhub.apps.satellites import SatelliteConfig, SatellitesApp
from pixelhub.apps.world_map import world_map
from pixelhub.providers import ProviderManager
from pixelhub.providers.celestrak import (
    CelestrakElements,
    ElementSet,
    SimulatedElements,
    parse_gp_json,
)
from pixelhub.sdk import AppEvent, DataState, Location, Preferences, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.providers.fakes import FakeClock, settle

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LONDON = Preferences(
    timezone=zoneinfo.ZoneInfo("Europe/London"), location=Location("London", 51.5074, -0.1278)
)
OBSERVER = Observer(51.5074, -0.1278)
NOW = datetime(2026, 11, 29, 15, 50, tzinfo=UTC)
SIZES = ((128, 64), (64, 32))


def iss_set() -> ElementSet:
    return ElementSet(elements=parse_gp_json((FIXTURES / "celestrak_gp_25544.json").read_text()))


def live_and_sim(at: datetime) -> ElementSet:
    """The recorded ISS plus SO-50 from the bundled snapshot."""
    so50 = SimulatedElements([27607]).sample(at).elements
    return ElementSet(elements=(*iss_set().elements, *so50))


# -- CelesTrak -----------------------------------------------------------------------------


def test_gp_json_parses() -> None:
    [iss] = parse_gp_json((FIXTURES / "celestrak_gp_25544.json").read_text())
    assert iss.norad_id == 25544
    assert iss.name == "ISS (ZARYA)"
    assert iss.epoch == datetime(2026, 11, 28, 17, 59, 33, 313632, tzinfo=UTC)
    assert iss.period.total_seconds() / 60 == pytest.approx(92.9, abs=0.1)


async def test_one_request_per_satellite_and_missing_ids() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.params["CATNR"] == "25544":
            return httpx.Response(200, text=(FIXTURES / "celestrak_gp_25544.json").read_text())
        return httpx.Response(404, text="No GP data found")

    provider = CelestrakElements([25544, 99999, 25544])
    assert provider.params == (25544, 99999)
    async with ProviderManager(clock=FakeClock(), transport=httpx.MockTransport(handler)) as pm:
        sub = pm.subscribe(provider)
        await settle()
        assert sub.snapshot is not None
        value = sub.snapshot.value
    assert [e.norad_id for e in value.elements] == [25544]
    assert value.missing == (99999,)
    assert [r.url.params["FORMAT"] for r in seen] == ["json", "json"]
    assert seen[0].url.path == "/NORAD/elements/gp.php"
    assert provider.refresh_interval >= timedelta(hours=2)  # CelesTrak updates every 2 h


def test_simulated_elements_are_the_bundled_snapshot() -> None:
    sim = SimulatedElements([25544, 12345]).sample(NOW)
    assert [e.norad_id for e in sim.elements] == [25544]
    assert sim.missing == (12345,)
    every = SimulatedElements([s.norad_id for s in CATALOG.values()]).sample(NOW)
    assert every.missing == ()  # the snapshot covers the whole curated list


# -- astronomy -----------------------------------------------------------------------------


def test_sidereal_time_at_j2000() -> None:
    # GMST at 2000-01-01 12:00 UT1 is 280.46061837 degrees (Astronomical Almanac).
    jd = julian_date(datetime(2000, 1, 1, 12, tzinfo=UTC))
    assert jd == 2451545.0
    assert math.degrees(gmst(jd)) == pytest.approx(280.46061837, abs=1e-6)


def test_geodetic_round_trip_and_look_angles() -> None:
    r = geodetic_to_ecef(51.5, -0.13, 0.4)
    lat, lon, h = ecef_to_geodetic(r)
    assert (lat, lon, h) == pytest.approx((51.5, -0.13, 0.4), abs=1e-7)
    # WGS-84 equatorial radius on the equator at the prime meridian.
    assert geodetic_to_ecef(0, 0) == pytest.approx((6378.137, 0, 0))
    overhead = look_angles(OBSERVER, geodetic_to_ecef(51.5074, -0.1278, 400.0))
    assert overhead.elevation == pytest.approx(90.0, abs=1e-6)
    assert overhead.range_km == pytest.approx(400.0, abs=1e-6)
    east = look_angles(Observer(0, 0), geodetic_to_ecef(0, 1, 0))
    assert east.azimuth == pytest.approx(90.0, abs=1e-6)


def test_sun_position() -> None:
    # June solstice 2026 (21 June 08:24 UTC): declination +23.44 degrees.
    x, y, z = sun_eci(julian_date(datetime(2026, 6, 21, 8, 24, tzinfo=UTC)))
    assert math.degrees(math.atan2(z, math.hypot(x, y))) == pytest.approx(23.44, abs=0.02)
    # About 12:00 UTC on the 2026 March equinox the Sun is overhead near (0, 0).
    lat, lon = subsolar_point(julian_date(datetime(2026, 3, 20, 12, 7, tzinfo=UTC)))
    assert abs(lat) < 0.3
    assert abs(lon) < 2.5
    # London, 29 November 2026 11:52 UTC: Skyfield/DE421 gives 16.965 degrees.
    noon = julian_date(datetime(2026, 11, 29, 11, 52, tzinfo=UTC))
    assert sun_elevation(OBSERVER, noon) == pytest.approx(16.965, abs=0.1)
    assert sun_elevation(OBSERVER, julian_date(datetime(2026, 11, 29, 0, tzinfo=UTC))) < -50


def test_earth_shadow() -> None:
    jd = julian_date(NOW)
    sx, sy, sz = sun_eci(jd)
    norm = math.sqrt(sx * sx + sy * sy + sz * sz)
    toward = (7000 * sx / norm, 7000 * sy / norm, 7000 * sz / norm)
    assert is_sunlit(toward, jd)
    assert not is_sunlit((-toward[0], -toward[1], -toward[2]), jd)


# Skyfield 1.55 (find_events, horizon 0) for the fixture elements, central London:
# (rise, max elevation, set, rise azimuth).
REFERENCE = [
    ("2026-11-29T11:11:49", 11.33, "2026-11-29T11:20:38", 192.4),
    ("2026-11-29T12:47:01", 43.64, "2026-11-29T12:57:40", 234.8),
    ("2026-11-29T14:23:34", 87.84, "2026-11-29T14:34:26", 264.5),
    ("2026-11-29T16:00:21", 71.09, "2026-11-29T16:11:11", 280.9),
    ("2026-11-29T17:37:09", 22.64, "2026-11-29T17:47:13", 282.7),
    ("2026-11-29T19:15:09", 3.10, "2026-11-29T19:20:44", 263.0),
]


def test_iss_passes_match_skyfield() -> None:
    orbit = Orbit(iss_set().elements[0])
    start = datetime(2026, 11, 29, tzinfo=UTC)
    passes = find_passes(orbit, OBSERVER, start, start + timedelta(days=1), limit=20)
    assert len(passes) == len(REFERENCE)
    for p, (rise, top, set_, azimuth) in zip(passes, REFERENCE, strict=True):
        assert abs((p.rise - datetime.fromisoformat(rise + "+00:00")).total_seconds()) <= 2
        assert abs((p.set - datetime.fromisoformat(set_ + "+00:00")).total_seconds()) <= 2
        assert p.max_elevation == pytest.approx(top, abs=0.05)
        assert p.rise_azimuth == pytest.approx(azimuth, abs=0.5)
    # Visible to the eye: only the 17:37 pass (sunlit ISS, sky dark; 16:00 is at dusk).
    assert [p.visible for p in passes] == [False, False, False, False, True, False]
    # Skyfield: 12:00 UTC sub-satellite point -36.330, 168.973, 433.6 km.
    lat, lon, alt = orbit.subpoint(datetime(2026, 11, 29, 12, tzinfo=UTC))
    assert (lat, lon) == pytest.approx((-36.330, 168.973), abs=0.002)
    assert alt == pytest.approx(433.6, abs=0.5)


def test_pass_in_progress_starts_at_its_rise_and_min_elevation_filters() -> None:
    orbit = Orbit(iss_set().elements[0])
    during = datetime(2026, 11, 29, 16, 5, tzinfo=UTC)
    [first, *_] = find_passes(orbit, OBSERVER, during, during + timedelta(hours=6))
    assert first.rise < during < first.set
    where = first.where(during)
    assert where is not None
    assert where.elevation == pytest.approx(47.7, abs=1.0)  # exact SGP4: 47.74
    high = find_passes(orbit, OBSERVER, NOW, NOW + timedelta(hours=6), min_elevation=30)
    assert all(p.max_elevation >= 30 for p in high)


def test_ground_track_interpolates_across_the_date_line() -> None:
    orbit = Orbit(iss_set().elements[0])
    track = tuple(ground_track(orbit, NOW, NOW + timedelta(minutes=95), timedelta(seconds=30)))
    assert len(track) == 191
    mid = position_at(track, NOW + timedelta(seconds=15))
    exact = orbit.subpoint(NOW + timedelta(seconds=15))
    assert mid is not None
    assert (mid.latitude, mid.longitude) == pytest.approx(exact[:2], abs=0.05)
    assert position_at(track, NOW - timedelta(seconds=1)) is None


def test_world_maps() -> None:
    big, small = world_map(124, 46), world_map(64, 32)
    assert (big.width, big.height, small.width, small.height) == (124, 46, 62, 24)
    london = big.xy(51.5, -0.13)
    assert london is not None
    assert big.rows[london[1]][london[0]] == "#"  # land
    assert big.rows[23][10] == "."  # the Pacific
    assert big.xy(85.0, 0.0) is None


def test_formats() -> None:
    assert countdown(247) == "4:07"
    assert countdown(5025) == "1:23:45"
    assert countdown(93600) == "1D 02H"
    assert clock(datetime(2026, 1, 1, 21, 4, tzinfo=UTC), 12) == "9:04P"
    assert clock(datetime(2026, 1, 1, 0, 4, tzinfo=UTC), 24) == "00:04"
    assert tle_age(30) == "30H"
    assert tle_age(80) == "3D"
    assert CATALOG["iss"].radio == "DN 437.800 UP 145.990 FM"


# -- the app -------------------------------------------------------------------------------


@dataclass
class EventTester(AppTester):
    events: list[AppEvent] = field(default_factory=list)

    def context(self) -> Any:
        return dataclasses.replace(
            super().context(), _emit_event=self.events.append, app_id=self.app.manifest.id
        )


CONFIG = SatelliteConfig(satellites=["iss", "so-50"])


def fresh(value: ElementSet, fetched_at: datetime) -> Any:
    """A live snapshot with the provider's own staleness (two days)."""
    return snapshot(value, fetched_at, stale_after=CelestrakElements.stale_after)


async def started(
    config: SatelliteConfig = CONFIG,
    data: object = None,
    *,
    at: datetime = NOW,
    prefs: Preferences = LONDON,
) -> EventTester:
    value = data if data is not None else fresh(live_and_sim(at), at - timedelta(hours=2))
    tester = EventTester(
        SatellitesApp(config), now=at, preferences=prefs, data={"celestrak": value}
    )
    await tester.start()
    return tester


def at_page(
    tester: AppTester, kind: str, start: datetime, satellite: str | None = None
) -> datetime:
    app = tester.app
    assert isinstance(app, SatellitesApp)
    forecast = app._forecast
    assert forecast is not None
    pages = app._pages(forecast, start)
    seconds = app.config.page_seconds
    base = start - timedelta(seconds=start.timestamp() % (seconds * len(pages)))
    for i, page in enumerate(pages):
        if page.kind == kind and (
            satellite is None or (page.satellite and page.satellite.short == satellite)
        ):
            return base + timedelta(seconds=seconds * i)
    raise AssertionError(f"no {kind} page")


PAGES = (("map", None), ("next", "ISS"), ("next", "SO-50"), ("table", None))


@pytest.mark.parametrize(("kind", "satellite"), PAGES)
@pytest.mark.parametrize("size", SIZES)
async def test_pages(
    tmp_path: Path, kind: str, satellite: str | None, size: tuple[int, int]
) -> None:
    tester = await started()
    at = at_page(tester, kind, NOW, satellite)
    name = f"{kind}{'_' + satellite.lower().replace('-', '') if satellite else ''}"
    assert_golden(
        tester.render(*size, now=at).image, f"satellites_{name}_{size[0]}x{size[1]}", tmp_path
    )


@pytest.mark.parametrize("size", SIZES)
async def test_in_pass(tmp_path: Path, size: tuple[int, int]) -> None:
    during = datetime(2026, 11, 29, 16, 4, tzinfo=UTC)
    tester = await started(at=during)
    at = at_page(tester, "next", during, "ISS")
    assert_golden(
        tester.render(*size, now=at).image, f"satellites_inpass_{size[0]}x{size[1]}", tmp_path
    )


@pytest.mark.parametrize("size", SIZES)
async def test_weather_satellite_shows_its_downlink(tmp_path: Path, size: tuple[int, int]) -> None:
    sim = snapshot(SimulatedElements([59051]).sample(NOW), NOW, simulated=True)
    tester = await started(SatelliteConfig(satellites=["meteor-m2-4"], show_map=False), sim)
    at = at_page(tester, "next", NOW, "MTR M2-4")
    image = tester.render(*size, now=at).image
    assert_golden(image, f"satellites_meteor_{size[0]}x{size[1]}", tmp_path)
    assert tester.app.state()["satellites"][0]["group"] == "weather"


def test_catalogue_is_grouped_and_unique() -> None:
    order = ["stations", "weather", "amateur", "science"]
    ranks = [order.index(s.group or "") for s in CATALOG.values()]
    assert ranks == sorted(ranks)
    assert set(ranks) == {0, 1, 2, 3}
    ids = [s.norad_id for s in CATALOG.values()]
    assert len(ids) == len(set(ids))
    assert all(len(s.short) <= 8 for s in CATALOG.values())
    assert CATALOG["meteor-m2-4"].radio == "DN 137.900 LRPT"
    assert SatelliteConfig().satellites == ["iss"]  # one CelesTrak request by default


@pytest.mark.parametrize("size", SIZES)
async def test_simulated(tmp_path: Path, size: tuple[int, int]) -> None:
    sim = snapshot(SimulatedElements([25544]).sample(NOW), NOW, simulated=True)
    tester = await started(SatelliteConfig(), sim)
    at = at_page(tester, "next", NOW, "ISS")
    assert_golden(
        tester.render(*size, now=at).image, f"satellites_sim_{size[0]}x{size[1]}", tmp_path
    )


async def test_old_elements_are_flagged(tmp_path: Path) -> None:
    later = NOW + timedelta(days=5)
    tester = await started(
        SatelliteConfig(), fresh(iss_set(), later - timedelta(hours=3)), at=later
    )
    at = at_page(tester, "next", later, "ISS")
    assert_golden(tester.render(128, 64, now=at).image, "satellites_oldtle_128x64", tmp_path)


@pytest.mark.parametrize(
    ("name", "value"),
    [("waiting", None), ("error", httpx.ConnectError("connection reset"))],
)
async def test_without_data(tmp_path: Path, name: str, value: object) -> None:
    tester = EventTester(
        SatellitesApp(CONFIG), now=NOW, preferences=LONDON, data={"celestrak": value}
    )
    await tester.start()
    assert_golden(tester.render(128, 64).image, f"satellites_{name}_128x64", tmp_path)


async def test_stale(tmp_path: Path) -> None:
    old = snapshot(live_and_sim(NOW), NOW - timedelta(days=3), stale_after=timedelta(days=2))
    tester = await started(data=old)
    at = at_page(tester, "next", NOW, "ISS")
    assert_golden(tester.render(128, 64, now=at).image, "satellites_stale_128x64", tmp_path)


@pytest.mark.parametrize("size", SIZES)
async def test_without_location_the_map_still_works(tmp_path: Path, size: tuple[int, int]) -> None:
    tester = await started(prefs=Preferences())
    assert_golden(
        tester.render(*size, now=at_page(tester, "noloc", NOW)).image,
        f"satellites_noloc_{size[0]}x{size[1]}",
        tmp_path,
    )
    assert at_page(tester, "map", NOW)
    assert tester.app.state()["passes"] == []


async def test_nothing_tracked(tmp_path: Path) -> None:
    tester = await started(SatelliteConfig(satellites=[]))
    assert tester.subscriptions == {}
    assert_golden(tester.render(128, 64).image, "satellites_empty_128x64", tmp_path)


async def test_state_and_pass_events() -> None:
    before = datetime(2026, 11, 29, 15, 57, tzinfo=UTC)
    config = SatelliteConfig(satellites=["iss"], notify=True, notify_minutes=5)
    sample = await started(
        config, snapshot(live_and_sim(before), before, simulated=True), at=before
    )
    assert not sample.events
    tester = await started(config, at=before)
    [event] = tester.events
    assert event.kind == "satellite.pass"
    assert event.title == "ISS PASS IN 3 MIN"
    assert event.detail is not None
    assert event.detail.startswith("MAX 71° W TO E")
    assert event.dedupe_key == "satellite:25544:20261129T1600"
    await tester.app.update(UpdateContext(before + timedelta(seconds=30), lambda: None, LONDON))
    assert len(tester.events) == 1
    state = tester.app.state()
    json.dumps(state)
    assert state["satellites"][0]["downlink_mhz"] == 437.8
    assert state["satellites"][0]["elements_epoch"].startswith("2026-11-28T17:59")
    assert state["passes"][0]["max_elevation"] == pytest.approx(71.1, abs=0.1)
    assert len(state["passes"][0]["track"]) == 25
    assert state["ground_track"]
    assert state["simulated"] is False


async def test_visible_only_and_custom_ids() -> None:
    config = SatelliteConfig(satellites=["iss"], visible_only=True)
    tester = await started(config)
    passes = tester.app.state()["passes"]
    assert passes
    assert all(p["visible"] for p in passes)
    custom = SatelliteConfig.model_validate(
        {"satellites": ["iss"], "custom_norad_ids": "25338, 25544 7"}
    )
    assert custom.custom_norad_ids == ["25338", "25544", "7"]
    assert [s.norad_id for s in custom.tracked()] == [25544, 25338, 7]
    with pytest.raises(ValueError, match="catalogue"):
        SatelliteConfig(custom_norad_ids=["ISS"])


async def test_saved_elements_keep_passes_working_offline_after_a_restart() -> None:
    first = await started()
    first_app = first.app
    assert isinstance(first_app, SatellitesApp)
    saved = first.storage.get("elements")
    assert isinstance(saved, dict)
    assert saved["fetched_at"] == (NOW - timedelta(hours=2)).isoformat()
    await first.stop()

    later = NOW + timedelta(hours=30)
    offline = EventTester(
        SatellitesApp(CONFIG),
        now=later,
        preferences=LONDON,
        data={"celestrak": OSError("no route to host")},
        storage=first.storage,  # what PixelHub kept across the restart
    )
    await offline.start()
    app = offline.app
    assert isinstance(app, SatellitesApp)
    state = app.state()
    assert state["saved_elements"] is True
    assert state["passes"], "passes are computed from the saved elements"
    data = app._freshness(later)
    assert data.state is DataState.STALE  # labelled with its real age, never as fresh
    assert data.age == timedelta(hours=32)
    assert data.error is not None


async def test_simulated_elements_are_not_saved() -> None:
    sim = snapshot(live_and_sim(NOW), NOW, simulated=True, stale_after=timedelta(days=2))
    tester = await started(data=sim)
    assert tester.storage.get("elements") is None


async def test_first_display_slot_uses_new_elements_and_updates_location() -> None:
    """A new stream starts before its provider has data. Do not lose the first slot."""
    tester = EventTester(SatellitesApp(CONFIG), now=NOW, preferences=LONDON)
    await tester.start()
    assert not tester.app.state()["passes"]
    tester.subscriptions["celestrak"].set(fresh(live_and_sim(NOW), NOW))
    interval = tester.app.manifest.refresh_interval
    assert interval is not None
    assert 0 < interval <= 2
    await tester.app.update(UpdateContext(NOW + timedelta(seconds=interval), lambda: None, LONDON))
    assert tester.app.state()["passes"]
    await tester.stop()
    tester.preferences = Preferences()
    await tester.start()
    assert tester.app.state()["location_set"] is False
    assert not tester.app.state()["passes"]
    assert tester.app.state()["ground_track"]
    await tester.stop()


async def test_simulation_restart_does_not_reuse_stored_real_elements() -> None:
    tester = await started()
    assert tester.app.state()["passes"]
    await tester.stop()
    tester.data = {}  # No simulated snapshot has arrived yet.
    context = dataclasses.replace(tester.context(), is_simulated=lambda _: True)
    await tester.app.start(context)
    await tester.app.update(UpdateContext(NOW, lambda: None, LONDON))
    assert not tester.app.state()["passes"]
    assert not tester.app.state()["saved_elements"]
    await tester.stop()
