from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import httpx
import pytest

from pixelhub.providers.netguard import (
    USER_AGENT,
    BlockedURLError,
    ResponseTooLargeError,
    UnexpectedContentTypeError,
    fetch_json,
    guarded_client,
    is_ip_allowed,
    resolve_safe,
    system_resolver,
)

PUBLIC = "93.184.215.14"
PUBLIC_V6 = "2606:4700:4700::1111"


class FakeDNS:
    """Answers from a table; a list of answers per host is served in turn (rebinding)."""

    def __init__(self, table: dict[str, list[Sequence[str]]]) -> None:
        self.table = table
        self.lookups: list[str] = []

    async def __call__(self, host: str, _port: int) -> Sequence[str]:
        self.lookups.append(host)
        answers = self.table.get(host)
        if not answers:
            raise OSError("no such host")
        return answers.pop(0) if len(answers) > 1 else answers[0]


class Recorder:
    def __init__(self, respond: httpx.Response | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.respond = respond or httpx.Response(200, json={"ok": True})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",  # noqa: S104 - it is the thing under test
        "224.0.0.251",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fc00::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "64:ff9b::7f00:1",
        "2002:7f00:1::",
    ],
)
def test_non_public_addresses_are_blocked_by_default(address: str) -> None:
    assert not is_ip_allowed(address)


@pytest.mark.parametrize("address", [PUBLIC, "1.1.1.1", PUBLIC_V6, f"::ffff:{PUBLIC}"])
def test_public_addresses_are_allowed(address: str) -> None:
    assert is_ip_allowed(address)


@pytest.mark.parametrize(
    ("address", "allowed"),
    [
        ("127.0.0.1", True),
        ("192.168.1.10", True),
        ("fe80::1", True),
        ("fd12:3456::1", True),
        ("::ffff:192.168.1.10", True),
        ("169.254.169.254", False),
        ("fd00:ec2::254", False),
        ("224.0.0.251", False),
        ("0.0.0.0", False),  # noqa: S104
        ("255.255.255.255", False),
    ],
)
def test_allow_private_opt_in_still_blocks_metadata_multicast_unspecified(
    address: str, allowed: bool
) -> None:
    assert is_ip_allowed(address, allow_private=True) is allowed


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://example.com/data.json", "scheme 'ftp'"),
        ("file:///etc/passwd", "scheme 'file'"),
        ("gopher://example.com/", "scheme 'gopher'"),
        ("http:///nohost", "no host"),
        ("http://127.0.0.1:8080/", "not a public address"),
        ("http://[::1]/", "not a public address"),
        ("http://internal.test/", "not a public address"),
        ("http://mixed.test/", "not a public address"),
        ("http://missing.test/", "cannot resolve"),
        ("http://garbage.test/", "usable addresses"),
    ],
)
async def test_resolve_safe_rejects(url: str, message: str) -> None:
    dns = FakeDNS(
        {
            "internal.test": [["10.0.0.5"]],
            "mixed.test": [[PUBLIC, "192.168.0.2"]],  # any bad answer rejects the host
            "garbage.test": [["not-an-ip"]],
        }
    )
    with pytest.raises(BlockedURLError, match=message):
        await resolve_safe(url, resolver=dns)


async def test_resolve_safe_skips_dns_for_literals_and_honours_opt_in() -> None:
    dns = FakeDNS({"lan.test": [["192.168.1.20"]]})
    assert [str(a) for a in await resolve_safe(f"https://{PUBLIC}/", resolver=dns)] == [PUBLIC]
    assert dns.lookups == []
    addresses = await resolve_safe(
        "http://lan.test:8080/data/aircraft.json", resolver=dns, allow_private=True
    )
    assert [str(a) for a in addresses] == ["192.168.1.20"]


async def test_system_resolver_blocks_localhost() -> None:
    with pytest.raises(BlockedURLError):
        await resolve_safe("http://localhost/", resolver=system_resolver)


async def test_request_is_pinned_to_the_validated_address() -> None:
    dns = FakeDNS({"api.example.test": [[PUBLIC_V6, PUBLIC]]})
    upstream = Recorder()
    async with guarded_client(resolver=dns, inner=httpx.MockTransport(upstream)) as client:
        response = await client.get("https://api.example.test/v1/data?x=1")
    assert response.status_code == 200
    assert str(response.request.url) == "https://api.example.test/v1/data?x=1"
    sent = upstream.requests[0]
    assert sent.url.host == PUBLIC_V6  # connects to the IP it checked...
    assert sent.url.path == "/v1/data"
    assert sent.url.params["x"] == "1"
    assert sent.headers["host"] == "api.example.test"  # ...but speaks to the name
    assert sent.extensions["sni_hostname"] == "api.example.test"  # TLS verifies the name
    assert sent.headers["user-agent"] == USER_AGENT
    assert dns.lookups == ["api.example.test"]


async def test_connect_failure_falls_back_to_next_validated_address() -> None:
    dns = FakeDNS({"api.example.test": [[PUBLIC_V6, PUBLIC]]})
    tried: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        tried.append(request.url.host)
        if request.url.host == PUBLIC_V6:
            raise httpx.ConnectError("no route", request=request)
        return httpx.Response(204)

    async with guarded_client(resolver=dns, inner=httpx.MockTransport(handler)) as client:
        response = await client.get("http://api.example.test/")
    assert response.status_code == 204
    assert tried == [PUBLIC_V6, PUBLIC]


