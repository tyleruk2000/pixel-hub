"""Optional HTTPS: certificate generation (names, validity, chain), import validation,
renewal on a fake clock, the API (auth, the key never returned) and a real TLS
handshake against the listener serving the app."""

from __future__ import annotations

import asyncio
import socket
import ssl
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from pixelhub.core.https import HttpsService
from pixelhub.net import tls
from pixelhub.net.listener import TlsListener
from pixelhub.net.settings import TlsSettings
from tests.apiclient import hub_of, running, wait_for

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig
    from pixelhub.store import Store

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
NAMES = (["pixelhub", "pixelhub.local", "localhost"], ["127.0.0.1", "::1", "192.168.1.20"])


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class MemoryStore:
    """What HttpsService needs of the store (settings writes only)."""

    def __init__(self) -> None:
        self.settings: dict[str, object] = {}

    def put_setting(self, key: str, value: object) -> bool:
        self.settings[key] = value
        return True


def service(tmp_path: Path, clock: Callable[[], datetime], **settings: Any) -> HttpsService:
    store = cast("Store", MemoryStore())
    https = HttpsService(store, tmp_path, clock, TlsSettings(**settings), lambda: "display.lan")
    https.wanted_names = lambda: (  # type: ignore[method-assign]
        [*NAMES[0], "display.lan"],
        list(NAMES[1]),
    )
    return https


def test_generated_certificate_names_validity_and_chain(tmp_path: Path) -> None:
    https = service(tmp_path, lambda: NOW)
    assert https.ensure_generated() is True
    ca = x509.load_pem_x509_certificate((tmp_path / "tls" / "ca.crt").read_bytes())
    leaf = x509.load_pem_x509_certificate((tmp_path / "tls" / "server.crt").read_bytes())
    leaf.verify_directly_issued_by(ca)
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert set(san.get_values_for_type(x509.DNSName)) == {
        "pixelhub",
        "pixelhub.local",
        "localhost",
        "display.lan",
    }
    assert {str(i) for i in san.get_values_for_type(x509.IPAddress)} == set(NAMES[1])
    assert leaf.not_valid_after_utc - NOW < timedelta(days=398)
    constraints = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert constraints.ca is True
    assert ca.extensions.get_extension_for_class(x509.NameConstraints).critical
    for name in ("ca.key", "server.key"):
        assert ((tmp_path / "tls" / name).stat().st_mode & 0o777) == 0o600
    assert ((tmp_path / "tls").stat().st_mode & 0o777) == 0o700
    status = https.status()
    assert status.ca is not None
    assert status.ca.fingerprint_sha256.count(":") == 31
    assert "PRIVATE" not in status.model_dump_json()


def test_the_ca_only_vouches_for_local_names() -> None:
    ca, _ = tls.generate_ca(NOW, "pixelhub", ["display.lan"])
    assert tls.ca_permits(ca, ["pixelhub.local", "10.1.2.3", "fd00::1", "display.lan"]) == []
    assert tls.ca_permits(ca, ["www.example.com", "8.8.8.8"]) == ["www.example.com", "8.8.8.8"]


def test_renewal_and_reissue_when_names_change(tmp_path: Path) -> None:
    clock = Clock()
    https = service(tmp_path, clock)
    assert https.ensure_generated() is True
    assert https.ensure_generated() is False  # nothing to do
    first = (tmp_path / "tls" / "server.crt").read_bytes()
    clock.now = NOW + timedelta(days=360)  # 37 days left: still fine
    assert https.ensure_generated() is False
    clock.now = NOW + timedelta(days=370)  # under 30 days left: renewed
    assert https.ensure_generated() is True
    assert (tmp_path / "tls" / "server.crt").read_bytes() != first
    https.wanted_names = lambda: (NAMES[0], ["127.0.0.1", "192.168.1.99"])  # type: ignore[method-assign]
    assert https.ensure_generated() is True  # a new LAN address
    leaf = tls.inspect((tmp_path / "tls" / "server.crt").read_bytes())
    assert "192.168.1.99" in leaf.ip_addresses
    ca_before = (tmp_path / "tls" / "ca.crt").read_bytes()
    assert https.ensure_generated() is False
    assert (tmp_path / "tls" / "ca.crt").read_bytes() == ca_before  # the CA is kept


def _leaf(names: list[str], now: datetime) -> tuple[str, str]:
    ca, ca_key = tls.generate_ca(now, "pixelhub")
    cert, key = tls.issue_server(ca, ca_key, names, [], now)
    return (cert + ca).decode(), key.decode()


