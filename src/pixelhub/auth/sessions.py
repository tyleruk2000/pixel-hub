"""Login sessions: random bearer tokens in a cookie, stored server-side as SHA-256 hashes.

Sessions are written to the store only on login and logout (no "last seen"
updates), checked from memory, and expire a fixed time after login.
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


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Sessions:
    def __init__(self, store: Store, now: Callable[[], datetime]) -> None:
        self._store = store
        self._now = now
        current = now()
        records = store.sessions()
        expired = [r.token_hash for r in records if r.expires_at <= current]
        store.delete_sessions(expired)
        self._active = {r.token_hash: r.expires_at for r in records if r.expires_at > current}

    def __len__(self) -> int:
        return len(self._active)

    async def create(self) -> tuple[str, datetime]:
        """A new session; returns its token and expiry."""
        token = secrets.token_urlsafe(TOKEN_BYTES)
        now = self._now()
        record = SessionRecord(token_hash(token), now, now + SESSION_TTL)
        await asyncio.to_thread(self._store.add_session, record)
        self._active[record.token_hash] = record.expires_at
        return token, record.expires_at

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        expires = self._active.get(token_hash(token))
        return expires is not None and expires > self._now()

    async def revoke(self, token: str) -> None:
        hashed = token_hash(token)
        if self._active.pop(hashed, None) is not None:
            await asyncio.to_thread(self._store.delete_sessions, [hashed])

    async def revoke_all_except(self, token: str | None) -> None:
        keep = token_hash(token) if token else None
        doomed = [h for h in self._active if h != keep]
        for hashed in doomed:
            del self._active[hashed]
        await asyncio.to_thread(self._store.delete_sessions, doomed)
