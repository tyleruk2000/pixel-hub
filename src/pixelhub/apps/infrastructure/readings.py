"""Select only the fields needed for a status page from a configured JSON export."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pydantic import JsonValue

_CONTAINER_STATES = {"created", "restarting", "running", "removing", "paused", "exited", "dead"}
_VERSION = re.compile(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:[-+][a-zA-Z0-9.-]+)?")
_MAX_CONTAINERS = 24


@dataclass(frozen=True, slots=True)
class Reading:
    label: str
    value: str | float | None
    unit: str = ""

    def text(self) -> str:
        if self.value is None:
            return "--"
        if isinstance(self.value, str):
            return self.value
        if self.unit == "s":
            days, minutes = divmod(int(self.value // 60), 1440)
            hours, minutes = divmod(minutes, 60)
            return f"{days}d {hours}h" if days else f"{hours}h {minutes}m"
        if self.unit == "%":
            return f"{self.value:.1f}%"
        return f"{self.value:.6g}{self.unit}"


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _obj(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def _percentage(value: JsonValue) -> float | None:
    n = _number(value)
    return n if n is not None and 0 <= n <= 100 else None  # noqa: PLR2004


def _used(value: JsonValue) -> float | None:
    obj = _obj(value)
    used, total = _number(obj.get("used")), _number(obj.get("total"))
    if used is None or not total or not 0 <= used <= total:
        return None
    return used / total * 100


def _prometheus(data: dict[str, JsonValue]) -> float | None:
    response = _obj(data.get("data"))
    result = response.get("result")
    if data.get("status") != "success" or not isinstance(result, list):
        return None
    if response.get("resultType") == "vector" and len(result) == 1:
        result = _obj(result[0]).get("value")
    elif response.get("resultType") != "scalar":
        return None
    if not isinstance(result, list) or len(result) != 2:  # noqa: PLR2004
        return None
    return _number(result[1])


def _containers(value: JsonValue) -> list[Reading]:
    if not isinstance(value, list):
        return [Reading("Containers", None)]
    rows = []
    for item in value[:_MAX_CONTAINERS]:
        obj = _obj(item)
        names = obj.get("Names")
        name = names[0] if isinstance(names, list) and names else None
        title = name.lstrip("/") if isinstance(name, str) else ""
        state = obj.get("State")
        text = (
            state.capitalize()
            if isinstance(state, str) and state.lower() in _CONTAINER_STATES
            else None
        )
        rows.append(Reading(title[:48] or "--", text))
    return rows


def readings(view: str, value: JsonValue) -> list[Reading]:
    data = _obj(value)
    if view == "docker":
        return _containers(value)
    if view == "prometheus":
        return [Reading("Result", _prometheus(data))]
    if view == "grafana":
        database, version = data.get("database"), data.get("version")
        return [
            Reading(
                "Database",
                database.upper()
                if isinstance(database, str) and database in ("ok", "failing")
                else None,
            ),
            Reading(
                "Version",
                version if isinstance(version, str) and _VERSION.fullmatch(version) else None,
            ),
        ]
    if view == "kubernetes":
        status, spec = _obj(data.get("status")), _obj(data.get("spec"))
        return [
            Reading("Desired", _number(spec.get("replicas"))),
            Reading("Ready", _number(status.get("readyReplicas"))),
            Reading("Available", _number(status.get("availableReplicas"))),
            Reading("Updated", _number(status.get("updatedReplicas"))),
        ]
    if view == "proxmox":
        node = _obj(data.get("data"))
        cpu = _number(node.get("cpu"))
        return [
            Reading("CPU", _percentage(cpu * 100) if cpu is not None else None, "%"),
            Reading("Memory", _used(node.get("memory")), "%"),
            Reading("Disk", _used(node.get("rootfs")), "%"),
            Reading("Uptime", _number(node.get("uptime")), "s"),
        ]
    return [
        Reading("CPU", _percentage(data.get("cpu_percent")), "%"),
        Reading("Memory", _percentage(data.get("memory_percent")), "%"),
        Reading("Disk", _percentage(data.get("disk_percent")), "%"),
        Reading("Uptime", _number(data.get("uptime_s")), "s"),
    ]
