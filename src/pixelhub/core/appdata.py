"""Per-app storage backed by the database, written in batches to spare SD cards.

Each app gets one ``AppStorage`` for the life of the process (so a settings change,
which replaces the app instance, keeps what it stored). A change schedules one write
``FLUSH_DELAY`` seconds later that carries every app's pending changes in a single
transaction; an app stopping, an explicit ``flush()`` and shutdown write at once.
Cache directories live under ``<data_dir>/cache/<app id>``.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from typing import TYPE_CHECKING

from pixelhub.engine.tasks import cancel_and_wait, spawn
from pixelhub.sdk import AppCache, AppStorage
from pixelhub.store import StoreError

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime
    from pathlib import Path

    from pixelhub.store import Store

log = logging.getLogger(__name__)

FLUSH_DELAY = 60.0
"""Seconds between the first unsaved change and the batched write."""
CACHE_DIR = "cache"


class AppData:
    def __init__(
        self,
        store: Store,
        data_dir: Path,
        now: Callable[[], datetime],
        *,
        flush_delay: float = FLUSH_DELAY,
    ) -> None:
        self._store = store
        self._cache_root = data_dir / CACHE_DIR
        self._now = now
        self._delay = flush_delay
        self._storages: dict[str, AppStorage] = {}
        self._timer: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self.writes = 0
        """Database transactions written (for tests and diagnostics)."""

    def storage(self, app_id: str) -> AppStorage:
        storage = self._storages.get(app_id)
        if storage is None:
            try:
                initial = self._store.app_data(app_id)
            except StoreError:
                log.exception("cannot read stored data of app %s; starting empty", app_id)
                initial = {}
            storage = AppStorage(initial, on_change=self._schedule, flusher=self.flush)
            self._storages[app_id] = storage
        return storage

    def cache(self, app_id: str) -> AppCache:
        return AppCache(self._cache_root / app_id)

    async def discard_target(self, target_id: str) -> None:
        """Release storage and cached files after the display's apps have stopped."""
        prefix = f"{target_id}."
        async with self._lock:
            for key in list(self._storages):
                if key.startswith(prefix):
                    del self._storages[key]
            await asyncio.to_thread(self._store.delete_target_app_data, target_id)
        await asyncio.to_thread(self._clear_target_cache, prefix)

    def _clear_target_cache(self, prefix: str) -> None:
        for directory in self._cache_root.glob(f"{prefix}*"):
            try:
                shutil.rmtree(directory)
            except OSError:
                log.exception("could not remove display app cache %s", directory)

    def _schedule(self) -> None:
        if self._timer is None or self._timer.done():
            try:
                self._timer = spawn(self._flush_later(), name="pixelhub-app-data")
            except RuntimeError:  # no running loop (a synchronous caller): wait for a flush
                self._timer = None

    async def _flush_later(self) -> None:
        await asyncio.sleep(self._delay)
        await self.flush()

    async def flush(self) -> None:
        """Write every app's pending changes now, in one transaction."""
        async with self._lock:
            changes = {
                app_id: pending
                for app_id, storage in self._storages.items()
                if (pending := storage.take_changes())
            }
            if not changes:
                return
            try:
                # Shielded: cancelling the timer must not drop a batch already taken.
                write = asyncio.to_thread(self._store.put_app_data, changes, self._now())
                await asyncio.shield(write)
            except StoreError:
                log.exception("saving app data failed; kept for the next attempt")
                for app_id, pending in changes.items():
                    self._storages[app_id].restore_changes(pending)
                return
            self.writes += 1

    async def close(self) -> None:
        """Cancel the pending timer and write what is left."""
        timer, self._timer = self._timer, None
        if timer is not None and timer is not asyncio.current_task():
            await cancel_and_wait(timer)
        await self.flush()
