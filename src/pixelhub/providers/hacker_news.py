"""Official Hacker News v0 API. Only use the ranked IDs and story titles."""

from __future__ import annotations

import asyncio
import html
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Annotated

from pydantic import BaseModel, Field, JsonValue, RootModel

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

API = "https://hacker-news.firebaseio.com/v0"
LIMIT = 10
BATCH = 2
StoryId = Annotated[int, Field(strict=True, gt=0)]


class _Top(RootModel[list[StoryId]]):
    pass


class _Item(BaseModel):
    id: StoryId
    type: str | None = None
    title: str | None = None
    dead: bool = False
    deleted: bool = False


class _Result(RootModel[_Item | None]):
    pass


def _feed(titles: list[str]) -> JsonValue:
    return {"title": "Hacker News", "items": [{"title": title} for title in titles]}


class SimulatedNews:
    def sample(self, now: datetime) -> JsonValue:
        del now
        return _feed(
            [
                "Building a solar-powered clock",
                "Ask HN: What did you make this week?",
                "A tiny language for drawing maps",
            ]
        )


class HackerNews(Provider[JsonValue]):
    id = "hacker-news"
    source = "Hacker News"
    refresh_interval = timedelta(minutes=10)
    stale_after = timedelta(minutes=30)
    min_request_interval = timedelta(minutes=1)
    backoff_base = timedelta(minutes=1)
    timeout = timedelta(seconds=20)

    async def fetch(self, client: httpx.AsyncClient) -> JsonValue:
        top = await get_json(client, f"{API}/topstories.json", _Top, max_bytes=32_768)
        ranked = list(dict.fromkeys(top.root))[:LIMIT]
        titles: list[str] = []
        for offset in range(0, len(ranked), BATCH):
            batch = ranked[offset : offset + BATCH]
            results = await asyncio.gather(
                *(
                    get_json(client, f"{API}/item/{item}.json", _Result, max_bytes=131_072)
                    for item in batch
                ),
                return_exceptions=True,
            )
            for expected, result in zip(batch, results, strict=True):
                # Retain the last good snapshot (and Retry-After) on upstream failure.
                if isinstance(result, BaseException):
                    raise result
                item = result.root
                if item is None or item.dead or item.deleted or item.type != "story":
                    continue
                if item.id != expected:
                    raise ValueError("Hacker News returned a different item")
                title = " ".join(html.unescape(item.title or "").split())
                if title:
                    titles.append(title[:160])
        return _feed(titles)

    def simulated(self) -> SimulatedNews:
        return SimulatedNews()
