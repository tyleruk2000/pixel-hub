"""Network settings edited in the web UI (Settings -> Network and Security)."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_HTTPS_PORT = 8443
_ORIGIN = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]+$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NetworkSettings(_Model):
    public_url: str = Field(
        default="",
        max_length=200,
        description="The address people and devices use to reach PixelHub, e.g. "
        "http://pixelhub.local:8080. Empty: detected.",
    )
    flasher_url: str = Field(
        default="",
        max_length=500,
        description="A hosted web flasher for display firmware (the page needs HTTPS or "
        "localhost for Web Serial). Empty: no link.",
    )

    @field_validator("public_url")
    @classmethod
    def _origin(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value:
            return value
        if not _ORIGIN.fullmatch(value):
            raise ValueError("an http:// or https:// address with a host and optional port only")
        parts = urlsplit(value)
        try:
            parts.port  # noqa: B018 - validates the port
        except ValueError as exc:
            raise ValueError("the port must be 1-65535") from exc
        if not parts.hostname:
            raise ValueError("the address needs a host name")
        return value

    @field_validator("flasher_url")
    @classmethod
    def _flasher(cls, value: str) -> str:
        value = value.strip()
        if value and not re.fullmatch(r"https?://[^\s/?#]+[^\s]*", value):
            raise ValueError("an http:// or https:// URL")
        return value


TlsMode = Literal["generated", "imported"]


class TlsSettings(_Model):
    enabled: bool = Field(default=False, description="Serve HTTPS as well as HTTP")
    port: int = Field(default=DEFAULT_HTTPS_PORT, ge=1, le=65535)
    mode: TlsMode = Field(
        default="generated",
        description="generated: a local certificate authority made here; imported: yours",
    )
