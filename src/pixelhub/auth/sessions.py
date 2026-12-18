"""Bounded management sessions. Only SHA-256 hashes of the random cookies persist.

A valid cookie is reused without writes. Sessions expire a fixed time after
creation and the oldest are evicted when the server reaches its limit.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from datetime import timedelta
from typing import TYPE_CHECKING

from pixelhub.store import SessionRecord

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from pixelhub.store import Store

SESSION_TTL = timedelta(days=30)
TOKEN_BYTES = 32
MAX_SESSIONS = 128


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Sessions:
    def __init__(self, store: Store, now: Callable[[], datetime]) -> None:
        self._store = store
        self._now = now
        self._lock = asyncio.Lock()
        records = sorted(store.sessions(), key=lambda r: r.expires_at)
        current = now()
        self._active = {
            r.token_hash: r.expires_at for r in records[-MAX_SESSIONS:] if r.expires_at > current
        }
        store.delete_sessions(r.token_hash for r in records if r.token_hash not in self._active)

    def __len__(self) -> int:
        return len(self._active)

    async def create(self) -> tuple[str, datetime]:
        """Issue a session, pruning expired and excess records in the same transaction."""
        async with self._lock:
            token = secrets.token_urlsafe(TOKEN_BYTES)
            now = self._now()
            record = SessionRecord(token_hash(token), now, now + SESSION_TTL)
            keep = {key: expiry for key, expiry in self._active.items() if expiry > now}
            if len(keep) >= MAX_SESSIONS:
                del keep[next(iter(keep))]
            await asyncio.to_thread(self._store.add_session, record, self._active.keys() - keep)
            keep[record.token_hash] = record.expires_at
            self._active = keep
            return token, record.expires_at

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        expires = self._active.get(token_hash(token))
        return expires is not None and expires > self._now()

    async def revoke(self, token: str) -> None:
        hashed = token_hash(token)
        async with self._lock:
            if hashed in self._active:
                await asyncio.to_thread(self._store.delete_sessions, [hashed])
                del self._active[hashed]