def test_import_validation() -> None:
    chain, key = _leaf(["pixelhub.local"], NOW)
    info, warnings = tls.validate_import(chain.encode(), key.encode(), NOW, ["pixelhub.local"])
    assert info.dns_names == ("pixelhub.local",)
    assert warnings == []
    _, warnings = tls.validate_import(chain.encode(), key.encode(), NOW, ["other.lan"])
    assert warnings == ["The certificate does not name other.lan; browsers will warn there"]

    _, other_key = _leaf(["pixelhub.local"], NOW)
    expired, expired_key = _leaf(["pixelhub.local"], NOW - timedelta(days=500))
    future, future_key = _leaf(["pixelhub.local"], NOW + timedelta(days=30))
    private = serialization.load_pem_private_key(key.encode(), password=None)
    encrypted = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"secret"),
    )
    cases = [
        (b"not a certificate", key.encode(), "not PEM"),
        (chain.encode(), b"not a key", "not PEM"),
        (chain.encode(), other_key.encode(), "does not belong"),
        (expired.encode(), expired_key.encode(), "expired"),
        (future.encode(), future_key.encode(), "not valid before"),
        (chain.encode(), encrypted, "encrypted"),
    ]
    for cert_pem, key_pem, message in cases:
        with pytest.raises(tls.CertificateError, match=message):
            tls.validate_import(cert_pem, key_pem, NOW, [])


def test_https_api_needs_a_session(make_boot: Callable[..., BootConfig]) -> None:
    with running(make_boot(), logged_in=False) as client:
        for path in ("/api/settings/https", "/api/settings/https/ca.crt", "/api/settings/network"):
            assert client.get(path).status_code == 401
        assert client.post("/api/settings/https/regenerate", json={}).status_code == 401


def test_import_through_the_api_never_returns_the_key(
    make_boot: Callable[..., BootConfig],
) -> None:
    now = datetime.fromisoformat("2026-11-28T21:47:38+00:00")
    chain, key = _leaf(["pixelhub.local"], now)
    with running(make_boot()) as client:
        bad = client.post(
            "/api/settings/https/import", json={"certificate": chain, "private_key": "junk"}
        )
        assert bad.status_code == 422
        response = client.post(
            "/api/settings/https/import", json={"certificate": chain, "private_key": key}
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"]["imported"]["dns_names"] == ["pixelhub.local"]
        for path in ("/api/settings/https", "/api/settings/backup"):
            text = client.get(path).text
            assert "PRIVATE KEY" not in text
            assert key.splitlines()[1] not in text
        json_type = {"Content-Type": "application/json"}
        assert client.delete("/api/settings/https/import", headers=json_type).status_code == 204
        assert client.delete("/api/settings/https/import", headers=json_type).status_code == 404


def test_enable_https_and_handshake_with_the_ca(make_boot: Callable[..., BootConfig]) -> None:
    """The listener as ``pixelhub run`` registers it, serving the real app over TLS."""
    port = free_port()
    with running(make_boot()) as client:
        hub = hub_of(client)
        hub.https.listener = TlsListener(client.app, "127.0.0.1", {"log_level": "warning"})
        status = client.put(
            "/api/settings/https", json={"enabled": True, "port": port, "mode": "generated"}
        ).json()
        assert status["state"] == "serving", status
        ca = client.get("/api/settings/https/ca.crt")
        assert ca.headers["content-type"] == "application/x-x509-ca-cert"
        assert ca.text.startswith("-----BEGIN CERTIFICATE-----")
        renewed = client.post("/api/settings/https/regenerate", json={"new_ca": False})
        assert renewed.json()["state"] == "serving"
        assert client.get("/api/settings/https/ca.crt").content == ca.content
        context = ssl.create_default_context(cadata=ca.text)
        response = httpx.get(f"https://localhost:{port}/api/health", verify=context, timeout=5)
        assert response.status_code == 200
        assert response.json()["status"] in {"ok", "degraded"}
        untrusted = ssl.create_default_context()
        with pytest.raises(httpx.ConnectError):
            httpx.get(f"https://localhost:{port}/api/health", verify=untrusted, timeout=5)
        # Off again: the port closes, HTTP carries on.
        client.put("/api/settings/https", json={"enabled": False, "port": port})
        wait_for(lambda: _closed(port))
        assert client.get("/api/health").status_code == 200


def _closed(port: int) -> bool:
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) != 0


async def test_listener_reloads_a_renewed_certificate(tmp_path: Path) -> None:
    clock = Clock()
    https = service(tmp_path, clock, enabled=True, port=free_port())

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        del receive
        assert scope["type"] == "http"
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    https.listener = TlsListener(app, "127.0.0.1", {"log_level": "warning"})
    await https.apply()
    assert https.status().state == "serving"
    first = await asyncio.to_thread(_served_fingerprint, https.settings.port)
    clock.now = NOW + timedelta(days=380)
    assert await https.renew() is True
    second = await asyncio.to_thread(_served_fingerprint, https.settings.port)
    assert first != second
    await https.stop()
    assert https.status().state == "not_running"


def _served_fingerprint(port: int) -> str:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with (
        socket.create_connection(("127.0.0.1", port), timeout=5) as raw,
        context.wrap_socket(raw) as conn,
    ):
        der = conn.getpeercert(binary_form=True)
    assert der is not None
    return tls.fingerprint(der)
