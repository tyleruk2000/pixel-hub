"""Push keys: ``POST /api/push/<id>`` with a small, friendly body.

A sibling of the raw webhooks (same token store, rate limit and listeners). The
body is JSON or an HTML form (``application/x-www-form-urlencoded``) with any of
``value``, ``text``, ``title``, ``unit``, ``level``, ``progress``, ``items``,
``ttl``, ``icon`` and ``data``; plain text is taken as ``text``. It is validated
into ``PushIn`` and stored normalised (``PushValue``, a JSON document) with the
time it arrived and, with ``ttl``, the time it expires: an expired value draws
as ``--``.

The idea of a single "push anything" endpoint is inspired by PhoneBox
(MIT, Copyright (c) 2026 Ersin KOÇ); this is PixelHub's own implementation.
"""

from __future__ import annotations

import asyncio
import json
import zlib
from collections.abc import Hashable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Literal
from urllib.parse import parse_qsl

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, field_validator

from pixelhub.integrations.simulated import wave
from pixelhub.providers import PushProvider, PushSink
from pixelhub.sdk.sources import PUSH

if TYPE_CHECKING:
    from pixelhub.integrations.custom.webhooks import WebhookStore
    from pixelhub.integrations.settings import TokenSource

MAX_PUSH_BODY = 16_384
"""Bytes: a push is a reading, not a document (the ``data`` object included)."""
MAX_ITEMS = 10
MAX_TTL_S = 30 * 86400
MAX_DATA_BYTES = 12_288
LEVELS = ("info", "ok", "warn", "error")

Level = Literal["info", "ok", "warn", "error"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]


class PushError(ValueError):
    """The body is not a valid push (shown to the sender with a 422)."""


