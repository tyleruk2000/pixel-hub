"""``SimBridgeService``: bridge tokens, the ingest of telemetry messages and the latest
state per simulator (docs/sim-bridge.md).

A bridge token (``phsb1_…``) is created in Settings → Sim bridge, shown once and
stored only as its SHA-256. It authorises exactly one thing: sending telemetry
to ``/api/bridge/v1``. Every message is size-capped, validated and rate limited
per kind; excess is dropped (latest value wins, nothing queues). Connection
status is kept in memory only, so 20 messages a second never touch the SD card.

The hub creates one service and ``bind``s it; ``SimBridgeFeed`` providers find it
with ``current()`` (one per process, like the MQTT client).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pixelhub.integrations.ratelimit import TokenBucket
from pixelhub.integrations.simbridge.protocol import Message, MessageError, Status, parse_text
from pixelhub.integrations.simbridge.state import SimState

if TYPE_CHECKING:
    from pixelhub.store import Store

log = logging.getLogger(__name__)

SETTING_KEY = "sim_bridge"
TOKEN_PREFIX = "phsb1_"  # noqa: S105 - a prefix, not a secret
TOKEN_BYTES = 24
MAX_TOKENS = 8
MAX_SOCKETS_PER_TOKEN = 2
TOKEN_PATTERN = re.compile(r"^phsb1_[A-Za-z0-9_-]{20,64}$")
KIND_LIMITS: dict[str, tuple[float, int]] = {
    "telemetry": (30.0, 30),
    "standings": (2.0, 4),
    "session": (1.0, 4),
    "status": (2.0, 6),
    "event": (5.0, 20),
}
"""Per token and kind: messages per second and burst. Excess is dropped."""
AUTH_FAILURES = 5
AUTH_WINDOW_S = 60.0
"""Per client address: after this many failed authentications in the window, 429."""
MAX_INVALID_STREAK = 20
CONNECTED_WITHIN_S = 10.0
"""A bridge on HTTP counts as connected while it posted this recently."""
"""A WebSocket sending this many invalid messages in a row is closed."""

Listener = Callable[[SimState], None]


class BridgeToken(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, Field(pattern=r"^b[0-9a-f]{8}$")]
    name: Annotated[str, Field(min_length=1, max_length=40)]
    token_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    created_at: datetime


class SimBridgeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tokens: tuple[BridgeToken, ...] = Field(default=(), max_length=MAX_TOKENS)


class AuthError(Exception):
    def __init__(
        self, status: int, code: str, detail: str, retry_after: float | None = None
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.retry_after = retry_after


Outcome = Literal["accepted", "dropped", "invalid"]


@dataclass
class SimSeen:
    running: bool = False
    version: str | None = None
    last_message_at: datetime | None = None


@dataclass
class BridgeLink:
    """Memory-only status of one token's bridge."""

    sockets: int = 0
    address: str | None = None
    bridge_version: str | None = None
    transport: str | None = None
    connected_at: datetime | None = None
    last_message_at: datetime | None = None
    accepted: int = 0
    dropped: int = 0
    invalid: int = 0
    last_error: str | None = None
    sims: dict[str, SimSeen] = field(default_factory=dict)
    buckets: dict[str, TokenBucket] = field(default_factory=dict)

    def bucket(self, kind: str) -> TokenBucket:
        if kind not in self.buckets:
            rate, burst = KIND_LIMITS[kind]
            self.buckets[kind] = TokenBucket(rate, burst)
        return self.buckets[kind]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)


def bearer(header: str | None) -> str | None:
    scheme, _, value = (header or "").partition(" ")
    value = value.strip()
    return value if scheme.lower() == "bearer" and TOKEN_PATTERN.fullmatch(value) else None


