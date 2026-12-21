"""``PushProvider``: data that arrives by itself (MQTT, a WebSocket, a webhook).

A push provider shares everything else with polled providers: one entry per
key, reference-counted subscribers, last-known-good snapshots with
``stale_after``, status, backoff and simulation. Instead of ``fetch`` it
implements ``listen``, which runs while the key is subscribed and hands each
new value to a ``PushSink``. In simulation mode the manager samples
``simulated()`` every ``refresh_interval``, exactly as for a polled provider.
"""

from __future__ import annotations

from abc import abstractmethod
from datetime import timedelta
from typing import TYPE_CHECKING, Protocol, TypeVar

from pixelhub.providers.base import Provider

if TYPE_CHECKING:
    from datetime import datetime

    import httpx

T = TypeVar("T")
T_contra = TypeVar("T_contra", contravariant=True)


class PushSink(Protocol[T_contra]):
    """Where a listening push provider delivers what it receives."""

    def value(self, value: T_contra, at: datetime | None = None) -> None:
        """A new value, received at ``at`` (default now). Clears any recorded failure."""
        ...

    def ok(self) -> None:
        """The link is up again (no value yet): clears the recorded failure."""
        ...

    def fail(self, error: str) -> None:
        """The link is down but ``listen`` keeps waiting for it: shown as an error while
        the last value is kept (and goes stale)."""
        ...


class PushProvider(Provider[T]):
    """A provider whose values are pushed to it rather than fetched.

    ``refresh_interval`` is only the simulated sampling period. ``backoff_max``
    is short by default: a broker or a WebSocket that comes back should be used
    again within seconds, not minutes.
    """

    backoff_base = timedelta(seconds=2)
    backoff_max = timedelta(seconds=30)

    @abstractmethod
    async def listen(self, sink: PushSink[T]) -> None:
        """Deliver values until cancelled. Raise when the link is lost: the manager
        records the failure (the last snapshot stays) and calls ``listen`` again after
        a backoff. Returning normally counts as a lost link too."""

    async def fetch(self, client: httpx.AsyncClient) -> T:
        del client
        raise TypeError(f"{type(self).__name__} is a push provider: it has no fetch()")
