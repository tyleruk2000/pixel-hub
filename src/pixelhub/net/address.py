"""The address other machines reach PixelHub at, for the setup screen, help texts and mDNS.

The owner's "Public address" setting wins. Otherwise: an explicit bind address; the
LAN address the default route uses (no packet is sent); or, inside a container, no
guess at all: its bridge address (often 172.17.x.x) is unreachable from the LAN and the
published port may differ, so callers show "this device's address" guidance instead.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

WILDCARD_HOSTS = frozenset({"", "0.0.0.0", "::", "[::]"})  # noqa: S104 - compared, not bound
CONTAINER_CGROUP = re.compile(r"docker|kubepods|containerd|libpod|lxc")
Source = Literal["setting", "bind", "detected", "local", "container"]


@dataclass(frozen=True, slots=True)
class PublicAddress:
    url: str | None
    """``http://host:port``, or None when it cannot be known (in a container)."""
    source: Source
    container: bool

    @property
    def host_port(self) -> str | None:
        """``host:port`` without the scheme (the setup screen's line), if known."""
        return self.url.split("://", 1)[1] if self.url else None


def in_container(root: Path = Path("/"), environ: dict[str, str] | None = None) -> bool:
    """Docker, Podman, Kubernetes or LXC, by their usual marks (best effort)."""
    env = os.environ if environ is None else environ
    if env.get("container") or (root / ".dockerenv").exists():
        return True
    if (root / "run" / ".containerenv").exists():
        return True
    try:
        cgroup = (root / "proc" / "1" / "cgroup").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(CONTAINER_CGROUP.search(cgroup))


def _url(scheme: str, host: str, port: int) -> str:
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)  # noqa: PLR2004
    return f"{scheme}://{host}" if default else f"{scheme}://{host}:{port}"


def _loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def resolve(
    setting: str,
    bind_host: str,
    port: int,
    *,
    lan_address: str | None,
    container: bool,
) -> PublicAddress:
    """Pick the public address from the setting, the bind address and what was detected."""
    if setting:
        return PublicAddress(setting, "setting", container)
    if bind_host not in WILDCARD_HOSTS:
        source: Source = "local" if _loopback(bind_host) else "bind"
        return PublicAddress(_url("http", bind_host.strip("[]"), port), source, container)
    if container:
        return PublicAddress(None, "container", container)
    if lan_address is not None:
        return PublicAddress(_url("http", lan_address, port), "detected", container)
    return PublicAddress(_url("http", "127.0.0.1", port), "local", container)
