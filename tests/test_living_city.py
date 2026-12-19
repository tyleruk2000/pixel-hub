from datetime import timedelta
from pathlib import Path
from typing import Literal
from unittest.mock import patch

import pytest
from PIL import Image
from pydantic import ValidationError

from pixelhub.apps.astronomy import solar_elevation
from pixelhub.apps.living_city import CityConfig, LivingCityApp
from pixelhub.sdk import RenderProfile
from pixelhub.sdk.testing import AppTester
from tests.golden import assert_golden
from tests.test_app_catalogue import SCREENS, DemoTester
from tests.test_data_apps import LONDON, NOW
from tests.test_hires_apps import assert_paper


@pytest.mark.parametrize(("scene", "hour"), [("skyline", 0), ("harbour", 16), ("summit", 11)])
@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
async def test_city(
    tmp_path: Path,
    *,
    scene: Literal["skyline", "harbour", "summit"],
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


async def test_panorama_and_offline() -> None:
    with pytest.raises(ValidationError):
        CityConfig(panel=2)

    async def frame(panel: int, count: int) -> Image.Image:
        t = AppTester(LivingCityApp(CityConfig(panel=panel, panels=count, clock=False)), NOW)
        await t.start()
        assert t.app.state()["temperature_c"] is None
        assert not t.app.state()["simulated"]
        image = t.render(128 // count, 64).image
        await t.stop()
        return image

    whole = await frame(1, 1)
    for i in range(2):
        assert (await frame(i + 1, 2)).tobytes() == whole.crop(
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
