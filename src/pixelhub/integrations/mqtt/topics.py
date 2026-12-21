"""Topic filters, payload decoding and the bounded latest-value cache."""

from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

    from pydantic import JsonValue

MAX_PAYLOAD = 65_536
"""Larger messages are counted and dropped: a display needs a value, not a firmware image."""
MAX_CACHED_TOPICS = 512
PREVIEW_CHARS = 400


def matches(topic_filter: str, topic: str) -> bool:
    """MQTT topic matching: ``+`` one level, ``#`` the rest; ``$`` topics only explicitly."""
    if topic.startswith("$") and not topic_filter.startswith("$"):
        return False
    filter_levels = topic_filter.split("/")
    topic_levels = topic.split("/")
    for i, level in enumerate(filter_levels):
        if level == "#":
            return True
        if i >= len(topic_levels):
            return False
        if level not in ("+", topic_levels[i]):
            return False
    return len(filter_levels) == len(topic_levels)


def decode(payload: bytes) -> JsonValue:
    """JSON if the payload parses as JSON, else its UTF-8 text (invalid bytes replaced)."""
    text = payload.decode("utf-8", errors="replace")
    stripped = text.strip()
    if (
        stripped[:1] in ("{", "[", '"')
        or stripped in ("true", "false", "null")
        or _numberish(stripped)
    ):
        try:
            value: JsonValue = json.loads(stripped)
        except (ValueError, RecursionError):
            return text
        return value
    return text


def _numberish(text: str) -> bool:
    return bool(text) and (text[0].isdigit() or (text[0] == "-" and text[1:2].isdigit()))


@dataclass(frozen=True, slots=True)
class Message:
    topic: str
    value: JsonValue
    """Decoded payload."""
    size: int
    retained: bool
    received_at: datetime
    payload: bytes = field(default=b"", repr=False, compare=False)
    """The raw bytes, for watchers that ask for them (binary protocols); not cached."""

    def preview(self) -> str:
        text = self.value if isinstance(self.value, str) else json.dumps(self.value)
        return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS] + "…"


class LatestCache:
    """The newest message per topic, least-recently-updated topics evicted first."""

    def __init__(self, max_topics: int = MAX_CACHED_TOPICS) -> None:
        self._max = max_topics
        self._items: OrderedDict[str, Message] = OrderedDict()

    def put(self, message: Message) -> None:
        self._items[message.topic] = message
        self._items.move_to_end(message.topic)
        while len(self._items) > self._max:
            self._items.popitem(last=False)

    def get(self, topic: str) -> Message | None:
        return self._items.get(topic)

    def matching(self, topic_filter: str, limit: int) -> list[Message]:
        """Newest first."""
        out: list[Message] = []
        for message in reversed(self._items.values()):
            if matches(topic_filter, message.topic):
                out.append(message)
                if len(out) >= limit:
                    break
        return out

    def clear(self) -> None:
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)
