"""Local file sources: a JSON or text file under ``<data dir>/sources`` only.

The configured path is relative (validated in settings) and is resolved again
on every read: a symlink pointing outside the folder, or any path escaping it,
is refused. Files are read in a worker thread, at most ``MAX_BYTES``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Hashable
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from pixelhub.integrations.simulated import SimulatedNumber
from pixelhub.providers import Provider
from pixelhub.sdk.sources import CUSTOM_FILE

if TYPE_CHECKING:
    import httpx
    from pydantic import JsonValue

    from pixelhub.integrations.settings import FileSource

MAX_BYTES = 256_000
SOURCES_DIR = "sources"


class UnsafePathError(PermissionError):
    """The path leaves the sources folder."""


def safe_path(base: Path, relative: str) -> Path:
    root = base.resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or target == root:
        raise UnsafePathError(f"{relative} is outside the sources folder")
    return target


def read_source(base: Path, relative: str, fmt: str) -> JsonValue:
    path = safe_path(base, relative)
    with path.open("rb") as fh:
        data = fh.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"the file is larger than {MAX_BYTES} bytes")
    text = data.decode("utf-8")
    if fmt == "text":
        return text
    value: JsonValue = json.loads(text)
    return value


class LocalFile(Provider["JsonValue"]):
    id = CUSTOM_FILE
    source = "file"
    backoff_base = timedelta(seconds=10)
    backoff_max = timedelta(minutes=5)

    def __init__(self, source: FileSource, base: Path) -> None:
        self.source_id = source.id
        self.path = source.path
        self.format = source.format
        self.base = base
        self.refresh_interval = timedelta(seconds=source.interval_s)
        self.stale_after = self.refresh_interval * 3

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.source_id, self.path, self.format, int(self.refresh_interval.total_seconds()))

    async def fetch(self, client: httpx.AsyncClient) -> JsonValue:
        del client
        return await asyncio.to_thread(read_source, self.base, self.path, self.format)

    def simulated(self) -> SimulatedNumber:
        return SimulatedNumber(f"file:{self.source_id}")
