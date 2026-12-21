from datetime import timedelta
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from pixelhub.apps.pets import AquariumApp, AquariumConfig, PetsApp, PetsConfig, preview
from pixelhub.apps.pets.sprites import FRIENDS, Species
from pixelhub.apps.pets.tank import STAGES, Theme
from pixelhub.sdk import ActionError, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester
from tests.golden import assert_golden
from tests.test_app_catalogue import SCREENS
from tests.test_data_apps import NOW
from tests.test_hires_apps import assert_paper


@pytest.mark.parametrize(
    "app", [PetsApp(PetsConfig()), AquariumApp(AquariumConfig())], ids=["pets", "aquarium"]
)
@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
async def test_artwork(
    app: PetsApp | AquariumApp, width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    tester = AppTester(app, NOW)
    await tester.start()
    frame = tester.render(width, height, profile=profile).image
    next_frame = tester.render(width, height, NOW + timedelta(seconds=2), profile=profile).image
    if profile == RenderProfile.EINK:
        assert_paper(frame)
        assert frame.tobytes() == next_frame.tobytes()
    else:
        assert frame.tobytes() != next_frame.tobytes()
    assert_golden(frame, f"{app.manifest.id}_{width}x{height}", tmp_path)
    await tester.stop()


@pytest.mark.parametrize("species", get_args(Species))
async def test_friends(species: Species, tmp_path: Path) -> None:
    friend = FRIENDS[species]
    assert all(
        len(row) == 11 for layer in (friend.face, friend.body) for row in layer.strip().splitlines()
    )
    tester = AppTester(PetsApp(PetsConfig(species=species)), NOW)
    await tester.start()
    image = tester.render(64, 32).image
    assert image.tobytes() == preview(species, 64, 32, int(NOW.timestamp() * 8)).tobytes()
    if species != "cat":
        assert_golden(image, f"pet_{species}", tmp_path)
    assert tester.app.state()["name"] == friend.name
    assert_paper(tester.render(792, 272, profile=RenderProfile.EINK).image)
    for action in ("feed", "play", "pet"):
        await tester.action(action)
        assert tester.app.state()["reaction"] == action
        assert image.tobytes() != tester.render(64, 32).image.tobytes()
        tester.render(240, 536, NOW + timedelta(seconds=2.5), profile=RenderProfile.COLOUR)
    assert tester.app.state()["friendship"] == 3
    await tester.stop()


async def test_persistent_companions() -> None:
    with pytest.raises(ValidationError):
        PetsConfig(name="a\nb")
    tester = AppTester(PetsApp(PetsConfig(name=" Nori ", habitat="lagoon")), NOW)
    tester.storage.set("cat", {"born": "bad"})
    await tester.start()
    assert tester.app.state()["name"] == "Nori"
    assert tester.app.state()["habitat"] == "lagoon"
    with pytest.raises(ActionError):
        await tester.app.on_action("tap", tester.context())
    await tester.action("play")
    assert tester.render_requests
    await tester.stop()
    other = AppTester(PetsApp(PetsConfig(species="frog")), NOW, storage=tester.storage)
    await other.start()
    assert other.app.state()["plays"] == 0
    await other.stop()
    again = AppTester(
        PetsApp(PetsConfig(show_name=False)), NOW + timedelta(days=7), storage=tester.storage
    )
    await again.start()
    assert again.app.state()["age_days"] == 7
    assert again.app.state()["plays"] == 1
    assert again.app.state()["last_action"] == "play"
    assert not again.app.state()["reaction"]
    assert (
        again.render(64, 32).image.tobytes()
        != preview("cat", 64, 32, int(again.now.timestamp() * 8)).tobytes()
    )
    await again.stop()


@pytest.mark.parametrize("theme", get_args(Theme))
async def test_growth_after_restart(theme: Theme, tmp_path: Path) -> None:
    assert all(len(set(map(len, rows))) == 1 for rows in STAGES)
    config = AquariumConfig(theme=theme, fish=6)
    tester = AppTester(AquariumApp(config), NOW)
    await tester.start()
    for action in ("feed", "tap"):
        before = tester.render(128, 64).image
        await tester.action(action)
        assert tester.app.state()["reaction"] == action
        assert (
            tester.render(128, 64, NOW + timedelta(seconds=1)).image.tobytes() != before.tobytes()
        )
    for hours, stage in ((19, "fry"), (20, "juvenile"), (68, "adult")):
        now = NOW + timedelta(hours=hours)
        await tester.app.update(UpdateContext(now, lambda: None))
        assert tester.app.state()["stage"] == stage
        assert tester.render(64, 32, now).image.getbbox()
    await tester.stop()
    resumed = AppTester(AquariumApp(config), NOW + timedelta(days=7), storage=tester.storage)
    await resumed.start()
    assert resumed.app.state()["stage"] == "mature"
    assert resumed.app.state()["feeds"] == 1
    assert_golden(resumed.render(128, 64).image, f"aquarium_{theme}_mature", tmp_path)
    await resumed.stop()
