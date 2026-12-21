"""SSRF guard for user-supplied URLs (custom JSON sources and the like).

Policy, per source:

* Only ``http`` and ``https`` URLs with a host are accepted.
* The host is resolved once per request and **every** resolved address must be
  public (``ipaddress`` ``is_global`` and not multicast). IPv4-mapped, NAT64,
  6to4 and Teredo IPv6 addresses are judged by the IPv4 address they embed.
* ``allow_private=True`` is an explicit per-source opt-in for LAN devices
  (e.g. a local dump1090): it admits loopback, private, link-local, CGNAT and
  unique-local addresses. Multicast, unspecified, limited-broadcast and cloud
  metadata addresses stay blocked regardless.
* DNS rebinding: ``GuardedTransport`` connects to the address it validated (the
  request URL is rewritten to the IP; ``Host`` and TLS SNI/certificate checks
  still use the original hostname), so there is no second lookup an attacker
  could answer differently.
* Redirects are followed by the client, but each hop goes through the transport
  and is validated again; ``guarded_client`` caps the number of hops.
* ``fetch_json`` checks the content type and reads the body with a byte cap
  (applied to the decoded body, so compression bombs are cut off too).

Limits: the connection pool is keyed by IP, so two hostnames on one validated
address may share a keep-alive connection; there is no Happy-Eyeballs racing
(addresses are tried in resolver order on connect errors); IPv6 zone ids are
rejected; HTTP proxies are bypassed (``trust_env=False``), as a proxy would
resolve names itself and defeat pinning.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import socket
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx

from pixelhub import __version__

USER_AGENT = f"PixelHub/{__version__}"
"""Generic, descriptive and free of personal data."""

DEFAULT_MAX_BYTES = 1_000_000
DEFAULT_MAX_REDIRECTS = 3
JSON_CONTENT_TYPES = ("application/json",)

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[Sequence[str]]]
"""``(host, port) -> addresses``; injectable so tests need no DNS."""

_ALWAYS_BLOCKED = frozenset(
    ipaddress.ip_address(a)
    for a in ("169.254.169.254", "169.254.170.2", "255.255.255.255", "fd00:ec2::254")
)
"""Cloud metadata endpoints and limited broadcast: never legitimate targets."""

_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


class BlockedURLError(Exception):
    """The URL, or an address it resolves to, is not allowed by the policy."""


class ResponseTooLargeError(Exception):
    """The response body exceeded the byte cap."""


class UnexpectedContentTypeError(Exception):
    """The response is not of an accepted content type."""


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip in _NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return ip.teredo[1]
    return None


def blocked_reason(ip: IPAddress, *, allow_private: bool = False) -> str | None:
    """Why ``ip`` may not be contacted under this policy, or None if it may."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.scope_id is not None:
            return "scoped IPv6 addresses are not supported"
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            reason = blocked_reason(embedded, allow_private=allow_private)
            if reason is not None or ip.ipv4_mapped is not None or ip in _NAT64:
                return reason
    if ip in _ALWAYS_BLOCKED or ip.is_multicast or ip.is_unspecified:
        return f"{ip} is never allowed"
    if not ip.is_global and not allow_private:
        return f"{ip} is not a public address (the source must opt in to private addresses)"
    return None


def is_ip_allowed(ip: IPAddress | str, *, allow_private: bool = False) -> bool:
    address = ipaddress.ip_address(ip) if isinstance(ip, str) else ip
    return blocked_reason(address, allow_private=allow_private) is None


