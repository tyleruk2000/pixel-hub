from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from PIL import Image
from pydantic import ValidationError

from pixelhub.apps.astronomy import solar_elevation
from pixelhub.apps.living_city import CityConfig, CityScene, LivingCityApp
from pixelhub.apps.living_city.art import Scene
from pixelhub.apps.living_city.render import animate
from pixelhub.sdk import Location, Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.test_app_catalogue import SCREENS, DemoTester
from tests.test_data_apps import LONDON, NOW, forecast
from tests.test_hires_apps import assert_paper

NEW_SCENES: dict[CityScene, int] = {
    "alley": 0,
    "skyport": 16,
    "highway": 0,
    "alpenglow": 16,
    "aurora": 0,
    "falls": 11,
    "canyon": 16,
    "dunes": 16,
    "lighthouse": 16,
    "observatory": 0,
    "ocean": 11,
    "orbital": 0,
    "market": 0,
    "railway": 16,
    "island": 11,
    "kingdom": 16,
    "forest": 0,
    "alien": 0,
    "volcano": 16,
    "arctic": 11,
    "circuit": 0,
    "countryside": 11,
}


@pytest.mark.parametrize(
    ("scene", "hour"),
    [
        ("skyline", 0),
        ("harbour", 16),
        ("summit", 11),
        ("london", 16),
        ("tokyo", 0),
        *NEW_SCENES.items(),
    ],
)
@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
async def test_city(
    tmp_path: Path,
    *,
    scene: CityScene,
    hour: int,
    width: int,
    height: int,
    profile: RenderProfile,
) -> None:
    now = NOW.replace(hour=hour)
    tester = DemoTester(LivingCityApp(CityConfig(scene=scene, aircraft=True)), now, LONDON)
    await tester.start()
    a = tester.render(width, height, profile=profile).image
    b = tester.render(width, height, now + timedelta(seconds=2), profile=profile).image
    assert tester.app.state()["simulated"]
    assert tester.app.state()["phase"] == {0: "night", 16: "twilight", 11: "day"}[hour]
    if profile == RenderProfile.EINK:
        assert_paper(a)
        assert a.tobytes() == b.tobytes()
    else:
        assert a.tobytes() != b.tobytes()
    assert_golden(a, f"city_{scene}_{width}x{height}", tmp_path)
    await tester.stop()


