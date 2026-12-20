from datetime import timedelta
from pathlib import Path

import pytest

from pixelhub.apps.sports import SportsApp, SportsConfig
from pixelhub.sdk import RenderProfile, UpdateContext
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester
from tests.test_app_catalogue import SCREENS
from tests.test_data_apps import NOW
from tests.test_hires_apps import assert_paper

GAME = {"home": "Falcons", "away": "North", "status": "live", "home_score": 1, "away_score": 1}


@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
async def test_scoring_change(
    width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    app = SportsApp(SportsConfig())
    tester = SourceTester(app, NOW, data={"custom:scores": {"games": [GAME]}})
    await tester.start()
    assert app.state()["goal"] is None
    now = NOW + timedelta(seconds=5)
    tester.set("custom:scores", {"games": [dict(GAME, away_score=2)]}, now)
    await app.update(UpdateContext(now, lambda: None))
    assert app.state()["goal"] == "North"
    frame = tester.render(width, height, profile=profile).image
    following = tester.render(width, height, now + timedelta(seconds=1), profile=profile).image
    if profile == RenderProfile.EINK:
        assert_paper(frame)
        assert frame.tobytes() == following.tobytes()
    else:
        assert frame.tobytes() != following.tobytes()
        assert_golden(frame, f"sports_goal_{width}x{height}", tmp_path)
    await app.update(UpdateContext(now + timedelta(seconds=9), lambda: None))
    assert app.state()["goal"] is None
    await tester.stop()


async def test_change_guards_and_upcoming_countdown() -> None:
    for allow in (True, False):
        app = SportsApp(SportsConfig(celebrate_goals=allow))
        tester = SourceTester(app, NOW, data={"custom:scores": {"games": [GAME]}})
        await tester.start()
        for index, (game, expected) in enumerate(
            [
                (dict(GAME, home_score=2), "Falcons"),
                (GAME, None),
                (dict(GAME, home_score=4), None),
                (dict(GAME, home_score=None), None),
                (dict(GAME, home_score=1), None),
                (dict(GAME, status="final", home_score=2), None),
                (
                    dict(GAME, status="scheduled", start=(NOW + timedelta(hours=2)).isoformat()),
                    None,
                ),
            ],
            1,
        ):
            now = NOW + timedelta(seconds=5 * index)
            tester.set("custom:scores", {"games": [game]}, now)
            await app.update(UpdateContext(now, lambda: None))
            assert app.state()["goal"] == (expected if allow else None)
        assert app.state()["countdowns"] == ["2h 00m"]
        assert tester.render(128, 64).image.getbbox()
        await tester.stop()


async def test_do_not_celebrate_ambiguous_or_outdated_matches() -> None:
    app = SportsApp(SportsConfig())
    tester = SourceTester(app, NOW, data={"custom:scores": {"games": [GAME]}})
    await tester.start()
    goal = dict(GAME, home_score=2)
    for seconds, games in [
        (1, [goal, goal]),
        (2, [GAME]),
        (400, [goal]),
        (450, [dict(goal, home_score=3, status="final")]),
    ]:
        now = NOW + timedelta(seconds=seconds)
        tester.set("custom:scores", {"games": games}, now)
        await app.update(UpdateContext(now, lambda: None))
        assert app.state()["goal"] is None
    await tester.stop()
