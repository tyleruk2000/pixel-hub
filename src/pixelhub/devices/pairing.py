"""Pairing: pending registrations, the code shown on the device, one-time token delivery.

docs/display-protocol.md §3. Everything here lives in memory only: a restart
forgets pending registrations (devices register again). The poll secret and
device tokens are kept only as SHA-256 hashes, except a token between its
approval and its single collection.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from pixelhub.devices.capabilities import DisplayCapabilities
from pixelhub.devices.ratelimit import RateLimiter

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
"""No 0/O or 1/I: codes are read off small screens."""
CODE_LENGTH = 6
PENDING_TTL = timedelta(seconds=600)
POLL_INTERVAL_S = 5
MAX_PENDING = 16
MAX_PENDING_PER_ADDRESS = 4
REGISTER_PER_MINUTE = 6
TOKEN_PREFIX = "phd1_"  # noqa: S105 - a prefix secret scanners recognise, not a secret

PairingState = Literal["pending", "approved", "rejected", "collected"]


class PairingError(Exception):
    """A pairing request the protocol answers with an error (status, code, detail)."""

    def __init__(
        self, status: int, code: str, detail: str, retry_after: float | None = None
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.retry_after = retry_after


def random_secret() -> str:
    """32 CSPRNG bytes as base64url without padding (43 characters)."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


def new_token() -> str:
    return TOKEN_PREFIX + random_secret()


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def normalise_code(text: str) -> str:
    """What a person typed, as a code: case and separators do not matter."""
    return "".join(ch for ch in text.upper() if ch.isalnum())


def format_code(code: str) -> str:
    return f"{code[:3]}-{code[3:]}"


@dataclass(slots=True)
class PendingDevice:
    pairing_id: str
    code: str
    """Six characters, without the separator."""
    secret_hash: str
    capabilities: DisplayCapabilities
    address: str
    created_at: datetime
    expires_at: datetime
    state: PairingState = "pending"
    token: str | None = field(default=None, repr=False)
    """Between approval and collection only."""
    device_key: str | None = None
    target_id: str | None = None
    name: str | None = None
    last_poll: float | None = None
    collected_by: str | None = None


@dataclass(frozen=True, slots=True)
class Approved:
    token: str
    device_key: str
    name: str
    target_id: str


class Pairing:
    def __init__(self, now: Callable[[], datetime], monotonic: Callable[[], float]) -> None:
        self._now = now
        self._monotonic = monotonic
        self._entries: dict[str, PendingDevice] = {}
        self._register_limit = RateLimiter(REGISTER_PER_MINUTE, 60, REGISTER_PER_MINUTE, monotonic)

    def _expire(self) -> None:
        now = self._now()
        for pairing_id in [p for p, e in self._entries.items() if e.expires_at <= now]:
            del self._entries[pairing_id]

    def pending(self) -> list[PendingDevice]:
        """Registrations waiting for approval, oldest first."""
        self._expire()
        return [e for e in self._entries.values() if e.state == "pending"]

    def register(
        self, capabilities: DisplayCapabilities, address: str
    ) -> tuple[PendingDevice, str]:
        """A new pending entry and its poll secret (returned once, stored hashed)."""
        self._expire()
        if (wait := self._register_limit.take(address)) is not None:
            raise PairingError(429, "rate_limited", "too many registrations", wait)
        waiting = self.pending()
        if len(waiting) >= MAX_PENDING or (
            sum(e.address == address for e in waiting) >= MAX_PENDING_PER_ADDRESS
        ):
            oldest = min(e.expires_at for e in waiting)
            retry = max(1.0, (oldest - self._now()).total_seconds())
            raise PairingError(429, "pending_limit", "too many devices waiting to pair", retry)
        codes = {e.code for e in self._entries.values()}
        code = _random_code()
        while code in codes:
            code = _random_code()
        secret = random_secret()
        now = self._now()
        entry = PendingDevice(
            pairing_id="pr_" + base64.urlsafe_b64encode(secrets.token_bytes(15)).decode(),
            code=code,
            secret_hash=hash_secret(secret),
            capabilities=capabilities,
            address=address,
            created_at=now,
            expires_at=now + PENDING_TTL,
        )
        self._entries[entry.pairing_id] = entry
        return entry, secret

    def poll(self, pairing_id: str, secret: str | None, address: str) -> PendingDevice:
        """The entry, checked; an approved entry is marked collected (its token returned once).

        Raises ``PairingError`` for every answer that is not 200.
        """
        self._expire()
        entry = self._entries.get(pairing_id)
        if entry is None:
            raise PairingError(404, "pairing_expired", "pairing expired or unknown; register again")
        if secret is None or not hmac.compare_digest(hash_secret(secret), entry.secret_hash):
            raise PairingError(401, "bad_secret", "wrong poll secret")
        now = self._monotonic()
        if entry.last_poll is not None and now - entry.last_poll < POLL_INTERVAL_S - 1:
            retry = POLL_INTERVAL_S - 1 - (now - entry.last_poll)
            raise PairingError(429, "rate_limited", "polling too fast", retry)
        entry.last_poll = now
        if entry.state == "rejected":
            raise PairingError(403, "pairing_rejected", "pairing was rejected in PixelHub")
        if entry.state == "collected":
            raise PairingError(
                410,
                "already_collected",
                "token already collected; remove the device and pair again",
            )
        if entry.state == "approved":
            entry.state = "collected"
            entry.collected_by = address
        return entry

    def take_token(self, entry: PendingDevice) -> str:
        """The approved token, removed from memory (call right after ``poll`` collected it)."""
        token, entry.token = entry.token, None
        if token is None:
            raise PairingError(410, "already_collected", "token already collected")
        return token

    def find_code(self, typed: str) -> PendingDevice | None:
        code = normalise_code(typed)
        return next((e for e in self.pending() if e.code == code), None)

    def approve(self, entry: PendingDevice, approved: Approved) -> None:
        entry.state = "approved"
        entry.token = approved.token
        entry.device_key = approved.device_key
        entry.target_id = approved.target_id
        entry.name = approved.name

    def reject(self, pairing_id: str) -> bool:
        entry = self._entries.get(pairing_id)
        if entry is None or entry.state != "pending":
            return False
        entry.state = "rejected"
        return True

    def awaiting_collection(self, target_id: str) -> bool:
        """Approved for ``target_id`` but the device has not collected its token yet."""
        self._expire()
        return any(
            e.target_id == target_id and e.state == "approved" for e in self._entries.values()
        )

    def entry(self, pairing_id: str) -> PendingDevice | None:
        self._expire()
        return self._entries.get(pairing_id)


def _random_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
