import json
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from pixelhub.apps.newspaper import NewspaperApp, NewspaperConfig
from pixelhub.providers.icalendar import CalendarFeed
from pixelhub.sdk import Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester
from tests.test_app_catalogue import SCREENS, DemoTester
from tests.test_data_apps import LONDON, NOW
from tests.test_hires_apps import assert_paper


@pytest.mark.parametrize(("width", "height", "profile"), SCREENS)
async def test_front_page(width: int, height: int, profile: RenderProfile, tmp_path: Path) -> None:
    now = NOW.replace(hour=8)
    config = NewspaperConfig(calendar="titles", note="Pick up film from the lab")
    tester = DemoTester(NewspaperApp(config), now, LONDON)
    await tester.start()
    state = tester.app.state()
    assert state["simulated"]
    assert state["temperature"].endswith("°C")
    assert "Design review" in state["events"][0]
    frame = tester.render(width, height, profile=profile).image
    if profile == RenderProfile.EINK:
        assert_paper(frame)
        assert (
            frame.tobytes()
            == tester.render(
                width, height, now + timedelta(seconds=20), profile=profile
            ).image.tobytes()
        )
    assert_golden(frame, f"newspaper_{width}x{height}", tmp_path)
    await tester.stop()
    assert all(sub.closed for sub in tester.by_key.values())
    assert not tester.app.state()


async def test_calendar_visibility_and_local_date() -> None:
    with pytest.raises(ValidationError):
        NewspaperConfig(credential="https://example.invalid/feed")
    prefs = Preferences(
        timezone=ZoneInfo("America/Los_Angeles"), units="imperial", location=LONDON.location
    )
    tester = DemoTester(NewspaperApp(NewspaperConfig(calendar="busy")), NOW, prefs)
    await tester.start()
    state = tester.app.state()
    assert state["date"] == "2026-11-28"
    assert state["temperature"].endswith("°F")
    assert "Design review" not in json.dumps(state)
    assert "Busy" in state["events"][0]
    tester.set("icalendar", None)
    assert tester.app.state()["events"] == ("Calendar unavailable",)
    tester.set("icalendar", CalendarFeed(configured=False))
    assert tester.app.state()["events"] == ("Set calendar credential",)
    tester.set("icalendar", CalendarFeed(skipped=1))
    assert tester.app.state()["events"] == ("Partial calendar",)
    await tester.stop()


async def test_missing_source_and_late_news() -> None:
    config = NewspaperConfig(source="local", weather=False)
    missing = AppTester(NewspaperApp(config), NOW, LONDON)
    await missing.start()
    assert missing.app.state()["items"] == ("Check your news source",)
    assert missing.app.state()["fetched_at"] is None
    assert not missing.subscriptions
    await missing.stop()
    tester = SourceTester(NewspaperApp(config), NOW, LONDON)
    await tester.start()
    assert tester.app.state()["items"] == ("No headlines available",)
    assert set(tester.by_key) == {"custom:local"}
    data = {"title": "News", "items": [{"title": "A headline " * 35}]}
    tester.set(
        "custom:local", snapshot(data, NOW - timedelta(hours=1), stale_after=timedelta(minutes=5))
    )
    assert tester.app.state()["stale"]
    assert tester.app.state()["source"] == "News"
    for w, h in [(296, 128), (792, 272), (300, 300), (240, 536)]:
        assert_paper(tester.render(w, h, profile=RenderProfile.EINK).image)
    assert tester.render(64, 32).image.getbbox()
    await tester.stop()
