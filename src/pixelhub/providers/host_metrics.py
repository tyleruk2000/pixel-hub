"""Host-wide totals only. No process, network, path or hostname data."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Self

import psutil

from pixelhub.providers.base import Provider

if TYPE_CHECKING:
    import httpx
    from pydantic import JsonValue


def _metric(measure: Callable[[], float]) -> float | None:
    try:
        return measure()
    except (OSError, psutil.Error, NotImplementedError):
        return None


def _host() -> JsonValue:
    # A positive measurement interval avoids psutil's first-call placeholder.
    return {
        "cpu_percent": _metric(lambda: psutil.cpu_percent(interval=0.15)),
        "memory_percent": _metric(lambda: psutil.virtual_memory().percent),
        "disk_percent": _metric(lambda: psutil.disk_usage(Path.cwd().anchor).percent),
        "uptime_s": _metric(lambda: int(time.time() - psutil.boot_time())),
    }


def sample(view: str, now: datetime) -> JsonValue:
    if view == "system":
        return {
            "cpu_percent": 23.4,
            "memory_percent": 57.8,
            "disk_percent": 36.1,
            "uptime_s": 349380,
        }
    if view == "docker":
        return [
            {"Names": ["/studio"], "State": "running"},
            {"Names": ["/worker"], "State": "running"},
            {"Names": ["/backup"], "State": "exited"},
            {"Names": ["/archive"], "State": "paused"},
        ]
    if view == "grafana":
        return {"database": "ok", "version": "12.0.1"}
    if view == "prometheus":
        return {
            "status": "success",
            "data": {"resultType": "scalar", "result": [now.timestamp(), "42.3"]},
        }
    if view == "kubernetes":
        return {
            "spec": {"replicas": 5},
            "status": {"readyReplicas": 4, "availableReplicas": 4, "updatedReplicas": 5},
        }
    return {
        "data": {
            "cpu": 0.36,
            "memory": {"used": 7, "total": 16},
            "rootfs": {"used": 320, "total": 512},
            "uptime": 81900,
        }
    }


class HostMetrics(Provider["JsonValue"]):
    id = "host-metrics"
    source = "Local host"
    refresh_interval = timedelta(seconds=30)
    stale_after = timedelta(seconds=90)

    def __init__(self, view: str) -> None:
        self.view = view

    @property
    def params(self) -> tuple[str]:
        return (self.view,)

    async def fetch(self, client: httpx.AsyncClient) -> JsonValue:
        del client
        # An unconfigured external view can still be previewed in simulation.
        return await asyncio.to_thread(_host) if self.view == "system" else None

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> JsonValue:
        return sample(self.view, now)
