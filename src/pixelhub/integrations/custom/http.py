"""Custom HTTP JSON sources: GET a user-supplied URL through the SSRF guard.

Public addresses only unless the source opts in to private ones ("this is on my
LAN"). GET only, no request body, at most ``MAX_BYTES`` of JSON, at most three
redirects (each one checked again), header values optionally read from stored
credentials. Secret header values are not part of the provider key, so they
never appear in status output.
"""

from __future__ import annotations

import hashlib
from collections.abc import Hashable, Mapping
from datetime import timedelta
from typing import TYPE_CHECKING

import httpx

from pixelhub.integrations.simulated import SimulatedNumber
from pixelhub.providers import Provider
from pixelhub.providers.netguard import Resolver, fetch_json, guarded_client, system_resolver
from pixelhub.sdk.sources import CUSTOM_HTTP

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import JsonValue

    from pixelhub.integrations.settings import HttpSource

MAX_BYTES = 256_000


def source_label(url: str) -> str:
    """The host, for the status line (never the path, query or any userinfo)."""
    return httpx.URL(url).host[:60] or "custom"


def url_digest(url: str) -> str:
    """Stands in for the URL in provider keys (shown in the UI): a query may hold a key."""
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def resolve_headers(source: HttpSource, secret: Callable[[str], str | None]) -> dict[str, str]:
    """Header name -> value; a header whose credential is missing is left out."""
    headers: dict[str, str] = {}
    for header in source.headers:
        if header.secret is not None:
            value = secret(header.secret)
            if value is None:
                continue
            headers[header.name] = f"{header.prefix}{value}"
        else:
            headers[header.name] = header.value
    return headers


class HttpJson(Provider["JsonValue"]):
    id = CUSTOM_HTTP
    backoff_base = timedelta(seconds=30)
    backoff_max = timedelta(minutes=30)

    def __init__(
        self,
        source: HttpSource,
        headers: Mapping[str, str],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = system_resolver,
    ) -> None:
        self.source_id = source.id
        self.url = source.url
        self.allow_private = source.allow_private
        self.headers = dict(headers)
        self.refresh_interval = timedelta(seconds=source.interval_s)
        self.stale_after = self.refresh_interval * 3
        self.source = source_label(source.url)
        self._transport = transport
        self._resolver = resolver

    @property
    def params(self) -> tuple[Hashable, ...]:
        digest = hashlib.sha256(repr(sorted(self.headers.items())).encode()).hexdigest()[:12]
        return (
            self.source_id,
            url_digest(self.url),
            self.allow_private,
            int(self.refresh_interval.total_seconds()),
            digest,
        )

    async def fetch(self, client: httpx.AsyncClient) -> JsonValue:
        del client  # user-supplied URLs never use the shared provider client
        async with guarded_client(
            allow_private=self.allow_private, inner=self._transport, resolver=self._resolver
        ) as guarded:
            guarded.headers.update(self.headers)
            value: JsonValue = await fetch_json(guarded, self.url, max_bytes=MAX_BYTES)
        return value

    def simulated(self) -> SimulatedNumber:
        return SimulatedNumber(f"custom:{self.source_id}")
