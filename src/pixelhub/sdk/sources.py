"""References to owner-configured live data: MQTT topics, Home Assistant entities and
custom sources (HTTP JSON, RSS/Atom, webhooks, push keys, local files).

An app keeps a ``SourceRef`` in its config and subscribes with
``ctx.subscribe_source(ref)``; PixelHub resolves it to a provider using the
connection the owner set up under Settings (docs/custom-sources.md). The value
is plain JSON: an MQTT payload (parsed if it is JSON, else the text), a Home
Assistant state ``{"state", "attributes", "last_changed"}``, a custom source's
document. Read parts of it with ``pixelhub.sdk.extract``.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

MQTT = "mqtt"
HOME_ASSISTANT = "homeassistant"
CUSTOM_HTTP = "custom-http"
CUSTOM_RSS = "custom-rss"
CUSTOM_FILE = "custom-file"
WEBHOOK = "webhook"
PUSH = "push"
SOURCE_PROVIDERS = (MQTT, HOME_ASSISTANT, CUSTOM_HTTP, CUSTOM_RSS, CUSTOM_FILE, WEBHOOK, PUSH)
"""Provider ids sources resolve to: list the ones you use in ``required_providers``."""

SOURCE_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,31}$"
ENTITY_ID_PATTERN = r"^[a-z0-9_]+\.[a-z0-9_]+$"
MAX_TOPIC_LENGTH = 256

__all__ = [
    "CUSTOM_FILE",
    "CUSTOM_HTTP",
    "CUSTOM_RSS",
    "HOME_ASSISTANT",
    "MQTT",
    "PUSH",
    "SOURCE_PROVIDERS",
    "WEBHOOK",
    "CustomSourceRef",
    "HomeAssistantRef",
    "JsonValue",
    "MqttRef",
    "SourceRef",
    "check_topic",
]


def check_topic(topic: str, *, wildcards: bool = False) -> str:
    """Validate an MQTT topic name (or filter with ``wildcards``); returns it unchanged."""
    if not topic or len(topic.encode()) > MAX_TOPIC_LENGTH:
        raise ValueError(f"a topic is 1-{MAX_TOPIC_LENGTH} bytes")
    if "\x00" in topic or any(ord(c) < 0x20 for c in topic):  # noqa: PLR2004
        raise ValueError("a topic may not contain control characters")
    levels = topic.split("/")
    for i, level in enumerate(levels):
        if "+" in level or "#" in level:
            if not wildcards:
                raise ValueError("wildcards (+, #) are only allowed in subscription patterns")
            if level not in ("+", "#") or (level == "#" and i != len(levels) - 1):
                raise ValueError("'+' must fill a whole level and '#' must be the last level")
    return topic


class _Ref(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MqttRef(_Ref):
    kind: Literal["mqtt"] = "mqtt"
    topic: str = Field(max_length=MAX_TOPIC_LENGTH, description="Exact topic, no wildcards")

    @field_validator("topic")
    @classmethod
    def _topic(cls, value: str) -> str:
        return check_topic(value)


class HomeAssistantRef(_Ref):
    kind: Literal["homeassistant"] = "homeassistant"
    entity_id: str = Field(pattern=ENTITY_ID_PATTERN, max_length=255)


class CustomSourceRef(_Ref):
    kind: Literal["custom"] = "custom"
    source: str = Field(pattern=SOURCE_ID_PATTERN, description="Id of a custom source")


SourceRef = Annotated[MqttRef | HomeAssistantRef | CustomSourceRef, Field(discriminator="kind")]
