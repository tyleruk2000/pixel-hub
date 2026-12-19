"""Feed ticker: headlines from feeds, lists and text; paged and scrolling screens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import JsonValue, ValidationError

from pixelhub.apps.feed import FeedApp, FeedConfig, _matrix_pages, headlines
from pixelhub.sdk.testing import snapshot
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


def test_news_is_discoverable_without_changing_saved_app_ids() -> None:
    assert FeedApp.manifest.id == "feed"
    assert "news" in FeedApp.manifest.name.lower()
    for term in ("RSS", "Atom", "Hacker News"):
        assert term in FeedApp.manifest.description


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


@pytest.mark.parametrize("size", [(64, 32), (128, 64)])
async def test_long_headline_continues_across_led_pages(
    size: tuple[int, int], tmp_path: Path
) -> None:
    title = "New station opens on the riverside line with step-free access from both platforms"
    tester = await started(
        FeedConfig(source="news"), snapshot({"items": [{"title": title}]}, NOW, simulated=True)
    )
    first = tester.render(*size, now=NOW).image
    second = tester.render(*size, now=NOW + timedelta(seconds=8)).image
    if size == (64, 32):
        assert first.tobytes() != second.tobytes()
        assert_golden(first, "feed_long_first_64x32", tmp_path)
        assert_golden(second, "feed_long_next_64x32", tmp_path)
    else:
        assert first.tobytes() == second.tobytes()
        assert_golden(first, "feed_long_128x64", tmp_path)
    assert tester.app.state()["items"] == [title]
    await tester.stop()


def test_matrix_pages_preserve_long_words_and_separate_stories() -> None:
    items = ["One uncharacteristically long headline", "Next"]
    pages = _matrix_pages(items, 15, 3)
    assert pages[-1] == ["NEXT"]
    assert all(len(page) <= 3 and all(len(line) <= 15 for line in page) for page in pages)
    assert (
        "".join(line for page in pages for line in page).replace(" ", "")
        == "".join(items).replace(" ", "").upper()
    )


async def test_shared_feed_wraps_once_per_geometry_and_invalidates() -> None:
    tester = await started(FeedConfig(source="news"), FEED)
    with patch("pixelhub.apps.feed._matrix_pages", wraps=_matrix_pages) as wrapping:
        for _ in range(4):
            tester.render(64, 32)
            tester.render(128, 64)
        assert wrapping.call_count == 2
        tester.set("custom:news", {"items": [{"title": "B" * 100_000}]})
        tester.render(64, 32)
        assert wrapping.call_count == 3
        assert len(tester.app.state()["items"][0]) <= 256
    await tester.stop()
