"""Per-client backoff for login and setup attempts."""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

FREE_ATTEMPTS = 5
BASE_DELAY = 1.0
MAX_DELAY = 15 * 60.0
FORGET_AFTER = 60 * 60.0
MAX_CLIENTS = 1024


@dataclass(slots=True)
class _Record:
    failures: int
    last: float
    locked_until: float


class AttemptLimiter:
    """After ``FREE_ATTEMPTS`` failures a client is locked out, for ``BASE_DELAY`` seconds
    at first and twice as long after each further failure, up to ``MAX_DELAY``.

    A success clears the client's record; records expire ``FORGET_AFTER`` seconds
    after the last failure. At most ``MAX_CLIENTS`` are tracked (oldest dropped),
    so memory stays bounded whatever a scanner does.
    """

    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._records: OrderedDict[str, _Record] = OrderedDict()

    def retry_after(self, client: str) -> float | None:
        """Seconds until ``client`` may try again, or None if it may try now."""
        record = self._records.get(client)
        if record is None:
            return None
        now = self._monotonic()
        if now - record.last > FORGET_AFTER:
            del self._records[client]
            return None
        remaining = record.locked_until - now
        return remaining if remaining > 0 else None

    def failure(self, client: str) -> None:
        now = self._monotonic()
        record = self._records.pop(client, None)
        if record is None or now - record.last > FORGET_AFTER:
            record = _Record(failures=0, last=now, locked_until=0.0)
        record.failures += 1
        record.last = now
        excess = record.failures - FREE_ATTEMPTS
        if excess >= 0:
            record.locked_until = now + min(BASE_DELAY * 2**excess, MAX_DELAY)
        self._records[client] = record
        while len(self._records) > MAX_CLIENTS:
            self._records.popitem(last=False)

    def success(self, client: str) -> None:
        self._records.pop(client, None)
