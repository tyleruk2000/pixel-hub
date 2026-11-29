"""Finding PixelHub servers on the LAN by mDNS (``_pixelhub._tcp``), if the optional
``zeroconf`` package is installed (``pip install pixelhub-sim-bridge[mdns]``) and the
server has discovery switched on (Settings → Network). Otherwise the owner types
the address."""

from __future__ import annotations

import importlib.util
import time

SERVICE_TYPE = "_pixelhub._tcp.local."


def available() -> bool:
    return importlib.util.find_spec("zeroconf") is not None


def discover(timeout: float = 3.0) -> list[str]:
    """Server base URLs answering within ``timeout`` seconds (empty without zeroconf)."""
    if not available():
        return []
    from zeroconf import ServiceBrowser, ServiceListener, Zeroconf  # noqa: PLC0415

    found: dict[str, str] = {}

    class Listener(ServiceListener):  # type: ignore[misc]
        def add_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            info = zc.get_service_info(type_, name, timeout=1500)
            if info is None or not info.parsed_addresses():
                return
            props = {k.decode(): (v or b"").decode() for k, v in info.properties.items()}
            scheme = "https" if props.get("tls") == "1" else "http"
            found[name] = f"{scheme}://{info.parsed_addresses()[0]}:{info.port}"

        def update_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            self.add_service(zc, type_, name)

        def remove_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            del zc, type_
            found.pop(name, None)

    zc = Zeroconf()
    try:
        ServiceBrowser(zc, SERVICE_TYPE, Listener())
        time.sleep(timeout)
    finally:
        zc.close()
    return sorted(set(found.values()))