async def test_dns_rebinding_is_caught_on_every_request() -> None:
    # First answer is public, the next is private: an attacker flipping their record.
    dns = FakeDNS({"rebind.test": [[PUBLIC], ["127.0.0.1"]]})
    upstream = Recorder()
    async with guarded_client(resolver=dns, inner=httpx.MockTransport(upstream)) as client:
        await client.get("http://rebind.test/")
        with pytest.raises(BlockedURLError, match=r"127\.0\.0\.1"):
            await client.get("http://rebind.test/")
    # One lookup per request, and the connection went to the address that was checked:
    # nothing resolves the name again between validation and connect.
    assert dns.lookups == ["rebind.test", "rebind.test"]
    assert [r.url.host for r in upstream.requests] == [PUBLIC]


async def test_redirect_to_private_address_is_blocked() -> None:
    dns = FakeDNS({"public.test": [[PUBLIC]], "internal.test": [["10.0.0.5"]]})

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://internal.test/admin"})

    async with guarded_client(resolver=dns, inner=httpx.MockTransport(handler)) as client:
        with pytest.raises(BlockedURLError, match=r"internal\.test"):
            await client.get("http://public.test/")


async def test_redirect_to_ip_literal_and_bad_scheme_are_blocked() -> None:
    dns = FakeDNS({"public.test": [[PUBLIC]]})
    targets = iter(["http://169.254.169.254/latest/meta-data", "file:///etc/passwd"])

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"Location": next(targets)})

    async with guarded_client(resolver=dns, inner=httpx.MockTransport(handler)) as client:
        with pytest.raises(BlockedURLError, match="never allowed"):
            await client.get("http://public.test/")
        with pytest.raises(BlockedURLError, match="scheme 'file'"):
            await client.get("http://public.test/")


async def test_relative_redirect_keeps_the_hostname_and_hops_are_capped() -> None:
    dns = FakeDNS({"public.test": [[PUBLIC]]})
    upstream: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        upstream.append(request)
        return httpx.Response(302, headers={"Location": f"/hop{len(upstream)}"})

    async with guarded_client(
        resolver=dns, inner=httpx.MockTransport(handler), max_redirects=2
    ) as client:
        with pytest.raises(httpx.TooManyRedirects):
            await client.get("http://public.test/")
    assert len(upstream) == 3
    assert {r.headers["host"] for r in upstream} == {"public.test"}
    assert [r.url.path for r in upstream] == ["/", "/hop1", "/hop2"]


async def _chunks(count: int, size: int) -> AsyncIterator[bytes]:
    for _ in range(count):
        yield b" " * size


@pytest.mark.parametrize(
    "response",
    [
        # Declared too large: refused before reading.
        httpx.Response(200, headers={"content-type": "application/json"}, content=b"1" * 2048),
        # Streamed without Content-Length: cut off while reading.
        httpx.Response(200, headers={"content-type": "application/json"}, content=_chunks(64, 64)),
    ],
)
async def test_oversized_body_is_refused(response: httpx.Response) -> None:
    dns = FakeDNS({"public.test": [[PUBLIC]]})
    async with guarded_client(resolver=dns, inner=httpx.MockTransport(Recorder(response))) as c:
        with pytest.raises(ResponseTooLargeError):
            await fetch_json(c, "http://public.test/", max_bytes=1024)


@pytest.mark.parametrize(
    ("content_type", "ok"),
    [
        ("application/json; charset=utf-8", True),
        ("application/geo+json", True),
        ("text/html", False),
        (None, False),
    ],
)
async def test_fetch_json_checks_content_type(content_type: str | None, ok: bool) -> None:
    headers = {"content-type": content_type} if content_type else {}
    response = httpx.Response(200, headers=headers, content=b'{"aircraft": []}')
    dns = FakeDNS({"public.test": [[PUBLIC]]})
    async with guarded_client(resolver=dns, inner=httpx.MockTransport(Recorder(response))) as c:
        if ok:
            assert await fetch_json(c, "http://public.test/") == {"aircraft": []}
        else:
            with pytest.raises(UnexpectedContentTypeError):
                await fetch_json(c, "http://public.test/")


async def test_fetch_json_raises_for_http_errors() -> None:
    dns = FakeDNS({"public.test": [[PUBLIC]]})
    upstream = Recorder(httpx.Response(404))
    async with guarded_client(resolver=dns, inner=httpx.MockTransport(upstream)) as c:
        with pytest.raises(httpx.HTTPStatusError):
            await fetch_json(c, "http://public.test/")


async def test_lan_device_works_with_explicit_opt_in() -> None:
    dns = FakeDNS({"piaware.local": [["192.168.1.30"]]})
    upstream = Recorder(httpx.Response(200, json={"aircraft": [{"hex": "abc123"}]}))
    transport = httpx.MockTransport(upstream)
    async with guarded_client(resolver=dns, inner=transport) as client:
        with pytest.raises(BlockedURLError):
            await fetch_json(client, "http://piaware.local:8080/data/aircraft.json")
    async with guarded_client(resolver=dns, inner=transport, allow_private=True) as client:
        data = await fetch_json(client, "http://piaware.local:8080/data/aircraft.json")
    assert data == {"aircraft": [{"hex": "abc123"}]}
    assert upstream.requests[0].url.host == "192.168.1.30"
