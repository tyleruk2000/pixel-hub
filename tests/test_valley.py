from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import pytest

from pixelhub.apps.valley import ValleyApp, ValleyConfig, load, save
from pixelhub.apps.valley.model import World
from pixelhub.sdk import AppStorage, RenderProfile
from tests.golden import assert_golden
from tests.test_app_catalogue import SCREENS, DemoTester
from tests.test_data_apps import LONDON, NOW
from tests.test_hires_apps import assert_paper


def test_resume_after_six_months() -> None:
    start = date(2026, 1, 1)
    continuous = World.found(start, 42)
    resumed = World.found(start, 42)
    for day in range(1, 181):
        continuous.advance(start + timedelta(days=day))
    resumed.advance(start + timedelta(days=80))
    resumed = World.model_validate_json(resumed.model_dump_json())
    resumed.advance(start + timedelta(days=180))
    assert continuous == resumed
    assert any(p.generation >= 2 for p in resumed.people)
    assert all(p.memories and p.ambition for p in resumed.people)
    assert resumed.chronicle
    assert resumed.people
    assert max(resumed.houses) > 1


def test_world_depends_on_resources_and_decisions() -> None:
    start = date(2026, 1, 1)
    a, b = World.found(start, 5), World.found(start, 5)
    b.fish = 0
    a.advance(start + timedelta(days=7))
    b.advance(start + timedelta(days=7))
    assert a.people != b.people
    before = b.model_dump_json()
    b.advance(start)
    assert b.model_dump_json() == before


def test_durable_history() -> None:
    storage = AppStorage()
    first = date(2026, 1, 1)
    w = World.found(first, 42)
    w.advance(date(2029, 1, 1))
    save(w, storage)
    assert load(storage, first, 33) == w
    assert w.deaths > 0
    assert w.births > 0
    assert storage.size < 255 * 1024


@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
@pytest.mark.parametrize("view", ["landscape", "gazette"])
async def test_valley_render(
    tmp_path: Path,
    width: int,
    height: int,
    profile: RenderProfile,
    view: Literal["landscape", "gazette"],
) -> None:
    app = DemoTester(ValleyApp(ValleyConfig(view=view)), NOW.replace(hour=11), LONDON)
    await app.start()
    frame = app.render(width, height, profile=profile).image
    if profile == RenderProfile.EINK:
        assert_paper(frame)
    assert_golden(frame, f"valley_{view}_{width}x{height}", tmp_path)
    await app.stop()
