"""Native e-paper and colour layouts of the apps: goldens at the reference sizes for
every page and data state, 1-bit paper output, and paper pages that do not churn."""

from __future__ import annotations

import dataclasses
import math
import zoneinfo
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.apps.aircraft import AircraftApp, AircraftConfig
from pixelhub.apps.aircraft_flap import Field, pack
from pixelhub.apps.aircraft_hires import sentence
from pixelhub.apps.aircraft_profiles import (
    BASE,
    Family,
    extent,
    family_for,
    fit_length,
    profile_for,
    render,
)
from pixelhub.apps.aircraft_profiles import geometry as profile_geometry
from pixelhub.apps.aircraft_radar import ring_steps
from pixelhub.apps.weather import WeatherApp, WeatherConfig
from pixelhub.apps.weather_hires import label_step, paper_next_change
from pixelhub.devices.encode import decode_pixels, encode_pixels
from pixelhub.providers.adsb import Aircraft, SimulatedTraffic
from pixelhub.providers.geo import distance_km
from pixelhub.providers.openmeteo import SimulatedForecast
from pixelhub.sdk import InputEvent, Preferences, RenderProfile
from pixelhub.sdk.mapping import fit_equirect, great_circle
from pixelhub.sdk.screen import Rect
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.test_aircraft import JFK, LHR, clear_sky, jfk, old_snapshot
from tests.test_data_apps import LONDON, NOW, forecast

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from PIL import Image

    from pixelhub.sdk import AppPlugin

REFERENCE = {
    "eink_792x272": (792, 272, RenderProfile.EINK),
    "eink_272x792": (272, 792, RenderProfile.EINK),
    "colour_800x480": (800, 480, RenderProfile.COLOUR),
    "colour_480x800": (480, 800, RenderProfile.COLOUR),
    "colour_240x536": (240, 536, RenderProfile.COLOUR),
}
TWO = ("eink_792x272", "colour_800x480")
SIM_AT = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
LONDON_LHR = dataclasses.replace(LHR, timezone=zoneinfo.ZoneInfo("Europe/London"))


async def hires(
    app: AppPlugin[Any],
    data: Mapping[str, object],
    prefs: Preferences,
    at: datetime,
    name: str,
) -> Image.Image:
    width, height, profile = REFERENCE[name]
    tester = AppTester(app, now=at, preferences=prefs, data=data)
    await tester.start()
    image = tester.render(width, height, profile=profile).image
    if profile is RenderProfile.EINK:
        assert_paper(image)
    return image


def assert_paper(image: Image.Image) -> None:
    """Black ink on white only: the MONO1 encoder has nothing to threshold away."""
    mono = decode_pixels(encode_pixels(image, "MONO1"), "MONO1", image.width, image.height)
    assert mono.convert("RGB").tobytes() == image.convert("RGB").tobytes()


# -- weather -----------------------------------------------------------------------------------


def weather_data(at: datetime = NOW) -> dict[str, object]:
    return {"open-meteo": snapshot(forecast(), at - timedelta(minutes=5))}


