"""An optional local copy desk. Only the simulation gets to supply facts or names."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from contextlib import suppress
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict

from pixelhub.sdk import AppStorage

from .model import World

Editor = Literal["off", "qwen3:0.6b", "qwen3:1.7b"]
URL = "http://127.0.0.1:11434/api/generate"
MAX_BYTES = 16 * 1024
TIMEOUT = 20
CACHE = "gazette.edition"  # The valley.* namespace is reserved for numbered save fragments.

# Each phrase in the log identifies a closed set of possible headlines. No string
# from storage, including a resident's name or location, ever enters the prompt.
HEADLINES = {
    "founded a fishing village": ("A village takes root", "Six neighbours build a future"),
    "forest reclaimed": ("The forest returns", "An empty home yields to trees"),
    " to work as a ": ("A move for work", "New work across the valley"),
    "became partners": ("A new partnership", "Two neighbours become partners"),
    " welcomed ": ("A child arrives", "A family grows"),
    " remembered ": ("In remembrance", "A life remembered"),
    "helped build a cottage": ("A cottage rises", "New walls in the valley"),
    " arrived in ": ("A new neighbour", "An arrival in the valley"),
    " residents shared ": ("Homes and the lake", "A census by the water"),
}


def stories(world: World) -> dict[str, str]:
    """Associate each headline with today's most recent matching entry."""
    result: dict[str, str] = {}
    for entry in reversed(world.chronicle):
        if not entry.startswith(f"{world.day} "):
            break
        for phrase, choices in HEADLINES.items():
            if phrase in entry:
                for headline in choices:
                    result.setdefault(headline, entry[11:])
                break
    return result


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    headline: str
    second: str


class Response(BaseModel):
    model_config = ConfigDict(strict=True)
    done: bool
    response: str


async def generate(model: Editor, choices: list[str]) -> Selection:
    options = {"type": "string", "enum": choices}
    schema = {
        "type": "object",
        "properties": {"headline": options, "second": options},
        "required": ["headline", "second"],
        "additionalProperties": False,
    }
    prompt = (
        "You edit a fictional village newspaper. Choose a compelling front-page headline "
        "and a second headline on another subject if possible. Use exact strings from the "
        "following list. Return only JSON with keys headline and second. " + json.dumps(choices)
    )
    body = {
        "model": model,
        "prompt": prompt,
        "format": schema,
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 100},
    }
    async with (
        asyncio.timeout(TIMEOUT),
        httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=TIMEOUT) as client,
        client.stream("POST", URL, json=body, headers={"Accept-Encoding": "identity"}) as response,
    ):
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity") != "identity":
            raise ValueError("Unexpected encoding")
        raw = bytearray()
        async for chunk in response.aiter_bytes():
            if len(raw) + len(chunk) > MAX_BYTES:
                raise ValueError("Response too large")
            raw.extend(chunk)
    answer = Response.model_validate_json(raw)
    if not answer.done:
        raise ValueError("Incomplete response")
    return Selection.model_validate_json(answer.response)


class Gazette:
    """One attempt per local world day, including when a playlist restarts the app."""

    def __init__(self) -> None:
        self.task: asyncio.Task[None] | None = None
        self.day = ""
        self.lines: tuple[str, ...] = ()
        self.status = "off"

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        self.task = None
        self.day = ""
        self.status = "off"
        self.lines = ()

    def _publish(self, edition: Selection, options: dict[str, str]) -> None:
        primary = options[edition.headline]
        second = options[edition.second]
        self.lines = (edition.headline, primary)
        if primary != second:
            self.lines += (edition.second, second)
        self.status = "edited"

    async def update(
        self, world: World, model: Editor, storage: AppStorage, redraw: Callable[[], None]
    ) -> None:
        if model == "off" or self.day == str(world.day):
            return
        await self.stop()
        self.day = str(world.day)
        options = stories(world)
        self.status = "fallback"
        previous = storage.get(CACHE)
        if isinstance(previous, dict) and previous.get("day") == self.day:
            with suppress(ValueError, KeyError):
                self._publish(Selection.model_validate(previous.get("selection")), options)
            return
        storage.set(CACHE, {"day": self.day})
        if options:
            self.status = "pending"
            self.task = asyncio.create_task(self._edit(model, options, storage, redraw))

    async def _edit(
        self,
        model: Editor,
        options: dict[str, str],
        storage: AppStorage,
        redraw: Callable[[], None],
    ) -> None:
        try:
            selection = await generate(model, list(options))
            self._publish(selection, options)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError):
            self.status = "fallback"
        else:
            storage.set(CACHE, {"day": self.day, "selection": selection.model_dump()})
        redraw()
