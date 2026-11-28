"""First-run setup, login, logout and password changes for the single admin account."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from pixelhub.auth.limiter import AttemptLimiter
from pixelhub.auth.passwords import hash_password, verify_password
from pixelhub.auth.sessions import Sessions
from pixelhub.auth.setup_code import code_matches, new_setup_code

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from pixelhub.store import Store

log = logging.getLogger(__name__)


class AuthError(Exception):
    """Base class; the message is safe to show to the client."""


class RateLimitedError(AuthError):
    def __init__(self, retry_after: float) -> None:
        super().__init__(f"too many attempts; try again in {retry_after:.0f} s")
        self.retry_after = retry_after


class InvalidCredentialsError(AuthError):
    pass


class SetupNotPendingError(AuthError):
    pass


class AuthService:
    """One admin; no user names. Until a password exists, a setup code is pending."""

    def __init__(
        self,
        store: Store,
        now: Callable[[], datetime],
        *,
        login_limiter: AttemptLimiter | None = None,
        setup_limiter: AttemptLimiter | None = None,
    ) -> None:
        self._store = store
        self._now = now
        self._password_hash = store.password_hash()
        self.setup_code: str | None = None if self._password_hash else new_setup_code()
        self.sessions = Sessions(store, now)
        self._login_limiter = login_limiter or AttemptLimiter()
        self._setup_limiter = setup_limiter or AttemptLimiter()

    @property
    def setup_required(self) -> bool:
        return self._password_hash is None

    async def complete_setup(self, client: str, code: str, password: str) -> tuple[str, datetime]:
        """Create the admin password and log in; returns the new session."""
        if self.setup_code is None:
            raise SetupNotPendingError("setup is already complete")
        _check_limit(self._setup_limiter, client)
        if not code_matches(code, self.setup_code):
            self._setup_limiter.failure(client)
            log.warning("wrong setup code from %s", client)
            raise InvalidCredentialsError("the setup code is not correct")
        self._setup_limiter.success(client)
        # Claim the code before awaiting, so a concurrent request cannot also set a password.
        pending, self.setup_code = self.setup_code, None
        try:
            encoded = await asyncio.to_thread(hash_password, password)
            await asyncio.to_thread(self._store.set_password_hash, encoded, self._now())
        except BaseException:
            self.setup_code = pending
            raise
        self._password_hash = encoded
        log.info("first-run setup complete")
        return await self.sessions.create()

    async def login(self, client: str, password: str) -> tuple[str, datetime]:
        _check_limit(self._login_limiter, client)
        if not await self._verify(password):
            self._login_limiter.failure(client)
            log.warning("failed login from %s", client)
            raise InvalidCredentialsError("wrong password")
        self._login_limiter.success(client)
        return await self.sessions.create()

    async def change_password(self, client: str, current: str, new: str, keep: str) -> None:
        """Set a new password and end every other session."""
        _check_limit(self._login_limiter, client)
        if not await self._verify(current):
            self._login_limiter.failure(client)
            raise InvalidCredentialsError("the current password is not correct")
        encoded = await asyncio.to_thread(hash_password, new)
        await asyncio.to_thread(self._store.set_password_hash, encoded, self._now())
        self._password_hash = encoded
        await self.sessions.revoke_all_except(keep)
        log.info("admin password changed")

    async def _verify(self, password: str) -> bool:
        if self._password_hash is None:
            return False
        return await asyncio.to_thread(verify_password, password, self._password_hash)


def _check_limit(limiter: AttemptLimiter, client: str) -> None:
    retry_after = limiter.retry_after(client)
    if retry_after is not None:
        raise RateLimitedError(retry_after)
