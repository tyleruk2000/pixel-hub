from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from pixelhub.auth import AuthService
from pixelhub.auth.sessions import SESSION_TTL, token_hash
from pixelhub.store import Store

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


class Now:
    def __init__(self) -> None:
        self.at = datetime(2026, 11, 28, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.at


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    opened = Store.open(tmp_path / "data")
    yield opened
    opened.close()


async def test_sessions_survive_restart_but_not_expiry(store: Store) -> None:
    now = Now()
    auth = AuthService(store, now)
    assert auth.setup_required
    token, expires = await auth.sessions.create()
    assert expires == now.at + SESSION_TTL
    assert auth.sessions.valid(token)
    assert not auth.sessions.valid(None)
    assert not auth.sessions.valid("wrong")
    assert auth.setup_required
    await auth.complete_setup()
    restarted = AuthService(store, now)
    assert not restarted.setup_required
    assert restarted.sessions.valid(token)
    assert [s.token_hash for s in store.sessions()] == [token_hash(token)]
    now.at += SESSION_TTL + timedelta(seconds=1)
    assert not restarted.sessions.valid(token)
    AuthService(store, now)
    assert store.sessions() == []


async def test_concurrent_session_creation_evicts_oldest_and_prunes_expired(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("pixelhub.auth.sessions.MAX_SESSIONS", 3)
    now = Now()
    sessions = AuthService(store, now).sessions
    first, _ = await sessions.create()
    now.at += timedelta(seconds=1)
    other = await asyncio.gather(*(sessions.create() for _ in range(3)))
    assert not sessions.valid(first)
    assert len(sessions) == len(store.sessions()) == 3
    assert all(sessions.valid(token) for token, _ in other)
    restarted = AuthService(store, now).sessions
    assert all(restarted.valid(token) for token, _ in other)
    now.at += SESSION_TTL
    fresh, _ = await restarted.create()
    assert restarted.valid(fresh)
    assert len(restarted) == len(store.sessions()) == 1
    await restarted.revoke(fresh)
    assert not restarted.valid(fresh)
    assert store.sessions() == []
