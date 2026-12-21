"""Reading what arrives on a push key (``POST /api/push/<key>``, docs/custom-sources.md).

A push key's value is a JSON document with every field present: ``value``,
``text``, ``title``, ``unit``, ``level`` (``info``/``ok``/``warn``/``error``),
``progress`` (0-100), ``items``, ``icon``, ``data``, ``received_at`` and
``expires_at`` (ISO times; ``expires_at`` null without a ``ttl``). ``read_push``
turns it into a ``PushReading``; past ``expires_at`` it is ``expired`` and should
draw as ``--``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import JsonValue

Level = Literal["info", "ok", "warn", "error"]
LEVELS: tuple[Level, ...] = ("info", "ok", "warn", "error")

__all__ = ["LEVELS", "Level", "PushReading", "read_push"]


@dataclass(frozen=True, slots=True)
class PushReading:
    """A pushed document read back for drawing (``expired``: past its ``ttl``)."""

    value: float | str | bool | None
    text: str | None
    title: str | None
    unit: str | None
    level: Level
    progress: float | None
    items: tuple[str, ...]
    icon: str | None
    data: dict[str, JsonValue] | None
    received_at: datetime | None
    expires_at: datetime | None
    expired: bool


def read_push(document: JsonValue, now: datetime) -> PushReading | None:
    """Read a stored push document; None if it is not one (e.g. a raw webhook)."""
    if not isinstance(document, dict) or "level" not in document:
        return None

    def when(key: str) -> datetime | None:
        raw = document.get(key)
        if not isinstance(raw, str):
            return None
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            return None

    value = document.get("value")
    level = document.get("level")
    progress = document.get("progress")
    items = document.get("items")
    data = document.get("data")
    expires = when("expires_at")
    return PushReading(
        value=value if isinstance(value, int | float | str | bool) else None,
        text=_text(document.get("text")),
        title=_text(document.get("title")),
        unit=_text(document.get("unit")),
        level=next((known for known in LEVELS if known == level), "info"),
        progress=float(progress) if isinstance(progress, int | float) else None,
        items=tuple(str(i) for i in items) if isinstance(items, list) else (),
        icon=_text(document.get("icon")),
        data=data if isinstance(data, dict) else None,
        received_at=when("received_at"),
        expires_at=expires,
        expired=expires is not None and now >= expires,
    )


def _text(value: JsonValue) -> str | None:
    return value if isinstance(value, str) and value else None
