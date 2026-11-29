"""mDNS advertisement: optional, off by default, graceful without zeroconf."""

from __future__ import annotations

import sys
import types
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.devices import discovery
from pixelhub.devices.discovery import Advertiser, DiscoverySettings, txt_records
from tests.apiclient import running

if TYPE_CHECKING:
    from collections.abc import Callable

    from pixelhub.config import BootConfig


class FakeAsyncZeroconf:
    registered: list[Any] = []  # noqa: RUF012 - shared test record

    async def async_register_service(self, info: Any) -> None:
        self.registered.append(info)

    async def async_unregister_service(self, info: Any) -> None:
        self.registered.remove(info)

    async def async_close(self) -> None:
        return None


class FakeServiceInfo:
    def __init__(self, type_: str, name: str, **kwargs: Any) -> None:
        self.type, self.name, self.kwargs = type_, name, kwargs


@pytest.fixture
def fake_zeroconf(monkeypatch: pytest.MonkeyPatch) -> type[FakeAsyncZeroconf]:
    module = types.ModuleType("zeroconf")
    module.ServiceInfo = FakeServiceInfo  # type: ignore[attr-defined]
    sub = types.ModuleType("zeroconf.asyncio")
    sub.AsyncZeroconf = FakeAsyncZeroconf  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "zeroconf", module)
    monkeypatch.setitem(sys.modules, "zeroconf.asyncio", sub)
    monkeypatch.setattr(discovery, "available", lambda: True)
    FakeAsyncZeroconf.registered = []
    return FakeAsyncZeroconf


def test_txt_records() -> None:
    assert txt_records("srv_0011223344556677") == {
        "txtvers": "1",
        "pv": "1",
        "path": "/api/device/v1",
        "id": "srv_0011223344556677",
        "tls": "0",
    }


async def test_advertise_and_withdraw(fake_zeroconf: type[FakeAsyncZeroconf]) -> None:
    advertiser = Advertiser(8080, "srv_0011223344556677", "192.168.1.20", hostname="pi")
    status = await advertiser.apply(DiscoverySettings(mdns=True))
    assert status.state == "advertising"
    info = fake_zeroconf.registered[0]
    assert (info.type, info.name) == (
        "_pixelhub._tcp.local.",
        "PixelHub on pi._pixelhub._tcp.local.",
    )
    assert info.kwargs["port"] == 8080
    assert info.kwargs["properties"]["id"] == "srv_0011223344556677"
    assert (await advertiser.apply(DiscoverySettings(mdns=False))).state == "off"
    assert fake_zeroconf.registered == []


async def test_loopback_and_missing_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery, "available", lambda: False)
    missing = Advertiser(8080, "srv_0011223344556677", "192.168.1.20")
    assert (await missing.apply(DiscoverySettings(mdns=True))).state == "not_installed"
    monkeypatch.setattr(discovery, "available", lambda: True)
    local = Advertiser(8080, "srv_0011223344556677", "127.0.0.1")
    assert (await local.apply(DiscoverySettings(mdns=True))).state == "error"


def test_setting_is_off_by_default_and_applies_live(
    make_boot: Callable[..., BootConfig], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(discovery, "available", lambda: False)
    with running(make_boot()) as client:
        assert client.get("/api/settings/discovery").json() == {
            "mdns": False,
            "status": {"state": "off", "message": None, "service": None},
        }
        on = client.put("/api/settings/discovery", json={"mdns": True}).json()
        assert on["status"]["state"] == "not_installed"
        assert client.get("/api/settings/discovery").json()["mdns"] is True
