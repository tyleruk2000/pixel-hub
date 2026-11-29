"""Feed ticker: headlines from feeds, lists and text; paged and scrolling screens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import JsonValue, ValidationError

from pixelhub.apps.feed import FeedApp, FeedConfig, headlines
from tests.golden import assert_golden
from tests.integrations.tiles_helpers import SourceTester

NOW = datetime(2026, 11, 29, 14, 0, 1, tzinfo=UTC)
FIRST = "Council approves new cycle lanes on the high street"
SECOND = "Weather: a cold, bright weekend ahead"
FEED: JsonValue = {
    "title": "Example News",
    "items": [
        {"title": title, "link": "", "published": None, "summary": ""}
        for title in (FIRST, SECOND, "")
    ],
}


def test_headlines_from_feeds_lists_and_text() -> None:
    assert headlines(FEED, "", 10) == ("Example News", [FIRST, SECOND])
    assert headlines(FEED, "", 1)[1] == [FIRST]
    assert headlines({"messages": ["a", "b", None]}, "messages", 10) == ("", ["a", "b"])
    assert headlines({"message": "Hello"}, "message", 10) == ("", ["Hello"])
    assert headlines(None, "", 10) == ("", [])
    with pytest.raises(ValidationError):
        FeedConfig(source="Bad Id")
    with pytest.raises(ValidationError):
        FeedConfig(source="news", expression="x | eval")


async def started(config: FeedConfig, value: object) -> SourceTester:
    tester = SourceTester(FeedApp(config), now=NOW, data={"custom:news": value})
    await tester.start()
    return tester


@pytest.mark.parametrize("size", [(128, 64), (64, 32)], ids=lambda s: f"{s[0]}x{s[1]}")
async def test_screens(size: tuple[int, int], tmp_path: Path) -> None:
    width, height = size
    paged = await started(FeedConfig(source="news"), FEED)
    assert_golden(paged.render(width, height).image, f"feed_paged_{width}x{height}", tmp_path)
    scroll = await started(FeedConfig(source="news", mode="scroll", label="News"), FEED)
    image = scroll.render(width, height, now=NOW + timedelta(seconds=2)).image
    assert_golden(image, f"feed_scroll_{width}x{height}", tmp_path)
    assert scroll.app.state()["items"][0].startswith("Council")


async def test_notices(tmp_path: Path) -> None:
    unset = await started(FeedConfig(), None)
    assert_golden(unset.render(128, 64).image, "feed_unset_128x64", tmp_path)
    waiting = await started(FeedConfig(source="news"), None)
    assert_golden(waiting.render(128, 64).image, "feed_waiting_128x64", tmp_path)
