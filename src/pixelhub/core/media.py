"""Bounded private artwork in SQLite, separate from catalogue polling and backups."""

import asyncio
import base64
import json
import secrets
from collections.abc import Callable
from datetime import datetime
from typing import Any

from pixelhub.apps.pixel_studio import decode
from pixelhub.store import Store

LIMIT = 16


class Library:
    def __init__(self, store: Store, now: Callable[[], datetime]) -> None:
        self.store = store
        self.now = now
        self.lock = asyncio.Lock()
        self.entries: dict[str, dict[str, Any]] = {}
        self.files: dict[str, bytes] = {}
        for key, raw in store.app_data("_media").items():
            item = json.loads(raw)
            self.files[key] = base64.b64decode(item.pop("image"))
            self.entries[key] = item

    async def upload(self, name: str, image: str) -> dict[str, Any]:
        async with self.lock:
            if len(self.files) >= LIMIT:
                raise ValueError("Library full. Remove a picture before adding another.")
            data = base64.b64decode(image, validate=True)
            clip = await asyncio.to_thread(decode, data)
            key = secrets.token_hex(12)
            item = {"id": key, "name": name, "frames": len(clip.frames)}
            await self.save(key, json.dumps({**item, "image": image}))
            self.entries[key] = item
            self.files[key] = data
            return item

    async def save(self, key: str, document: str | None) -> None:
        await asyncio.to_thread(self.store.put_app_data, {"_media": {key: document}}, self.now())

    async def remove(self, key: str) -> None:
        async with self.lock:
            await self.save(key, None)
            self.entries.pop(key, None)
            self.files.pop(key, None)
