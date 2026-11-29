"""The ``Provider`` base class and its simulated counterpart."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Generic, Protocol, TypeVar

from pydantic import BaseModel

from pixelhub.providers.netguard import DEFAULT_MAX_BYTES, read_limited
from pixelhub.providers.snapshot import SIMULATED

if TYPE_CHECKING:
    import httpx

T = TypeVar("T")
T_co = TypeVar("T_co", covariant=True)
ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class ProviderKey:
    """Identifies one shared fetch and cache entry: provider id plus its parameters."""

    provider_id: str
    params: tuple[Hashable, ...] = ()

    def __str__(self) -> str:
        if not self.params:
            return self.provider_id
        return f"{self.provider_id}({', '.join(str(p) for p in self.params)})"


class SimulatedSource(Protocol[T_co]):
    """Deterministic offline stand-in for a provider: same output type, no network."""

    def sample(self, now: datetime) -> T_co:
        """The value at ``now``; must depend only on ``now`` (and fixed setup)."""
        ...


class Provider(ABC, Generic[T]):
    """One kind of external data, optionally parameterised (e.g. weather at a place).

    Subclasses set the class attributes below, implement ``fetch`` and
    ``simulated``, and override ``params`` if instances differ. Instances with
    equal ``key`` must be interchangeable: the manager keeps the first one it
    sees and every app with that key shares its fetches and cache entry.
    """

    id: str
    """Stable, unique provider id, e.g. ``"open-meteo"``."""
    refresh_interval: timedelta
    """How often to fetch while subscribed."""
    stale_after: timedelta
    """Age past which a snapshot is stale; at least ``refresh_interval``."""
    timeout: timedelta = timedelta(seconds=10)
    """Upper bound on one ``fetch`` call, including reading the body."""
    min_request_interval: timedelta | None = None
    """Minimum spacing of requests across *all* keys of this provider id."""
    backoff_base: timedelta = timedelta(seconds=5)
    """First retry delay after a failure; doubles per consecutive failure."""
    backoff_max: timedelta = timedelta(minutes=15)
    source: str = "live"
    """Label for live snapshots (e.g. the upstream service name, for attribution)."""

    @property
    def params(self) -> tuple[Hashable, ...]:
        """What distinguishes instances (e.g. rounded latitude/longitude)."""
        return ()

    @property
    def key(self) -> ProviderKey:
        return ProviderKey(self.id, self.params)

    @abstractmethod
    async def fetch(self, client: httpx.AsyncClient) -> T:
        """Fetch, validate and return a fresh value. Any exception is a failed fetch."""

    @abstractmethod
    def simulated(self) -> SimulatedSource[T]:
        """The deterministic source used in simulation mode."""

    def validate_settings(self) -> None:
        """Raise ``ValueError`` for an inconsistent declaration (called on subscribe)."""
        name = type(self).__name__
        if not getattr(self, "id", ""):
            raise ValueError(f"{name} must set a non-empty id")
        for attr in ("refresh_interval", "stale_after", "timeout", "backoff_base", "backoff_max"):
            if getattr(self, attr) <= timedelta(0):
                raise ValueError(f"{name}.{attr} must be positive")
        if self.stale_after < self.refresh_interval:
            raise ValueError(f"{name}.stale_after must be at least refresh_interval")
        if self.min_request_interval is not None and self.min_request_interval <= timedelta(0):
            raise ValueError(f"{name}.min_request_interval must be positive or None")
        if self.source == SIMULATED:
            raise ValueError(f"{name}.source {SIMULATED!r} is reserved")


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    model: type[ModelT],
    *,
    params: Mapping[str, str | int | float] | None = None,
    headers: Mapping[str, str] | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    no_content: ModelT | None = None,
) -> ModelT:
    """GET ``url`` and validate the JSON body with ``model``.

    ``no_content`` is returned for a ``204 No Content`` answer (some APIs use it
    for "valid request, nothing to report"); without it a 204 is a failure.

    Raises ``httpx.HTTPStatusError`` on a 4xx/5xx (the manager reads its
    ``Retry-After``), ``ResponseTooLargeError`` past ``max_bytes``, and
    ``pydantic.ValidationError`` for a payload that does not match ``model``.
    """
    request_headers = {"Accept": "application/json", **(headers or {})}
    async with client.stream("GET", url, params=params, headers=request_headers) as response:
        response.raise_for_status()
        if response.status_code == 204 and no_content is not None:  # noqa: PLR2004
            return no_content
        body = await read_limited(response, max_bytes)
    return model.model_validate_json(body)
