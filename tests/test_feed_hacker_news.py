"""The Hacker News preset shares a bounded headline snapshot across displays."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.feed import FeedApp, FeedConfig, headlines
from pixelhub.providers.hacker_news import HackerNews
from pixelhub.sdk import Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 18, 17, 41, tzinfo=UTC)


async def test_fetch_is_bounded_ordered_and_never_follows_story_urls() -> None:
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "hacker-news.firebaseio.com"
        assert not request.headers.get("authorization")
        calls.append(request.url.path)
        if request.url.path == "/v0/topstories.json":
            return httpx.Response(200, json=[1, 1, *range(2, 500)])
        item = int(request.url.path.split("/")[-1].split(".")[0])
        if item == 3:
            return httpx.Response(200, content=b"null")
        return httpx.Response(
            200,
            json={
                "id": item,
                "title": f"Item {item} &amp; data",
                "url": "http://localhost",
                "dead": item == 2,
                "deleted": item == 4,
                "type": "job" if item == 5 else "story",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        feed = await HackerNews().fetch(client)
    assert len(calls) == len(set(calls)) == 11
    assert headlines(feed, "", 30) == (
        "Hacker News",
        [f"Item {i} & data" for i in (1, 6, 7, 8, 9, 10)],
    )


@pytest.mark.parametrize("payload", [["../bad"], [-1], [True], [0], {"error": "offline"}])
async def test_invalid_list_fails_before_requesting_items(payload: object) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v0/topstories.json"
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ValidationError):
            await HackerNews().fetch(client)


async def test_upstream_throttling_does_not_replace_good_snapshot_with_empty_list() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v0/topstories.json":
            return httpx.Response(200, json=[7])
        return httpx.Response(429, headers={"Retry-After": "120"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(httpx.HTTPStatusError) as exc:
            await HackerNews().fetch(client)
    assert exc.value.response.headers["Retry-After"] == "120"


async def test_preset_precedence_lifecycle_and_stale_marker(tmp_path: Path) -> None:
    app = FeedApp(FeedConfig(hacker_news=True, source="old", expression="text", max_items=1))
    value = HackerNews().simulated().sample(NOW)
    old = NOW - timedelta(hours=2)
    tester = AppTester(app, NOW, data={HackerNews.id: snapshot(value, old)})
    await tester.start()
    assert app.state()["title"] == "Hacker News"
    assert len(app.state()["items"]) == 1
    assert app.state()["stale"]
    assert app.state()["fetched_at"] == old.isoformat()
    assert not app.state()["simulated"]
    sub = tester.subscriptions[HackerNews.id]
    assert_golden(tester.render(128, 64).image, "feed_hn_stale", tmp_path)
    sub.set(None)
    assert_golden(tester.render(64, 32).image, "feed_hn_waiting", tmp_path)
    sub.set(ValueError("offline"))
    assert_golden(tester.render(128, 64).image, "feed_hn_error", tmp_path)
    await tester.stop()
    assert sub.closed


@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_golden(width: int, height: int, profile: RenderProfile, tmp_path: Path) -> None:
    value = HackerNews().simulated().sample(NOW)
    app = FeedApp(FeedConfig(hacker_news=True))
    tester = AppTester(
        app,
        NOW,
        Preferences(timezone=UTC),
        data={HackerNews.id: snapshot(value, NOW, simulated=True)},
    )
    await tester.start()
    assert app.state()["simulated"]
    canvas = tester.render(width, height, profile=profile)
    assert_golden(canvas.image, f"feed_hn_{width}x{height}_{profile.value}", tmp_path)
    await tester.stop()