class PushIn(BaseModel):
    """What a sender may push. Every field is optional, but something must be given."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: float | Short | bool | None = Field(
        default=None, description="The reading: a number, a short text or true/false"
    )
    text: str | None = Field(default=None, max_length=256, description="A line or two of text")
    title: str | None = Field(default=None, max_length=48, description="What it is")
    unit: str | None = Field(default=None, max_length=8, description="e.g. 'kWh', '%'")
    level: Level = Field(default="info", description="info, ok, warn or error (the colour)")
    progress: float | None = Field(default=None, ge=0, le=100, description="0-100 %")
    items: tuple[Short, ...] = Field(default=(), max_length=MAX_ITEMS, description="A short list")
    ttl: int | None = Field(
        default=None, ge=1, le=MAX_TTL_S, description="Seconds until the value expires"
    )
    icon: str | None = Field(
        default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,23}$", description="An icon hint"
    )
    data: dict[str, JsonValue] | None = Field(
        default=None, description="Structured data for apps that read it (e.g. AI usage)"
    )

    @field_validator("value")
    @classmethod
    def _finite(cls, value: object) -> object:
        if isinstance(value, float) and (value != value or abs(value) > 1e15):  # noqa: PLR0124 - NaN
            raise ValueError("a finite number up to 10^15")
        return value

    @field_validator("data")
    @classmethod
    def _small(cls, value: dict[str, JsonValue] | None) -> dict[str, JsonValue] | None:
        if value is not None and len(json.dumps(value)) > MAX_DATA_BYTES:
            raise ValueError(f"data larger than {MAX_DATA_BYTES} bytes")
        return value

    @property
    def empty(self) -> bool:
        return (
            self.value is None
            and self.text is None
            and self.title is None
            and self.progress is None
            and not self.items
            and self.data is None
        )


def _form(text: str) -> dict[str, Any]:
    """An urlencoded form: repeated ``items`` (or ``items=a,b``) make the list."""
    out: dict[str, Any] = {}
    items: list[str] = []
    for name, raw in parse_qsl(text, keep_blank_values=False, max_num_fields=32):
        if name == "items":
            items.extend(part.strip() for part in raw.split(",") if part.strip())
        elif name in ("progress", "ttl"):
            out[name] = raw
        elif name == "value":
            out[name] = _number_or_text(raw)
        else:
            out[name] = raw
    if items:
        out["items"] = items
    return out


def _number_or_text(raw: str) -> float | str:
    try:
        number = float(raw)
    except ValueError:
        return raw
    return number if number == number and abs(number) <= 1e15 else raw  # noqa: PLR0124


def decode_fields(body: bytes, content_type: str, *, text_field: str) -> dict[str, Any]:
    """A JSON object, an urlencoded form, or plain text (as ``text_field``)."""
    media = content_type.split(";", 1)[0].strip().lower()
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PushError("the body is not UTF-8") from exc
    raw: Any
    if media == "application/json" or media.endswith("+json"):
        try:
            raw = json.loads(text)
        except (ValueError, RecursionError) as exc:
            raise PushError("the body is not valid JSON") from exc
        if isinstance(raw, int | float | str) and not isinstance(raw, bool):
            raw = {"value": raw}
        if not isinstance(raw, dict):
            raise PushError('send a JSON object such as {"value": 42}')
        return raw
    if media == "application/x-www-form-urlencoded":
        return _form(text)
    if media == "text/plain" or not media:
        return {text_field: text.strip()} if text.strip() else {}
    raise PushError("send JSON, a form or text/plain")


def parse_push(body: bytes, content_type: str) -> PushIn:
    """Validate a push body (JSON, a form, or plain text); ``PushError`` if it is not one."""
    raw = decode_fields(body, content_type, text_field="text")
    if isinstance(raw.get("text"), str):
        raw["text"] = raw["text"][:256]
    try:
        push = PushIn.model_validate(raw)
    except ValueError as exc:
        raise PushError(first_error(exc)) from exc
    if push.empty:
        raise PushError("give at least one of value, text, title, progress, items or data")
    return push


def first_error(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if callable(errors):
        first = errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ()))
        return f"{where}: {first.get('msg', 'invalid')}" if where else str(first.get("msg"))
    return str(exc)


def normalise(push: PushIn, now: datetime) -> dict[str, JsonValue]:
    """The stored document: every field present (null when not sent), plus times."""
    expires = now + timedelta(seconds=push.ttl) if push.ttl is not None else None
    return {
        "value": push.value,
        "text": push.text,
        "title": push.title,
        "unit": push.unit,
        "level": push.level,
        "progress": push.progress,
        "items": list(push.items),
        "icon": push.icon,
        "data": push.data,
        "received_at": now.isoformat(),
        "expires_at": expires.isoformat() if expires is not None else None,
    }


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
        level=level if level in LEVELS else "info",  # type: ignore[arg-type]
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


class PushFeed(PushProvider["JsonValue"]):
    """A push key's latest document."""

    id = PUSH
    source = "push"
    refresh_interval = timedelta(seconds=10)

    def __init__(self, store: WebhookStore, key: TokenSource) -> None:
        self.store = store
        self.key_id = key.id
        self.stale_after = timedelta(seconds=key.stale_after_s)

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.key_id, int(self.stale_after.total_seconds()))

    async def listen(self, sink: PushSink[JsonValue]) -> None:
        remove = self.store.listen(self.key_id, lambda d: sink.value(d.value, d.received_at))
        try:
            sink.ok()
            await asyncio.get_running_loop().create_future()  # until cancelled
        finally:
            remove()

    def simulated(self) -> SimulatedPush:
        return SimulatedPush(self.key_id)


@dataclass(frozen=True, slots=True)
class SimulatedPush:
    """A slowly varying reading with a progress bar and a level that follows it."""

    key: str

    def sample(self, now: datetime) -> JsonValue:
        number = wave(f"push:{self.key}", now)
        level: Level = "error" if number > 85 else "warn" if number > 70 else "ok"  # noqa: PLR2004
        names = ("BUILD", "BACKUP", "DEPLOY", "SYNC")
        title = names[zlib.crc32(self.key.encode()) % len(names)]
        return normalise(
            PushIn(value=number, title=title, unit="%", level=level, progress=number), now
        )