@pytest.mark.parametrize("name", sorted(REFERENCE))
async def test_weather_pages(tmp_path: Path, name: str) -> None:
    image = await hires(WeatherApp(WeatherConfig()), weather_data(), LONDON, NOW, name)
    assert_golden(image, f"hires_weather_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
@pytest.mark.parametrize(
    "state",
    ["stale", "waiting", "sim", "imperial", "noloc"],
)
async def test_weather_states(tmp_path: Path, name: str, state: str) -> None:
    prefs, at = LONDON, NOW
    data: dict[str, object] = weather_data()
    if state == "stale":
        data = {
            "open-meteo": snapshot(
                forecast(), NOW - timedelta(hours=3), stale_after=timedelta(hours=1)
            )
        }
    elif state == "waiting":
        data = {"open-meteo": None}
    elif state == "sim":
        at = datetime(2026, 7, 14, 11, 40, tzinfo=UTC)
        sample = SimulatedForecast(51.51, -0.13).sample(at)
        data = {"open-meteo": snapshot(sample, at, simulated=True)}
    elif state == "imperial":
        prefs = dataclasses.replace(LONDON, units="imperial", hour_format=12)
    elif state == "noloc":
        prefs = Preferences()
    image = await hires(WeatherApp(WeatherConfig()), data, prefs, at, name)
    assert_golden(image, f"hires_weather_{state}_{name}", tmp_path)


async def test_weather_paper_does_not_churn() -> None:
    """Between data updates and within the hour, every paper frame is identical."""
    tester = AppTester(
        WeatherApp(WeatherConfig()), now=NOW, preferences=LONDON, data=weather_data()
    )
    await tester.start()
    frames = {
        tester.render(
            792, 272, NOW + timedelta(minutes=m, seconds=s), profile=RenderProfile.EINK
        ).image.tobytes()
        for m, s in ((0, 0), (3, 17), (11, 42), (20, 5))
    }
    assert len(frames) == 1
    ctx = tester.render_context(792, 272, NOW, profile=RenderProfile.EINK)
    wake = tester.app.next_change(ctx)
    assert wake is not None
    assert NOW < wake <= NOW.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    colour = tester.render_context(800, 480, NOW, profile=RenderProfile.COLOUR)
    assert tester.app.next_change(colour) is None


def test_weather_refresh_and_label_maths() -> None:
    at = datetime(2026, 11, 29, 10, 20, 30, tzinfo=UTC)
    refresh = timedelta(minutes=15)
    assert paper_next_change(at - timedelta(minutes=5), at, refresh) == at + timedelta(minutes=10)
    assert paper_next_change(at - timedelta(hours=2), at, refresh) == datetime(
        2026, 11, 29, 10, 21, tzinfo=UTC
    )
    assert paper_next_change(None, at, refresh) == datetime(2026, 11, 29, 10, 21, tzinfo=UTC)
    late = datetime(2026, 11, 29, 10, 55, tzinfo=UTC)
    assert paper_next_change(late, late, refresh) == datetime(2026, 11, 29, 11, 0, tzinfo=UTC)
    assert label_step(30.0, 25.0) == 1
    assert label_step(9.6, 40.0) == 6
    assert label_step(1.0, 1000.0) == 24


# -- aircraft ------------------------------------------------------------------------------------

VIEWS = ("card", "radar", "route", "split_flap", "sky")


def sim_data() -> dict[str, object]:
    return {
        "adsb-lol": snapshot(SimulatedTraffic(51.47, -0.45).sample(SIM_AT), SIM_AT, simulated=True)
    }


def aircraft(view: str, **config: Any) -> AircraftApp:
    return AircraftApp(AircraftConfig(view=view, show_routes=True, **config))


@pytest.mark.parametrize("name", sorted(REFERENCE))
@pytest.mark.parametrize("view", VIEWS)
async def test_aircraft_views(tmp_path: Path, view: str, name: str) -> None:
    image = await hires(aircraft(view), sim_data(), LONDON_LHR, SIM_AT, name)
    assert_golden(image, f"hires_aircraft_{view}_{name}", tmp_path)


@pytest.mark.parametrize("name", TWO)
@pytest.mark.parametrize("view", ["card", "radar", "sky"])
async def test_aircraft_live_fixture(tmp_path: Path, view: str, name: str) -> None:
    """The recorded JFK traffic: busy sky, no routes, imperial units, night."""
    at = jfk().observed_at or SIM_AT
    data = {"adsb-lol": snapshot(jfk(), at)}
    image = await hires(aircraft(view, radius=15), data, JFK, at, name)
    assert_golden(image, f"hires_aircraft_{view}_jfk_{name}", tmp_path)


def test_t_tail_render_is_independent_of_libm_roundoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """A one-ulp difference in tan(30°) must not move the CRJ's tail-tip pixels."""
    p = profile_for(Aircraft(hex="abc123", latitude=0, longitude=0, type_code="CRJ9"))
    original_tan = math.tan
    frames = []
    try:
        for tan30 in (0.5773502691896256, 0.5773502691896257):

            def platform_tan(angle: float, value: float = tan30) -> float:
                return value if angle == math.radians(30.0) else original_tan(angle)

            monkeypatch.setattr(math, "tan", platform_tan)
            profile_geometry.tailplane.cache_clear()
            extent.cache_clear()
            render.cache_clear()
            frames.append(render(p, 135, None, paper=False).tobytes())
        assert frames[0] == frames[1]
    finally:
        profile_geometry.tailplane.cache_clear()
        extent.cache_clear()
        render.cache_clear()


@pytest.mark.parametrize("name", TWO)
@pytest.mark.parametrize("state", ["idle", "stale", "waiting", "noloc"])
async def test_aircraft_states(tmp_path: Path, state: str, name: str) -> None:
    at = jfk().observed_at or SIM_AT
    prefs: Preferences = JFK
    data: dict[str, object] = {"adsb-lol": None}
    if state == "idle":
        data, prefs, at = {"adsb-lol": snapshot(clear_sky(), SIM_AT)}, LONDON_LHR, SIM_AT
    elif state == "stale":
        data = {"adsb-lol": old_snapshot()}
    elif state == "noloc":
        prefs = Preferences()
    image = await hires(aircraft("card", radius=15), data, prefs, at, name)
    assert_golden(image, f"hires_aircraft_{state}_{name}", tmp_path)


@pytest.mark.parametrize("view", VIEWS)
async def test_aircraft_paper_does_not_churn(view: str) -> None:
    """Within a minute paper frames are identical (positions are taken per minute)."""
    tester = AppTester(aircraft(view), now=SIM_AT, preferences=LONDON_LHR, data=sim_data())
    await tester.start()
    frames = {
        tester.render(
            792, 272, SIM_AT + timedelta(seconds=s), profile=RenderProfile.EINK
        ).image.tobytes()
        for s in (0, 14, 37, 59)
    }
    assert len(frames) == 1
    wake = tester.app.next_change(
        tester.render_context(792, 272, SIM_AT + timedelta(seconds=14), profile=RenderProfile.EINK)
    )
    assert wake == SIM_AT + timedelta(minutes=1)


@pytest.mark.parametrize(
    ("view", "size"), [(v, s) for v in ("radar", "route") for s in ((128, 64), (64, 32))]
)
async def test_aircraft_matrix_variants(tmp_path: Path, view: str, size: tuple[int, int]) -> None:
    tester = AppTester(
        aircraft(view, show_table=False), now=SIM_AT, preferences=LHR, data=sim_data()
    )
    await tester.start()
    image = tester.render(*size).image
    assert_golden(image, f"aircraft_{view}_view_{size[0]}x{size[1]}", tmp_path)


async def test_aircraft_split_flap_flips_then_settles() -> None:
    tester = AppTester(aircraft("split_flap"), now=SIM_AT, preferences=LONDON_LHR, data=sim_data())
    await tester.start()

    def requests(at: datetime) -> int:
        before = tester.render_requests
        tester.render(800, 480, at, profile=RenderProfile.COLOUR)
        return tester.render_requests - before

    assert requests(SIM_AT) == 0
    changed = SIM_AT + timedelta(minutes=1)
    later = SimulatedTraffic(51.47, -0.45).sample(changed)
    tester.subscriptions["adsb-lol"].set(snapshot(later, changed, simulated=True))
    assert requests(changed) == 1  # a flip is under way: the app asks for the next frame
    assert requests(changed + timedelta(seconds=3)) == 0


async def test_aircraft_touch_steps_through_aircraft() -> None:
    tester = AppTester(aircraft("card"), now=SIM_AT, preferences=LONDON_LHR, data=sim_data())
    await tester.start()
    first = tester.render(800, 480, profile=RenderProfile.COLOUR).image.tobytes()
    assert tester.app.on_input(InputEvent("next"))
    assert tester.render(800, 480, profile=RenderProfile.COLOUR).image.tobytes() != first
    assert tester.app.on_input(InputEvent("previous"))
    assert tester.render(800, 480, profile=RenderProfile.COLOUR).image.tobytes() == first
    assert not tester.app.on_input(InputEvent("select"))


def test_aircraft_view_maths() -> None:
    assert ring_steps(25) == [10, 20, 25]
    assert ring_steps(15) == [5, 10, 15]
    assert ring_steps(3) == [1, 2, 3]
    arc = great_circle((51.47, -0.45), (40.64, -73.78), 32)
    assert arc[0] == pytest.approx((51.47, -0.45), abs=1e-6)
    assert arc[-1] == pytest.approx((40.64, -73.78), abs=1e-6)
    assert max(p[0] for p in arc) > 52  # the great circle bows north of both ends
    half = distance_km(*arc[0], *arc[16])
    assert half == pytest.approx(distance_km(*arc[16], *arc[-1]), rel=1e-3)
    proj = fit_equirect(arc, Rect(0, 0, 400, 200), pad=10)
    xs, ys = zip(*(proj.xy(*p) for p in arc), strict=True)
    assert min(xs) >= 9.9
    assert max(xs) <= 390.1
    assert min(ys) >= 9.9
    assert max(ys) <= 190.1
    assert sentence("CLIMBING THROUGH 4,100 FT") == "Climbing through 4,100 ft"
    assert sentence("TO NEW YORK") == "To New York"
    assert sentence("2.4KM NE") == "2.4 km NE"
    rows = pack([Field("Flight", "BAW117", 6), Field("To", "NEW YORK", 12)], 12)
    assert len(rows) == 2
    assert all(sum(n for _, n in row) + len(row) - 1 <= 12 for row in rows)
    assert rows[0][0][1] == 6  # sized to the text, not stretched


@pytest.mark.parametrize(
    ("type_code", "category", "family"),
    [
        ("A320", "A3", Family.NARROWBODY),
        ("B77W", "A5", Family.WIDEBODY),
        ("CRJ9", "A3", Family.REGIONAL),
        ("DH8D", "A2", Family.TURBOPROP),
        ("GLF5", "A2", Family.BIZJET),
        ("EC35", "A7", Family.HELICOPTER),
        ("C172", "A1", Family.LIGHT),
        (None, "A7", Family.HELICOPTER),
        (None, "A5", Family.WIDEBODY),
        (None, None, Family.NARROWBODY),
    ],
)
def test_aircraft_families(type_code: str | None, category: str | None, family: Family) -> None:
    plane = Aircraft(hex="abc123", latitude=0, longitude=0, type_code=type_code, category=category)
    assert family_for(plane) is family


@pytest.mark.parametrize("family", list(Family))
def test_profiles_are_drawn_in_both_looks(family: Family) -> None:
    p = BASE[family]
    colour = render(p, 240, (230, 40, 70), paper=False)
    paper = render(p, 240, None, paper=True)
    assert colour.size == paper.size
    assert colour.getbbox() is not None
    assert set(paper.getchannel("A").get_flattened_data()) <= {0, 255}  # crisp on paper
    assert render(p, 240, None, paper=False, facing_right=False).size == colour.size
    length = fit_length(p, 300, 80)
    assert render(p, length, None, paper=False).width <= 300 + 2


def test_profiles_follow_the_type() -> None:
    def plane(code: str, category: str = "A3") -> Aircraft:
        return Aircraft(hex="abc123", latitude=0, longitude=0, type_code=code, category=category)

    a319, a321 = profile_for(plane("A319")), profile_for(plane("A321"))
    assert a321.length_m > a319.length_m
    assert a321.d < a319.d  # same diameter, longer fuselage: slimmer in proportion
    assert profile_for(plane("B744", "A5")).pods == 2
    assert profile_for(plane("CRJ9")).engines == "rear"
    assert profile_for(plane("E190")).engines == "wing"  # E-jets hang theirs under the wing