class SimBridgeService:
    def __init__(self, store: Store | None, now: Callable[[], datetime]) -> None:
        self._store = store
        self._now = now
        self.settings = self._load()
        self.links: dict[str, BridgeLink] = {}
        self._states: dict[str, SimState] = {}
        self._listeners: dict[str, list[Listener]] = {}
        self._auth_failures: dict[str, list[datetime]] = {}
        self._revoked: dict[str, asyncio.Event] = {}

    def _load(self) -> SimBridgeSettings:
        raw = self._store.settings().get(SETTING_KEY) if self._store is not None else None
        if raw is None:
            return SimBridgeSettings()
        try:
            return SimBridgeSettings.model_validate(raw)
        except ValidationError as exc:
            log.warning("stored sim bridge settings are invalid, using none: %s", exc)
            return SimBridgeSettings()

    async def _save(self, settings: SimBridgeSettings) -> None:
        if self._store is not None:
            await asyncio.to_thread(
                self._store.put_setting, SETTING_KEY, settings.model_dump(mode="json")
            )
        self.settings = settings

    # -- tokens --------------------------------------------------------------------------

    async def create_token(self, name: str) -> tuple[BridgeToken, str]:
        """A new token; the secret is returned once and never stored."""
        if len(self.settings.tokens) >= MAX_TOKENS:
            raise ValueError(f"at most {MAX_TOKENS} bridge tokens")
        secret = new_token()
        token = BridgeToken(
            id=f"b{secrets.token_hex(4)}",
            name=name.strip()[:40] or "Sim bridge",
            token_hash=hash_token(secret),
            created_at=self._now(),
        )
        await self._save(SimBridgeSettings(tokens=(*self.settings.tokens, token)))
        return token, secret

    async def revoke(self, token_id: str) -> None:
        kept = tuple(t for t in self.settings.tokens if t.id != token_id)
        if len(kept) == len(self.settings.tokens):
            raise LookupError(f"no bridge token {token_id!r}")
        await self._save(SimBridgeSettings(tokens=kept))
        self.links.pop(token_id, None)
        if (revoked := self._revoked.pop(token_id, None)) is not None:
            revoked.set()

    def revoked_signal(self, token_id: str) -> asyncio.Event:
        """Set when the token is revoked: open sockets close at once."""
        return self._revoked.setdefault(token_id, asyncio.Event())

    def authenticate(self, header: str | None, client: str) -> str:
        """The token id for an ``Authorization: Bearer phsb1_…`` header."""
        now = self._now()
        recent = [
            at
            for at in self._auth_failures.get(client, ())
            if (now - at).total_seconds() < AUTH_WINDOW_S
        ]
        if len(recent) >= AUTH_FAILURES:
            wait = AUTH_WINDOW_S - (now - recent[0]).total_seconds()
            raise AuthError(429, "rate_limited", "too many failed attempts", wait)
        secret = bearer(header)
        if secret is not None:
            digest = hash_token(secret)
            for token in self.settings.tokens:
                if hmac.compare_digest(digest, token.token_hash):
                    return token.id
        if len(self._auth_failures) > 256:  # noqa: PLR2004 - bounded memory
            self._auth_failures.clear()
        self._auth_failures[client] = [*recent, now]
        raise AuthError(401, "unauthorized", "missing or unknown bridge token")

    def token(self, token_id: str) -> BridgeToken | None:
        return next((t for t in self.settings.tokens if t.id == token_id), None)

    # -- connections ---------------------------------------------------------------------

    def link(self, token_id: str) -> BridgeLink:
        return self.links.setdefault(token_id, BridgeLink())

    def open_socket(self, token_id: str, address: str) -> bool:
        link = self.link(token_id)
        if link.sockets >= MAX_SOCKETS_PER_TOKEN:
            return False
        link.sockets += 1
        link.address = address
        link.transport = "websocket"
        link.connected_at = self._now()
        return True

    def close_socket(self, token_id: str) -> None:
        link = self.links.get(token_id)
        if link is not None:
            link.sockets = max(0, link.sockets - 1)

    # -- ingest --------------------------------------------------------------------------

    def ingest_text(self, token_id: str, text: str | bytes, *, transport: str) -> Outcome:
        link = self.link(token_id)
        try:
            message = parse_text(text)
        except MessageError as exc:
            link.invalid += 1
            link.last_error = str(exc)
            return "invalid"
        return self.ingest(token_id, message, transport=transport)

    def ingest(self, token_id: str, message: Message, *, transport: str) -> Outcome:
        link = self.link(token_id)
        if transport == "http" and link.sockets == 0:
            link.transport = "http"
        if not link.bucket(message.kind).take():
            link.dropped += 1
            return "dropped"
        now = self._now()
        link.accepted += 1
        link.last_message_at = now
        seen = link.sims.setdefault(message.sim, SimSeen())
        seen.last_message_at = now
        if isinstance(message.data, Status):
            seen.running = message.data.connected
            seen.version = message.data.sim_version
            link.bridge_version = message.data.bridge_version or link.bridge_version
        state = self._states.get(message.sim) or SimState(message.sim)
        state = state.with_message(message, now)
        self._states[message.sim] = state
        for listener in list(self._listeners.get(message.sim, ())):
            try:
                listener(state)
            except Exception:
                log.exception("sim bridge listener failed")
        return "accepted"

    # -- for providers -------------------------------------------------------------------

    def state(self, sim: str) -> SimState | None:
        return self._states.get(sim)

    def listen(self, sim: str, listener: Listener) -> Callable[[], None]:
        listeners = self._listeners.setdefault(sim, [])
        listeners.append(listener)
        if (state := self._states.get(sim)) is not None:
            listener(state)

        def remove() -> None:
            if listener in listeners:
                listeners.remove(listener)

        return remove

    # -- status for the UI ---------------------------------------------------------------

    def status(self) -> list[dict[str, object]]:
        now = self._now()
        rows: list[dict[str, object]] = []
        for token in self.settings.tokens:
            link = self.links.get(token.id) or BridgeLink()
            age = (now - link.last_message_at).total_seconds() if link.last_message_at else None
            rows.append(
                {
                    "id": token.id,
                    "name": token.name,
                    "created_at": token.created_at,
                    "connected": link.sockets > 0 or (age is not None and age < CONNECTED_WITHIN_S),
                    "transport": link.transport,
                    "address": link.address,
                    "bridge_version": link.bridge_version,
                    "last_message_at": link.last_message_at,
                    "last_message_age_s": round(age, 1) if age is not None else None,
                    "accepted": link.accepted,
                    "dropped": link.dropped,
                    "invalid": link.invalid,
                    "last_error": link.last_error,
                    "sims": [
                        {
                            "sim": sim,
                            "running": seen.running,
                            "version": seen.version,
                            "last_message_at": seen.last_message_at,
                        }
                        for sim, seen in sorted(link.sims.items())
                    ],
                }
            )
        return rows


_current: SimBridgeService | None = None


def bind(service: SimBridgeService | None) -> None:
    """Make ``service`` the one providers use (the hub does this; tests too)."""
    global _current  # noqa: PLW0603 - one per process, like the MQTT client
    _current = service


def current() -> SimBridgeService | None:
    return _current
