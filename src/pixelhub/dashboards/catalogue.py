"""An opt-in public catalogue of portable layouts, with no active content."""

from __future__ import annotations

import asyncio
from typing import Literal, Self

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.dashboards.marketplace import GalleryEntry
from pixelhub.providers.netguard import (
    BlockedURLError,
    ResponseTooLargeError,
    UnexpectedContentTypeError,
    check_content_type,
    guarded_client,
    read_limited,
)

# Pin the reviewed collection. The public repository's development branch may move.
STARTER = (
    "https://raw.githubusercontent.com/tyleruk2000/pixel-hub/"
    "270fa837a7a2268f8021c3196245ab08abd238c8/community/layouts.json"
)
SETTING = "dashboard_catalogue"
MAX_BYTES = 512 * 1024


class CatalogueError(ValueError):
    """Safe to display. Never return the remote body or URL in an error."""


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str | None = Field(default=None, min_length=1, max_length=1024)

    @field_validator("url")
    @classmethod
    def _public_link(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            url = httpx.URL(value)
        except httpx.InvalidURL as exc:
            raise ValueError("Enter a public HTTPS link.") from exc
        if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
            raise ValueError("Use public HTTPS without credentials, query or fragment.")
        return str(url)


class Browse(Address):
    remember: bool = False


class Catalogue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["pixelhub-catalogue"]
    version: int = Field(strict=True, ge=1, le=1)
    entries: tuple[GalleryEntry, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def _check_entries(self) -> Self:
        if len({e.name.casefold() for e in self.entries}) != len(self.entries):
            raise ValueError("Each layout needs a unique name.")
        for entry in self.entries:
            entry.preset.preview()
        return self


async def fetch(client: httpx.AsyncClient, url: str) -> tuple[GalleryEntry, ...]:
    try:
        async with (
            asyncio.timeout(12),
            client.stream(
                "GET",
                url,
                follow_redirects=False,
                headers={"Accept": "application/json, text/plain", "Accept-Encoding": "identity"},
            ) as response,
        ):
            response.raise_for_status()
            check_content_type(response, ("application/json", "text/plain"))
            if response.headers.get("content-encoding", "identity") != "identity":
                raise CatalogueError("Provide an uncompressed catalogue.")
            document = await read_limited(response, MAX_BYTES)
    except BlockedURLError as exc:
        raise CatalogueError("Choose a reachable public HTTPS address.") from exc
    except (UnexpectedContentTypeError, ResponseTooLargeError) as exc:
        raise CatalogueError("Use a JSON or plain text catalogue up to 512 KiB.") from exc
    except (TimeoutError, httpx.HTTPError) as exc:
        raise CatalogueError(
            "Could not load this catalogue. Check the direct link and connection."
        ) from exc
    try:
        return Catalogue.model_validate_json(document).entries
    except (ValueError, RecursionError) as exc:
        raise CatalogueError("This file is not a valid PixelHub layout catalogue.") from exc


async def browse(address: Browse) -> tuple[GalleryEntry, ...]:
    async with guarded_client() as client:
        return await fetch(client, address.url or STARTER)
