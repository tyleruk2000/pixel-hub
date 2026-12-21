"""Host and process figures for the management UI, sampled only when asked for."""

from __future__ import annotations

import ipaddress
import os
import platform
import shutil
import socket
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import psutil
from pydantic import BaseModel

from pixelhub import __version__

if TYPE_CHECKING:
    from pathlib import Path


class NetworkInterface(BaseModel):
    name: str
    up: bool
    addresses: list[str]


class MemoryInfo(BaseModel):
    process_rss: int
    """Bytes resident for PixelHub itself."""
    total: int
    available: int


class DiskInfo(BaseModel):
    path: str
    total: int
    free: int


class SystemInfo(BaseModel):
    version: str
    hostname: str
    platform: str
    python: str
    started_at: datetime
    uptime_s: float
    """Seconds since PixelHub started."""
    host_uptime_s: float
    cpu_percent: float
    """Whole-host CPU use since the previous sample (0 on the first one)."""
    cpu_count: int
    load_average: tuple[float, float, float] | None
    memory: MemoryInfo
    disk: DiskInfo
    """The file system holding the data directory."""
    network: list[NetworkInterface]


class SystemMonitor:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._process = psutil.Process()
        self._started = time.monotonic()
        self._started_at = datetime.now(UTC)
        psutil.cpu_percent(interval=None)  # prime: the next call measures from here

    def snapshot(self) -> SystemInfo:
        """Cheap: a handful of syscalls and /proc reads, no sleeping."""
        memory = psutil.virtual_memory()
        disk = shutil.disk_usage(self._data_dir)
        return SystemInfo(
            version=__version__,
            hostname=socket.gethostname(),
            platform=platform.platform(terse=True),
            python=platform.python_version(),
            started_at=self._started_at,
            uptime_s=round(time.monotonic() - self._started, 1),
            host_uptime_s=round(time.time() - psutil.boot_time(), 1),
            cpu_percent=psutil.cpu_percent(interval=None),
            cpu_count=psutil.cpu_count() or 1,
            load_average=os.getloadavg() if hasattr(os, "getloadavg") else None,
            memory=MemoryInfo(
                process_rss=self._process.memory_info().rss,
                total=memory.total,
                available=memory.available,
            ),
            disk=DiskInfo(path=str(self._data_dir), total=disk.total, free=disk.free),
            network=network_interfaces(),
        )


def network_interfaces() -> list[NetworkInterface]:
    """Interfaces with a routable or link-local address, loopback excluded."""
    stats = psutil.net_if_stats()
    interfaces = []
    for name, addresses in sorted(psutil.net_if_addrs().items()):
        found = []
        for address in addresses:
            if address.family not in (socket.AF_INET, socket.AF_INET6):
                continue
            ip = ipaddress.ip_address(address.address.split("%", 1)[0])
            if not ip.is_loopback:
                found.append(str(ip))
        if found:
            up = stats[name].isup if name in stats else False
            interfaces.append(NetworkInterface(name=name, up=up, addresses=found))
    return interfaces


def primary_address() -> str | None:
    """The address other machines most likely reach this one on (no packet is sent)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # TEST-NET-1: never routed, nothing is transmitted
        address: str = probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()
    return None if ipaddress.ip_address(address).is_loopback else address
