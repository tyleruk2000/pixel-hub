"""Inbound webhooks: ``POST /api/hooks/<id>`` with the hook's token stores the latest
payload in memory (nothing is written to disk) for tiles and can raise an event.

Each hook has a random token shown once when it is created (only its SHA-256
is stored). Bodies are capped at ``MAX_BODY`` bytes; each hook accepts a burst
of ``BURST`` deliveries refilled at ``RATE`` per second.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from pixelhub.integrations.ratelimit import TokenBucket
from pixelhub.integrations.simulated import SimulatedNumber
from pixelhub.providers import PushProvider, PushSink
from pixelhub.sdk.sources import WEBHOOK

if TYPE_CHECKING:
    from pydantic import JsonValue

    from pixelhub.integrations.settings import TokenSource

MAX_BODY = 65_536
RATE = 0.5
BURST = 10
TOKEN_BYTES = 24


def new_token() -> tuple[str, str]:
    """A fresh token and the hash to store."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Outcome(StrEnum):
    ACCEPTED = "accepted"
    UNKNOWN = "unknown"
    FORBIDDEN = "forbidden"
    TOO_LARGE = "too_large"
    RATE_LIMITED = "rate_limited"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class Delivery:
    value: JsonValue
    received_at: datetime
    size: int


Listener = Callable[[Delivery], None]


class WebhookStore:
    """The latest delivery per hook, with listeners for push providers."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self._hooks: dict[str, TokenSource] = {}
        self._latest: dict[str, Delivery] = {}
        self._buckets: dict[str, TokenBucket] = {}
        self._listeners: dict[str, list[Listener]] = {}
        self.on_delivery: Callable[[TokenSource, Delivery], None] | None = None
        """Called after every accepted delivery (events are raised from here)."""

    def configure(self, hooks: list[TokenSource]) -> None:
        self._hooks = {hook.id: hook for hook in hooks}
        for gone in set(self._latest) - set(self._hooks):
            del self._latest[gone]
        for gone in set(self._buckets) - set(self._hooks):
            del self._buckets[gone]

    def latest(self, hook_id: str) -> Delivery | None:
        return self._latest.get(hook_id)

    def retry_after(self, hook_id: str) -> float:
        bucket = self._buckets.get(hook_id)
        return bucket.retry_after() if bucket else 0.0

    def deliver(self, hook_id: str, token: str | None, body: bytes, content_type: str) -> Outcome:
        checked = self.admit(hook_id, token)
        if checked is not Outcome.ACCEPTED:
            return checked
        if len(body) > MAX_BODY:
            return Outcome.TOO_LARGE
        value = parse_body(body, content_type)
        if value is None:
            return Outcome.INVALID
        self.store(hook_id, value, len(body))
        return Outcome.ACCEPTED

    def admit(self, hook_id: str, token: str | None) -> Outcome:
        """Check ``token`` for ``hook_id`` and spend one delivery from its bucket."""
        hook = self._hooks.get(hook_id)
        if hook is None or not hook.token_hash:
            return Outcome.UNKNOWN
        if not token or not hmac.compare_digest(token_hash(token), hook.token_hash):
            return Outcome.FORBIDDEN
        return self.spend(hook_id)

    def spend(self, hook_id: str) -> Outcome:
        """Take one request from ``hook_id``'s bucket (ACCEPTED or RATE_LIMITED)."""
        bucket = self._buckets.setdefault(hook_id, TokenBucket(RATE, BURST))
        return Outcome.ACCEPTED if bucket.take() else Outcome.RATE_LIMITED

    def owner(self, token: str | None) -> TokenSource | None:
        """The source a token belongs to (every hash is compared, in constant time each)."""
        if not token:
            return None
        digest = token_hash(token)
        found = None
        for hook in self._hooks.values():
            if hook.token_hash and hmac.compare_digest(digest, hook.token_hash):
                found = hook
        return found

    def store(self, hook_id: str, value: JsonValue, size: int) -> None:
        """Keep an accepted value as ``hook_id``'s latest and tell its listeners."""
        hook = self._hooks[hook_id]
        delivery = Delivery(value, self._now(), size)
        self._latest[hook_id] = delivery
        for listener in list(self._listeners.get(hook_id, ())):
            listener(delivery)
        if self.on_delivery is not None:
            self.on_delivery(hook, delivery)

    def listen(self, hook_id: str, listener: Listener) -> Callable[[], None]:
        listeners = self._listeners.setdefault(hook_id, [])
        listeners.append(listener)
        if (latest := self._latest.get(hook_id)) is not None:
            listener(latest)

        def remove() -> None:
            if listener in listeners:
                listeners.remove(listener)
            if not listeners:
                self._listeners.pop(hook_id, None)

        return remove


def parse_body(body: bytes, content_type: str) -> JsonValue | None:
    """JSON for JSON content types; UTF-8 text for ``text/plain``; None otherwise."""
    media = content_type.split(";", 1)[0].strip().lower()
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if media == "application/json" or media.endswith("+json"):
        try:
            value: JsonValue = json.loads(text)
        except (ValueError, RecursionError):
            return None
        return value
    if media == "text/plain":
        return text
    return None


class WebhookFeed(PushProvider["JsonValue"]):
    """A hook's latest payload, stamped with its delivery time."""

    id = WEBHOOK
    source = "webhook"
    refresh_interval = timedelta(seconds=10)

    def __init__(self, store: WebhookStore, hook: TokenSource) -> None:
        self.store = store
        self.hook_id = hook.id
        self.stale_after = timedelta(seconds=hook.stale_after_s)

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.hook_id, int(self.stale_after.total_seconds()))

    async def listen(self, sink: PushSink[JsonValue]) -> None:
        remove = self.store.listen(self.hook_id, lambda d: sink.value(d.value, d.received_at))
        try:
            sink.ok()
            await asyncio.get_running_loop().create_future()  # until cancelled
        finally:
            remove()

    def simulated(self) -> SimulatedNumber:
        return SimulatedNumber(f"webhook:{self.hook_id}")
