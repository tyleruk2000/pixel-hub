"""Token buckets for the device API's rate limits (docs/display-protocol.md §12.2)."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

MAX_KEYS = 512
"""Buckets kept per limiter (least recently used dropped): memory stays bounded."""


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    """``rate`` events per ``per`` seconds with bursts up to ``burst``, per key.

    ``take`` spends ``cost`` tokens if available and returns None, else returns the
    seconds until it would succeed (the ``Retry-After``).
    """

    def __init__(
        self,
        rate: float,
        per: float,
        burst: float,
        monotonic: Callable[[], float],
        max_keys: int = MAX_KEYS,
    ) -> None:
        self._refill = rate / per
        self._burst = burst
        self._monotonic = monotonic
        self._max_keys = max_keys
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def take(self, key: str, cost: float = 1.0) -> float | None:
        now = self._monotonic()
        bucket = self._buckets.pop(key, None)
        if bucket is None:
            bucket = _Bucket(self._burst, now)
        bucket.tokens = min(self._burst, bucket.tokens + (now - bucket.updated) * self._refill)
        bucket.updated = now
        self._buckets[key] = bucket
        while len(self._buckets) > self._max_keys:
            self._buckets.popitem(last=False)
        if bucket.tokens >= cost:
            bucket.tokens -= cost
            return None
        return (cost - bucket.tokens) / self._refill

    def forget(self, key: str) -> None:
        self._buckets.pop(key, None)
