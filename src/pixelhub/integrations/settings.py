"""Stored settings for MQTT, the bundled broker, Home Assistant and custom sources.

Secrets never live here: the MQTT password is the credential ``mqtt.password``, the
bundled broker's ``mqtt.broker.password``, the Home Assistant token
``homeassistant.token``, and header values of custom sources name a credential.
Webhook and push-key tokens are stored as SHA-256 hashes only.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.sdk.extract import check_expression
from pixelhub.sdk.sources import SOURCE_ID_PATTERN, check_topic

MQTT_PASSWORD = "mqtt.password"  # noqa: S105 - a credential name, not a value
BROKER_PASSWORD = "mqtt.broker.password"  # noqa: S105
HA_TOKEN = "homeassistant.token"  # noqa: S105

HOST_PATTERN = r"^[A-Za-z0-9:]([A-Za-z0-9.:_-]{0,252})$"
SLUG_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,31}$"
SECRET_REF_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"  # noqa: S105 - a pattern
MAX_CA_PEM = 16_384
MAX_SOURCES = 32
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def is_loopback(host: str) -> bool:
    if host.lower() in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# -- MQTT --------------------------------------------------------------------------------


class BrokerSettings(_Model):
    """The optional bundled broker (amqtt, in-process, nothing written to disk)."""

    enabled: bool = Field(default=False, description="Run an MQTT broker inside PixelHub")
    host: str = Field(
        default="127.0.0.1",
        pattern=HOST_PATTERN,
        description="Address to listen on; 0.0.0.0 makes it reachable from the LAN",
    )
    port: int = Field(default=1883, ge=1, le=65535)
    username: str = Field(default="pixelhub", min_length=1, max_length=64)
    allow_anonymous: bool = Field(
        default=False, description="Accept clients without a password (localhost only)"
    )

    @model_validator(mode="after")
    def _anonymous_only_locally(self) -> Self:
        if self.allow_anonymous and not is_loopback(self.host):
            raise ValueError(
                "anonymous clients are only allowed while the broker listens on localhost"
            )
        return self


class MqttSettings(_Model):
    enabled: bool = Field(default=False, description="Connect to an MQTT broker")
    use_bundled_broker: bool = Field(
        default=False, description="Connect to the bundled broker instead of host/port below"
    )
    host: str = Field(default="", max_length=253, description="Broker host name or address")
    port: int = Field(default=1883, ge=1, le=65535)
    tls: bool = False
    tls_insecure: bool = Field(
        default=False, description="Do not verify the broker's certificate (self-signed)"
    )
    ca_certificate: str = Field(
        default="",
        max_length=MAX_CA_PEM,
        description="PEM CA certificate(s) to trust instead of the system store",
    )
    username: str = Field(default="", max_length=128)
    client_id: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_-]*$")
    keepalive_s: int = Field(default=60, ge=10, le=3600)
    stale_after_s: int = Field(
        default=900, ge=10, le=7 * 86400, description="A topic's value is stale after this"
    )
    base_topic: str = Field(default="pixelhub", min_length=1, max_length=64)
    instance: str = Field(default="main", pattern=SLUG_PATTERN)
    publish_state: bool = Field(
        default=False, description="Publish the current app, brightness and online status"
    )
    publish_events: bool = Field(default=False, description="Publish events as they happen")
    accept_commands: bool = Field(
        default=False, description="Let anyone who can publish to the broker control the display"
    )
    ha_discovery: bool = Field(default=False, description="Home Assistant MQTT discovery")
    discovery_prefix: str = Field(default="homeassistant", min_length=1, max_length=64)
    victron_portal_id: str = Field(
        default="",
        pattern=r"^[A-Za-z0-9]{0,32}$",
        description="Send the Venus OS keepalive for this portal id",
    )
    broker: BrokerSettings = Field(default_factory=BrokerSettings)

    @field_validator("base_topic", "discovery_prefix")
    @classmethod
    def _topic(cls, value: str) -> str:
        check_topic(value)
        if value.startswith(("/", "$")) or value.endswith("/"):
            raise ValueError("no leading or trailing '/' and no leading '$'")
        return value

    @field_validator("host")
    @classmethod
    def _host(cls, value: str) -> str:
        if value and not re.fullmatch(HOST_PATTERN, value):
            raise ValueError("a host name or an IP address")
        return value

    @model_validator(mode="after")
    def _target(self) -> Self:
        if self.enabled and not self.use_bundled_broker and not self.host:
            raise ValueError("give the broker's host, or use the bundled broker")
        if self.use_bundled_broker and not self.broker.enabled:
            raise ValueError("turn the bundled broker on to connect to it")
        if (self.publish_events or self.accept_commands) and not self.publish_state:
            raise ValueError("events and commands need state publishing on")
        if self.ha_discovery and not self.publish_state:
            raise ValueError("Home Assistant discovery needs state publishing on")
        return self

    @property
    def state_prefix(self) -> str:
        return f"{self.base_topic}/{self.instance}"


# -- Home Assistant ----------------------------------------------------------------------


class HomeAssistantSettings(_Model):
    enabled: bool = False
    url: str = Field(
        default="",
        max_length=255,
        description="Base URL, e.g. http://homeassistant.local:8123",
    )
    allow_private: bool = Field(
        default=False, description="The server is on my local network (allow private addresses)"
    )
    verify_tls: bool = Field(default=True, description="Check the server's certificate")

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and not re.fullmatch(r"https?://[^\s/?#]+(/[^\s?#]*)?", value):
            raise ValueError("an http:// or https:// URL without a query")
        return value

    @model_validator(mode="after")
    def _needs_url(self) -> Self:
        if self.enabled and not self.url:
            raise ValueError("give the Home Assistant URL")
        return self


# -- custom sources ----------------------------------------------------------------------

_FORBIDDEN_HEADERS = frozenset(
    {"host", "cookie", "content-length", "transfer-encoding", "connection", "upgrade"}
)


class Header(_Model):
    name: str = Field(pattern=r"^[A-Za-z0-9-]{1,64}$")
    value: str = Field(default="", max_length=512, description="Plain value (not secret)")
    secret: str | None = Field(
        default=None,
        pattern=SECRET_REF_PATTERN,
        description="Name of a stored credential to send instead of value",
    )
    prefix: str = Field(default="", max_length=16, description="e.g. 'Bearer ' before a secret")

    @field_validator("name")
    @classmethod
    def _allowed(cls, value: str) -> str:
        if value.lower() in _FORBIDDEN_HEADERS:
            raise ValueError(f"the {value} header cannot be set")
        return value


class _Source(_Model):
    id: str = Field(pattern=SOURCE_ID_PATTERN)
    name: str = Field(min_length=1, max_length=40)


class _UrlSource(_Source):
    url: str = Field(max_length=2048)
    allow_private: bool = Field(default=False, description="This is on my local network")

    @field_validator("url")
    @classmethod
    def _url(cls, value: str) -> str:
        if not re.fullmatch(r"https?://[^\s/?#]+[^\s]*", value):
            raise ValueError("an http:// or https:// URL")
        return value


class HttpSource(_UrlSource):
    kind: Literal["http"] = "http"
    headers: tuple[Header, ...] = Field(default=(), max_length=8)
    interval_s: int = Field(default=300, ge=30, le=86400, description="Seconds between fetches")


class RssSource(_UrlSource):
    kind: Literal["rss"] = "rss"
    interval_s: int = Field(default=900, ge=300, le=86400)
    max_items: int = Field(default=10, ge=1, le=30)


class TokenSource(_Source):
    """A source others send to with its own token (webhooks and push keys)."""

    token_hash: str = Field(
        default="", pattern=r"^([0-9a-f]{64})?$", description="Set by PixelHub; never the token"
    )
    stale_after_s: int = Field(default=3600, ge=10, le=30 * 86400)


class WebhookSource(TokenSource):
    kind: Literal["webhook"] = "webhook"
    remember_last: bool = Field(default=False, description="Keep the last small delivery in SQLite")
    raise_event: bool = Field(default=False, description="Raise an event for every delivery")
    event_title: str = Field(
        default="",
        max_length=256,
        description="Expression for the event title (empty: the source name)",
    )

    @field_validator("event_title")
    @classmethod
    def _expression(cls, value: str) -> str:
        return check_expression(value) if value else value


class PushSource(TokenSource):
    """``POST /api/push/<id>``: a value, text, level, progress or a short list, with an
    optional time to live. Its token can also be allowed to notify and to choose what
    the display shows (both off by default)."""

    kind: Literal["push"] = "push"
    allow_notify: bool = Field(
        default=False, description="This token may raise notifications (POST /api/notify)"
    )
    allow_control: bool = Field(
        default=False,
        description="This token may change what the display shows (POST /api/goto/<app>)",
    )


class FileSource(_Source):
    kind: Literal["file"] = "file"
    path: str = Field(
        max_length=200, description="Relative to the 'sources' folder in the data directory"
    )
    format: Literal["json", "text"] = "json"
    interval_s: int = Field(default=30, ge=5, le=86400)

    @field_validator("path")
    @classmethod
    def _relative(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*", value):
            raise ValueError("a relative path of letters, digits, '.', '_', '-' and '/'")
        if any(part in ("..", ".") for part in value.split("/")):
            raise ValueError("'.' and '..' are not allowed in the path")
        return value


AnySource = HttpSource | RssSource | WebhookSource | PushSource | FileSource
CustomSource = Annotated[AnySource, Field(discriminator="kind")]


class CustomSources(_Model):
    sources: tuple[CustomSource, ...] = Field(default=(), max_length=MAX_SOURCES)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [s.id for s in self.sources]
        if len(set(ids)) != len(ids):
            raise ValueError("source ids must be unique")
        return self

    def get(self, source_id: str) -> AnySource | None:
        return next((s for s in self.sources if s.id == source_id), None)
