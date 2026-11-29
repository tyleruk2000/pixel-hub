"""Data providers: shared fetching, caching, freshness and simulation for apps.

Providers own all network access. Apps subscribe through the
``ProviderManager`` and read ``Snapshot`` objects; they never fetch in
``render()``. See docs/providers.md.
"""

from pixelhub.providers.base import (
    Provider,
    ProviderKey,
    SimulatedSource,
    get_json,
)
from pixelhub.providers.manager import (
    Clock,
    FetchTimeoutError,
    ProviderClosedError,
    ProviderManager,
    ProviderState,
    ProviderStatus,
    Subscription,
    SystemClock,
    backoff_delay,
    describe_error,
    parse_retry_after,
)
from pixelhub.providers.netguard import USER_AGENT
from pixelhub.providers.push import PushProvider, PushSink
from pixelhub.providers.replay import Replay
from pixelhub.providers.snapshot import SIMULATED, Snapshot

__all__ = [
    "SIMULATED",
    "USER_AGENT",
    "Clock",
    "FetchTimeoutError",
    "Provider",
    "ProviderClosedError",
    "ProviderKey",
    "ProviderManager",
    "ProviderState",
    "ProviderStatus",
    "PushProvider",
    "PushSink",
    "Replay",
    "SimulatedSource",
    "Snapshot",
    "Subscription",
    "SystemClock",
    "backoff_delay",
    "describe_error",
    "get_json",
    "parse_retry_after",
]
