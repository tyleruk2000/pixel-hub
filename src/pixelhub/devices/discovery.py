"""mDNS / DNS-SD advertisement of ``_pixelhub._tcp`` (docs/display-protocol.md §11).

Optional: it needs the ``zeroconf`` package (``pip install 'pixelhub[mdns]'``),
which costs about 12 MB of memory once imported, so it is off by default and
switched on in the web UI. Without the package the setting reports
"not installed" and devices use the URL typed into their portal.
"""

from __future__ import annotations

import importlib
import importlib.util
import ipaddress
import logging
import socket
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.devices.protocol import BASE_PATH, PROTOCOL_VERSION

log = logging.getLogger(__name__)

SERVICE_TYPE = "_pixelhub._tcp.local."
MODULE = "zeroconf"


class DiscoverySettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mdns: bool = Field(default=False, description="Advertise _pixelhub._tcp on the local network")


DiscoveryState = Literal["off", "not_installed", "advertising", "error"]


class DiscoveryStatus(BaseModel):
    state: DiscoveryState
    message: str | None = None
    service: str | None = None


def available() -> bool:
    return importlib.util.find_spec(MODULE) is not None


def txt_records(server_id: str, *, tls: bool = False, url: str | None = None) -> dict[str, str]:
    records = {
        "txtvers": "1",
        "pv": str(PROTOCOL_VERSION),
        "path": BASE_PATH,
        "id": server_id,
        "tls": "1" if tls else "0",
    }
    if url:
        records["url"] = url  # the owner's public address, for people (devices use HTTP)
    return records


@dataclass
class Advertiser:
    """Registers one service while enabled; every failure is reported, never raised."""

    port: int
    server_id: str
    address: str | None
    url: str | None = None
    """The public address (Settings -> Network), advertised as TXT ``url``."""
    hostname: str = socket.gethostname().split(".")[0] or "pixelhub"
    _zeroconf: Any = None
    _info: Any = None
    status: DiscoveryStatus = field(default_factory=lambda: DiscoveryStatus(state="off"))

    @property
    def instance(self) -> str:
        return f"PixelHub on {self.hostname}.{SERVICE_TYPE}"

    async def readvertise(self, url: str | None) -> None:
        """A new public address: advertise it (re-registers if running)."""
        if url == self.url:
            return
        self.url = url
        if self._zeroconf is not None:
            await self.stop()
            await self._start()

    async def apply(self, settings: DiscoverySettings) -> DiscoveryStatus:
        if not settings.mdns:
            await self.stop()
            self.status = DiscoveryStatus(state="off")
        elif self._zeroconf is None:
            await self._start()
        return self.status

    async def _start(self) -> None:
        if not available():
            self.status = DiscoveryStatus(
                state="not_installed",
                message="Install the optional mdns extra: pip install 'pixelhub[mdns]'",
            )
            return
        if self.address is None or ipaddress.ip_address(self.address).is_loopback:
            self.status = DiscoveryStatus(
                state="error",
                message="PixelHub listens on this machine only; devices cannot reach it",
            )
            return
        try:
            module = importlib.import_module(f"{MODULE}.asyncio")
            zeroconf = importlib.import_module(MODULE)
            info = zeroconf.ServiceInfo(
                SERVICE_TYPE,
                self.instance,
                addresses=[socket.inet_aton(self.address)],
                port=self.port,
                properties=txt_records(self.server_id, url=self.url),
                server=f"{self.hostname}.local.",
            )
            instance = module.AsyncZeroconf()
            await instance.async_register_service(info)
        except Exception as exc:  # noqa: BLE001 - a broken network must not stop the server
            log.warning("mDNS advertisement failed: %s", exc)
            self.status = DiscoveryStatus(state="error", message=str(exc)[:200])
            return
        self._zeroconf, self._info = instance, info
        self.status = DiscoveryStatus(state="advertising", service=self.instance)
        log.info("advertising %s on %s:%d", self.instance, self.address, self.port)

    async def stop(self) -> None:
        instance, info = self._zeroconf, self._info
        self._zeroconf = self._info = None
        if instance is None:
            return
        try:
            await instance.async_unregister_service(info)
            await instance.async_close()
        except Exception as exc:  # noqa: BLE001
            log.warning("mDNS shutdown failed: %s", exc)
