from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from pixelhub.auth import (
    AuthService,
    InvalidCredentialsError,
    RateLimitedError,
    SetupNotPendingError,
)
from pixelhub.auth.limiter import FREE_ATTEMPTS, MAX_CLIENTS, MAX_DELAY, AttemptLimiter
from pixelhub.auth.passwords import hash_password, verify_password
from pixelhub.auth.sessions import SESSION_TTL, token_hash
from pixelhub.auth.setup_code import ALPHABET, code_matches, new_setup_code
from pixelhub.store import Store

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


class Ticker:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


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


def test_password_hashing() -> None:
    encoded = hash_password("correct horse")
    assert encoded.startswith("scrypt$")
    assert hash_password("correct horse") != encoded  # salted
    assert verify_password("correct horse", encoded)
    assert not verify_password("correct horsE", encoded)
    for broken in ["", "plain", "md5$1$2$3$4$5", "scrypt$x$8$1$AA==$AA==", "scrypt$256$8$1$!$!"]:
        assert not verify_password("correct horse", broken)


def test_setup_codes() -> None:
    code = new_setup_code()
    assert len(code) == 9
    assert code[4] == "-"
    assert set(code.replace("-", "")) <= set(ALPHABET)
    assert code_matches(code.lower().replace("-", " "), code)
    assert not code_matches("AAAA-AAAA", "AAAA-AAAB")


def test_limiter_backs_off_and_forgets() -> None:
    ticker = Ticker()
    limiter = AttemptLimiter(ticker)
    for _ in range(FREE_ATTEMPTS - 1):
        limiter.failure("a")
        assert limiter.retry_after("a") is None
    limiter.failure("a")
    assert limiter.retry_after("a") == 1.0
    limiter.failure("a")
    assert limiter.retry_after("a") == 2.0
    assert limiter.retry_after("b") is None  # per client
    ticker.t += 2
    assert limiter.retry_after("a") is None
    for _ in range(30):
        limiter.failure("a")
    assert limiter.retry_after("a") == MAX_DELAY
    ticker.t += 2 * 3600
    assert limiter.retry_after("a") is None
    limiter.failure("c")
    limiter.success("c")
    assert limiter.retry_after("c") is None


def test_limiter_memory_is_bounded() -> None:
    limiter = AttemptLimiter(Ticker())
    for i in range(MAX_CLIENTS + 50):
        limiter.failure(f"10.0.{i // 256}.{i % 256}")
    assert len(limiter._records) == MAX_CLIENTS  # noqa: SLF001


async def test_setup_then_login_and_sessions(store: Store) -> None:
    now = Now()
    auth = AuthService(store, now)
    assert auth.setup_required
    code = auth.setup_code
    assert code is not None
    with pytest.raises(InvalidCredentialsError):
        await auth.complete_setup("c", "WRONG-CODE", "password1")
    token, expires = await auth.complete_setup("c", code, "password1")
    assert expires == now.at + SESSION_TTL
    assert not auth.setup_required
    assert auth.setup_code is None
    assert auth.sessions.valid(token)
    assert not auth.sessions.valid("forged")
    assert not auth.sessions.valid(None)
    with pytest.raises(SetupNotPendingError):
        await auth.complete_setup("c", code, "password2")

    with pytest.raises(InvalidCredentialsError):
        await auth.login("c", "nope")
    second, _ = await auth.login("c", "password1")
    await auth.sessions.revoke(second)
    assert not auth.sessions.valid(second)

    now.at += SESSION_TTL + timedelta(seconds=1)
    assert not auth.sessions.valid(token)  # expired


async def test_sessions_survive_restart_but_not_expiry(store: Store) -> None:
    now = Now()
    auth = AuthService(store, now)
    assert auth.setup_code is not None
    token, _ = await auth.complete_setup("c", auth.setup_code, "password1")
    restarted = AuthService(store, now)
    assert not restarted.setup_required
    assert restarted.sessions.valid(token)
    assert [s.token_hash for s in store.sessions()] == [token_hash(token)]  # never the token
    now.at += SESSION_TTL * 2
    AuthService(store, now)
    assert store.sessions() == []  # expired rows are pruned at start-up


async def test_change_password_ends_other_sessions(store: Store) -> None:
    auth = AuthService(store, Now())
    assert auth.setup_code is not None
    mine, _ = await auth.complete_setup("c", auth.setup_code, "password1")
    other, _ = await auth.login("d", "password1")
    with pytest.raises(InvalidCredentialsError):
        await auth.change_password("c", "wrong", "password2", keep=mine)
    await auth.change_password("c", "password1", "password2", keep=mine)
    assert auth.sessions.valid(mine)
    assert not auth.sessions.valid(other)
    await auth.login("c", "password2")


async def test_login_is_rate_limited(store: Store) -> None:
    ticker = Ticker()
    auth = AuthService(store, Now(), login_limiter=AttemptLimiter(ticker))
    assert auth.setup_code is not None
    await auth.complete_setup("me", auth.setup_code, "password1")
    for _ in range(FREE_ATTEMPTS):
        with pytest.raises(InvalidCredentialsError):
            await auth.login("attacker", "guess")
    with pytest.raises(RateLimitedError) as info:
        await auth.login("attacker", "password1")  # even the right password waits
    assert info.value.retry_after == 1.0
    await auth.login("me", "password1")  # other clients are unaffected
    ticker.t += 1
    await auth.login("attacker", "password1")
