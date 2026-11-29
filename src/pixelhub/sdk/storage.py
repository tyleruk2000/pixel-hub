"""Per-app persistent storage: a small key/value store and a cache directory.

``ctx.storage`` keeps JSON values that survive restarts (a timer's state, a replay's
position, the last data an app fetched). Reads and writes are in memory; PixelHub
writes changes to its database in batches, a while after the first change (and when
the app stops or PixelHub shuts down), so frequent ``set`` calls cost the SD card one
write. ``await ctx.storage.flush()`` writes now, for a value that must not be lost.

``ctx.cache`` is a directory for larger files (downloaded images, recordings), capped
in size: writing past the cap removes the oldest files first. Neither is in backups.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING

from pydantic import JsonValue

if TYPE_CHECKING:
    from pathlib import Path

MAX_KEY_LENGTH = 64
MAX_VALUE_BYTES = 16 * 1024
"""Per value, as compact JSON."""
MAX_APP_BYTES = 256 * 1024
"""Per app: every key and value together."""
MAX_KEYS = 200
CACHE_MAX_BYTES = 32 * 1024 * 1024
"""Default size cap of one app's cache directory."""
CACHE_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$")
KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]+$")


class StorageError(ValueError):
    """A key, value or file that breaks the storage limits."""


def _encode(value: JsonValue) -> str:
    try:
        return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise StorageError(f"value is not JSON: {exc}") from exc


async def _nothing_to_flush() -> None:
    return None


class AppStorage:
    """One app's key/value store (``ctx.storage``).

    Values are JSON (``dict``, ``list``, ``str``, numbers, ``bool``, ``None``) and are
    copied on the way in and out. Limits: keys up to 64 characters of letters, digits
    and ``.``, ``_``, ``:``, ``-``; 16 KiB per value; 256 KiB and 200 keys per app.
    """

    def __init__(
        self,
        initial: Mapping[str, str] | None = None,
        *,
        on_change: Callable[[], None] | None = None,
        flusher: Callable[[], Awaitable[None]] = _nothing_to_flush,
    ) -> None:
        self._values: dict[str, str] = dict(initial or {})
        self._changed: set[str] = set()
        self._on_change = on_change
        self._flusher = flusher

    def get(self, key: str, default: JsonValue = None) -> JsonValue:
        raw = self._values.get(key)
        return default if raw is None else json.loads(raw)

    def set(self, key: str, value: JsonValue) -> None:
        """Store ``value`` (written to disk later; nothing happens if it is unchanged)."""
        if len(key) > MAX_KEY_LENGTH or not KEY_PATTERN.fullmatch(key):
            raise StorageError(f"invalid storage key {key!r}")
        encoded = _encode(value)
        if len(encoded.encode()) > MAX_VALUE_BYTES:
            raise StorageError(f"value for {key!r} is over {MAX_VALUE_BYTES} bytes")
        if self._values.get(key) == encoded:
            return
        if key not in self._values and len(self._values) >= MAX_KEYS:
            raise StorageError(f"at most {MAX_KEYS} keys per app")
        old = self._values.get(key)
        self._values[key] = encoded
        if self.size > MAX_APP_BYTES:
            if old is None:
                del self._values[key]
            else:
                self._values[key] = old
            raise StorageError(f"app storage is limited to {MAX_APP_BYTES} bytes")
        self._mark(key)

    def delete(self, key: str) -> bool:
        if self._values.pop(key, None) is None:
            return False
        self._mark(key)
        return True

    def keys(self) -> list[str]:
        return sorted(self._values)

    @property
    def size(self) -> int:
        """Bytes used: keys and encoded values."""
        return sum(len(k.encode()) + len(v.encode()) for k, v in self._values.items())

    async def flush(self) -> None:
        """Write pending changes now."""
        await self._flusher()

    def take_changes(self) -> dict[str, str | None]:
        """For PixelHub: changed keys with their encoded value (None: deleted), once."""
        changed, self._changed = self._changed, set()
        return {key: self._values.get(key) for key in sorted(changed)}

    def restore_changes(self, changes: Mapping[str, str | None]) -> None:
        """For PixelHub: a write failed; keep these keys pending."""
        self._changed |= set(changes)

    def _mark(self, key: str) -> None:
        self._changed.add(key)
        if self._on_change is not None:
            self._on_change()


class AppCache:
    """One app's cache directory (``ctx.cache``): files named with letters, digits and
    ``.``, ``_``, ``-`` (no paths), written atomically, at most ``max_bytes`` in all."""

    def __init__(self, directory: Path, max_bytes: int = CACHE_MAX_BYTES) -> None:
        self.directory = directory
        self.max_bytes = max_bytes

    def path(self, name: str) -> Path:
        if not CACHE_NAME.fullmatch(name) or name in {".", ".."}:
            raise StorageError(f"invalid cache file name {name!r}")
        return self.directory / name

    def read(self, name: str) -> bytes | None:
        try:
            return self.path(name).read_bytes()
        except FileNotFoundError:
            return None

    def age(self, name: str) -> float | None:
        """Seconds since the file was written, or None if it does not exist."""
        try:
            return max(0.0, time.time() - self.path(name).stat().st_mtime)
        except FileNotFoundError:
            return None

    def write(self, name: str, data: bytes) -> None:
        """Replace the file; removes the oldest other files if the cap would be passed."""
        target = self.path(name)
        if len(data) > self.max_bytes:
            raise StorageError(f"{name!r} is larger than the cache ({self.max_bytes} bytes)")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._make_room(len(data), keep=target)
        temporary = target.with_name(f".{name}.tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        temporary.replace(target)

    def delete(self, name: str) -> bool:
        try:
            self.path(name).unlink()
        except FileNotFoundError:
            return False
        return True

    def size(self) -> int:
        return sum(size for _, size, _ in self._files())

    def _files(self) -> list[tuple[Path, int, float]]:
        if not self.directory.is_dir():
            return []
        found = []
        for entry in self.directory.iterdir():
            if entry.is_file() and CACHE_NAME.fullmatch(entry.name):
                stat = entry.stat()
                found.append((entry, stat.st_size, stat.st_mtime))
        return found

    def _make_room(self, incoming: int, *, keep: Path) -> None:
        files = sorted((f for f in self._files() if f[0] != keep), key=lambda f: f[2])
        used = sum(size for _, size, _ in files)
        while files and used + incoming > self.max_bytes:
            oldest, size, _ = files.pop(0)
            oldest.unlink(missing_ok=True)
            used -= size