@pytest.mark.parametrize("scene", ["skyline", "london", "tokyo", *NEW_SCENES])
@pytest.mark.parametrize("panels", [2, 3, 4])
async def test_panorama_and_offline(scene: CityScene, panels: int) -> None:
    with pytest.raises(ValidationError):
        CityConfig(panel=2)

    async def frame(panel: int, count: int) -> Image.Image:
        t = AppTester(
            LivingCityApp(CityConfig(scene=scene, panel=panel, panels=count, clock=False)), NOW
        )
        await t.start()
        assert t.app.state()["temperature_c"] is None
        assert not t.app.state()["simulated"]
        image = t.render(64 * panels // count, 64).image
        await t.stop()
        return image

    whole = await frame(1, 1)
    for i in range(panels):
        assert (await frame(i + 1, panels)).tobytes() == whole.crop(
            (64 * i, 0, 64 * (i + 1), 64)
        ).tobytes()


async def test_render_reuses_one_sky_until_the_next_minute() -> None:
    tester = DemoTester(LivingCityApp(CityConfig(aircraft=True)), NOW, LONDON)
    await tester.start()
    with patch("pixelhub.apps.living_city.solar_elevation", wraps=solar_elevation) as sun:
        for i in range(15):
            tester.render(128, 64, NOW + timedelta(seconds=60 + i))
        assert sun.call_count == 1
    await tester.stop()


@pytest.mark.parametrize(
    ("month", "north", "south"),
    [
        (3, "spring", "autumn"),
        (6, "summer", "winter"),
        (9, "autumn", "spring"),
        (12, "winter", "summer"),
    ],
)
async def test_local_seasons(month: int, north: str, south: str) -> None:
    # The first hour of the new season locally still falls in the preceding UTC month.
    now = NOW.replace(day=1, month=month) - timedelta(hours=9)
    for latitude, expected in [(51, north), (-34, south), (None, north)]:
        location = Location("City", latitude, 0) if latitude else None
        prefs = Preferences(timezone=ZoneInfo("Asia/Tokyo"), location=location)
        tester = AppTester(LivingCityApp(CityConfig(weather=False)), now, prefs)
        await tester.start()
        assert tester.app.state()["season"] == expected
        assert not tester.subscriptions
        await tester.stop()


async def test_thunder_needs_fresh_weather(tmp_path: Path) -> None:
    weather = forecast()

    def conditions(code: int) -> object:
        return weather.model_copy(
            update={"current": weather.current.model_copy(update={"code": code})}
        )

    async def frame(code: int, age: int) -> Image.Image:
        data = snapshot(
            conditions(code), NOW.replace(second=0) - timedelta(hours=age), simulated=True
        )
        tester = AppTester(
            LivingCityApp(CityConfig(scene="london")), NOW, LONDON, {"open-meteo": data}
        )
        await tester.start()
        assert tester.app.state()["weather_code"] == (code if not age else None)
        img = tester.render(128, 64, NOW.replace(second=0)).image
        await tester.stop()
        return img

    storm = await frame(95, 0)
    assert storm.tobytes() != (await frame(61, 0)).tobytes()
    assert (await frame(95, 2)).tobytes() == (await frame(61, 2)).tobytes()
    assert_golden(storm, "city_london_thunder", tmp_path)


@pytest.mark.parametrize(("paper", "cloudy"), [(False, False), (False, True), (True, False)])
@pytest.mark.parametrize("phase", ["day", "night"])
def test_brief_sky_events_only_in_clear_animated_scenes(
    phase: str, paper: bool, cloudy: bool
) -> None:
    scene = Scene(128, 64, phase, 90, "skyline", paper, cloudy, 100)

    def sky(tick: int) -> bytes:
        return animate(scene, tick, "", flight=False).crop((0, 0, 128, 16)).tobytes()

    ordinary = sky(300)
    changes = sum(sky(tick) != ordinary for tick in range(960))
    if paper or cloudy:
        assert changes == 0
    else:
        assert 0 < changes < 100


async def test_sim_and_stale_badges_leave_the_clock_readable(tmp_path: Path) -> None:
    prefs = Preferences(location=LONDON.location, hour_format=12)
    expired = snapshot(forecast(), NOW - timedelta(hours=2), simulated=True)

    async def frame(data: object) -> Image.Image:
        tester = AppTester(
            LivingCityApp(CityConfig(scene="tokyo")), NOW, prefs, {"open-meteo": data}
        )
        await tester.start()
        img = tester.render(64, 32).image
        await tester.stop()
        return img

    stale = await frame(expired)
    clock = (0, 0, 35, 8)
    assert stale.crop(clock).tobytes() == (await frame(None)).crop(clock).tobytes()
    assert_golden(stale, "city_tokyo_stale_sim_64x32", tmp_path)


@pytest.mark.parametrize(("width", "height", "paper"), [(64, 32, False), (396, 136, True)])
def test_each_season_has_distinct_foliage(width: int, height: int, paper: bool) -> None:
    frames = {
        animate(
            Scene(width, height, "day", 90, "tokyo", paper, False, 100, season=season),
            0,
            "",
            flight=False,
        ).tobytes()
        for season in ("spring", "summer", "autumn", "winter")
    }
    assert len(frames) == 4


@pytest.mark.parametrize("phase", ["day", "night", "twilight"])
def test_landscapes_have_independent_motion_and_repeatable_frames(phase: str) -> None:
    first = {}
    for name in NEW_SCENES:
        scene = Scene(128, 64, phase, 108, name, False, False, 27)
        frames = {animate(scene, tick, "", flight=False).tobytes() for tick in (204, 220, 236, 252)}
        assert len(frames) > 1, name
        first[name] = animate(scene, 204, "", flight=False).tobytes()
    assert len(set(first.values())) == len(first)
    for name, pixels in first.items():
        assert (
            animate(
                Scene(128, 64, phase, 108, name, False, False, 27), 204, "", flight=False
            ).tobytes()
            == pixels
        )


@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
async def test_landscape_clock_is_independent_of_artwork(
    width: int, height: int, profile: RenderProfile
) -> None:
    clocks = set()
    for name in NEW_SCENES:
        app = AppTester(LivingCityApp(CityConfig(scene=name)), NOW)
        await app.start()
        frame = app.render(width, height, profile=profile).image
        scale = max(1, min(width // 112, height // 58))
        rect = (0, 0, (19 if height == 32 else 29) * scale, (7 if height == 32 else 11) * scale)
        clocks.add(frame.crop(rect).tobytes())
        await app.stop()
    assert len(clocks) == 1