async def system_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _parse_ip(text: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


async def resolve_safe(
    url: httpx.URL | str, *, allow_private: bool = False, resolver: Resolver = system_resolver
) -> list[IPAddress]:
    """Validate ``url`` and return the addresses it may be fetched from.

    Raises ``BlockedURLError`` for a bad scheme, a missing host, a failed lookup,
    or if *any* resolved address is disallowed (mixed answers are refused).
    """
    url = httpx.URL(url)
    if url.scheme not in ("http", "https"):
        raise BlockedURLError(f"scheme {url.scheme!r} is not allowed (use http or https)")
    host = url.host
    if not host:
        raise BlockedURLError("URL has no host")
    literal = _parse_ip(host)
    if literal is not None:
        addresses = [literal]
    else:
        port = url.port or (443 if url.scheme == "https" else 80)
        try:
            resolved = await resolver(host, port)
        except OSError as exc:
            raise BlockedURLError(f"cannot resolve {host}: {exc}") from exc
        parsed = [_parse_ip(a) for a in resolved]
        addresses = [a for a in parsed if a is not None]
        if not addresses or len(addresses) != len(parsed):
            raise BlockedURLError(f"{host} did not resolve to usable addresses")
    for address in addresses:
        reason = blocked_reason(address, allow_private=allow_private)
        if reason is not None:
            raise BlockedURLError(f"{host}: {reason}")
    return addresses


class GuardedTransport(httpx.AsyncBaseTransport):
    """Validates every request (including each redirect hop) and pins the address.

    ``inner`` is the transport that actually connects; tests pass an
    ``httpx.MockTransport`` and see the pinned request.
    """

    def __init__(
        self,
        *,
        allow_private: bool = False,
        resolver: Resolver = system_resolver,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.allow_private = allow_private
        self._resolver = resolver
        self._inner = inner or httpx.AsyncHTTPTransport(retries=0)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        addresses = await resolve_safe(
            url, allow_private=self.allow_private, resolver=self._resolver
        )
        extensions = dict(request.extensions)
        if url.scheme == "https":
            extensions["sni_hostname"] = url.host  # certificate is checked against the name
        *others, last = addresses  # resolve_safe never returns an empty list
        for address in others:
            with contextlib.suppress(httpx.ConnectError):
                return await self._send_to(request, address, extensions)
        return await self._send_to(request, last, extensions)

    async def _send_to(
        self, request: httpx.Request, address: IPAddress, extensions: dict[str, Any]
    ) -> httpx.Response:
        pinned = httpx.Request(
            request.method,
            request.url.copy_with(host=str(address)),
            headers=request.headers,  # keeps the original Host header
            stream=request.stream,
            extensions=extensions,
        )
        return await self._inner.handle_async_request(pinned)

    async def aclose(self) -> None:
        await self._inner.aclose()


def guarded_client(
    *,
    allow_private: bool = False,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    timeout: float = 10.0,
    resolver: Resolver = system_resolver,
    inner: httpx.AsyncBaseTransport | None = None,
    user_agent: str = USER_AGENT,
) -> httpx.AsyncClient:
    """An HTTP client for user-supplied URLs; one per source policy. Close it when done."""
    return httpx.AsyncClient(
        transport=GuardedTransport(allow_private=allow_private, resolver=resolver, inner=inner),
        follow_redirects=True,
        max_redirects=max_redirects,
        timeout=httpx.Timeout(timeout, connect=min(timeout, 5.0)),
        headers={"User-Agent": user_agent},
        trust_env=False,
    )


async def read_limited(response: httpx.Response, max_bytes: int) -> bytes:
    """Read a streamed response body, refusing more than ``max_bytes`` (decoded)."""
    declared = response.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        raise ResponseTooLargeError(f"response is {declared} bytes, limit is {max_bytes}")
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > max_bytes:
            raise ResponseTooLargeError(f"response exceeds {max_bytes} bytes")
    return bytes(body)


def check_content_type(response: httpx.Response, accepted: Sequence[str]) -> None:
    """Accept listed media types and any ``+json`` suffix type."""
    media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media not in accepted and not media.endswith("+json"):
        raise UnexpectedContentTypeError(f"unexpected content type {media or 'none'!r}")


async def fetch_json(
    client: httpx.AsyncClient,
    url: httpx.URL | str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    content_types: Sequence[str] = JSON_CONTENT_TYPES,
) -> Any:  # noqa: ANN401 - arbitrary JSON; callers validate it with a Pydantic model
    """GET ``url`` with ``client`` (use ``guarded_client``) and return the parsed JSON."""
    async with client.stream("GET", url, headers={"Accept": "application/json"}) as response:
        response.raise_for_status()
        check_content_type(response, content_types)
        body = await read_limited(response, max_bytes)
    return json.loads(body)
