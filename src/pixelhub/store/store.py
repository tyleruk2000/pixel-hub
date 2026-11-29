"""Typed access to the PixelHub database.

Methods are synchronous and thread-safe (one connection behind a lock); async
callers run writes with ``asyncio.to_thread``. Writes happen only when a value
actually changes, and nothing is written periodically, to spare SD cards.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from pixelhub.store.database import StoreError, connect, prepare_data_dir

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from contextlib import AbstractContextManager
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class AppRecord:
    enabled: bool
    config: dict[str, Any]


@dataclass(frozen=True, slots=True)
class SecretInfo:
    name: str
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class TargetRecord:
    id: str
    document: dict[str, Any]
    """The ``StoredTarget`` as JSON (validated by the caller)."""


@dataclass(frozen=True, slots=True)
class DeviceToken:
    """A paired device's credential: only the SHA-256 of its token is ever stored."""

    target_id: str
    token_hash: str
    device_key: str
    paired_at: datetime
    collected_from: str


@dataclass(frozen=True, slots=True)
class SessionRecord:
    token_hash: str
    created_at: datetime
    expires_at: datetime


def _dumps(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


class Store:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._lock = threading.Lock()

    @classmethod
    def open(cls, data_dir: Path) -> Store:
        return cls(connect(prepare_data_dir(data_dir)))

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _locked(self) -> AbstractContextManager[sqlite3.Connection]:
        return _Transaction(self._conn, self._lock)

    def _query(self, sql: str, params: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            try:
                cursor = self._conn.execute(sql, params)
                cursor.row_factory = sqlite3.Row
                return cursor.fetchall()
            except sqlite3.Error as exc:
                raise StoreError(f"database read failed: {exc}") from exc

    # -- settings: one JSON document per key ---------------------------------------------

    def settings(self) -> dict[str, Any]:
        """Every stored setting, JSON-decoded (the caller validates each one)."""
        rows = self._query("SELECT key, value FROM settings")
        return {row["key"]: json.loads(row["value"]) for row in rows}

    def put_setting(self, key: str, value: object) -> bool:
        """Store ``value`` under ``key``; returns False (and writes nothing) if unchanged."""
        with self._locked() as conn:
            return _upsert_setting(conn, key, value)

    # -- apps ----------------------------------------------------------------------------

    def apps(self) -> dict[str, AppRecord]:
        return {
            row["app_id"]: AppRecord(bool(row["enabled"]), json.loads(row["config"]))
            for row in self._query("SELECT * FROM apps")
        }

    def put_app(self, app_id: str, record: AppRecord) -> bool:
        with self._locked() as conn:
            return _upsert_app(conn, app_id, record)

    # -- per-app storage (ctx.storage): app state, never in backups ----------------------

    def app_data(self, app_id: str) -> dict[str, str]:
        """The app's stored keys with their JSON-encoded values."""
        rows = self._query("SELECT key, value FROM app_data WHERE app_id = ?", (app_id,))
        return {row["key"]: row["value"] for row in rows}

    def put_app_data(self, changes: Mapping[str, Mapping[str, str | None]], now: datetime) -> None:
        """Write ``{app_id: {key: json or None to delete}}`` in one transaction."""
        stamp = now.isoformat()
        with self._locked() as conn:
            for app_id, values in changes.items():
                for key, value in values.items():
                    if value is None:
                        conn.execute(
                            "DELETE FROM app_data WHERE app_id = ? AND key = ?", (app_id, key)
                        )
                    else:
                        conn.execute(
                            "INSERT INTO app_data (app_id, key, value, updated_at) "
                            "VALUES (?, ?, ?, ?) ON CONFLICT (app_id, key) DO UPDATE SET "
                            "value = excluded.value, updated_at = excluded.updated_at",
                            (app_id, key, value, stamp),
                        )

    # -- configuration as a whole (restore) ----------------------------------------------

    def replace_configuration(
        self,
        settings: Mapping[str, object],
        apps: Mapping[str, AppRecord],
        targets: Sequence[TargetRecord] | None = None,
    ) -> None:
        """Write the given settings and app records in one transaction; with ``targets``,
        those replace every stored target (tokens of targets that remain are kept)."""
        with self._locked() as conn:
            for key, value in settings.items():
                _upsert_setting(conn, key, value)
            for app_id, record in apps.items():
                _upsert_app(conn, app_id, record)
            if targets is not None:
                keep = [t.id for t in targets]
                marks = ",".join("?" * len(keep))
                conn.execute(f"DELETE FROM targets WHERE id NOT IN ({marks})", keep)  # noqa: S608 - placeholders only
                for position, target in enumerate(targets):
                    _upsert_target(conn, target, position)

    # -- display targets -----------------------------------------------------------------

    def targets(self) -> list[TargetRecord]:
        rows = self._query("SELECT id, document FROM targets ORDER BY position, id")
        return [TargetRecord(r["id"], json.loads(r["document"])) for r in rows]

    def put_target(self, target: TargetRecord) -> bool:
        """Insert (at the end) or update a target; False if nothing changed."""
        with self._locked() as conn:
            row = conn.execute("SELECT position FROM targets WHERE id = ?", (target.id,)).fetchone()
            if row is None:
                last = conn.execute("SELECT MAX(position) FROM targets").fetchone()[0]
                position = 0 if last is None else int(last) + 1
            else:
                position = int(row[0])
            return _upsert_target(conn, target, position)

    def delete_target(self, target_id: str) -> bool:
        """Delete a target and its device token."""
        with self._locked() as conn:
            return conn.execute("DELETE FROM targets WHERE id = ?", (target_id,)).rowcount > 0

    def delete_target_app_data(self, target_id: str) -> None:
        """Forget a removed display's private app storage (ordinary app ids contain no dot)."""
        with self._locked() as conn:
            conn.execute("DELETE FROM app_data WHERE app_id GLOB ?", (f"{target_id}.*",))

    def device_tokens(self) -> list[DeviceToken]:
        return [
            DeviceToken(
                r["target_id"],
                r["token_hash"],
                r["device_key"],
                datetime.fromisoformat(r["paired_at"]),
                r["collected_from"],
            )
            for r in self._query("SELECT * FROM device_tokens")
        ]

    def pair_device(self, target: TargetRecord, token: DeviceToken) -> None:
        """Store a newly paired device's target and token hash together."""
        with self._locked() as conn:
            last = conn.execute("SELECT MAX(position) FROM targets").fetchone()[0]
            row = conn.execute("SELECT position FROM targets WHERE id = ?", (target.id,)).fetchone()
            position = int(row[0]) if row else (0 if last is None else int(last) + 1)
            _upsert_target(conn, target, position)
            conn.execute("DELETE FROM device_tokens WHERE target_id = ?", (token.target_id,))
            conn.execute(
                "INSERT INTO device_tokens VALUES (?, ?, ?, ?, ?)",
                (
                    token.target_id,
                    token.token_hash,
                    token.device_key,
                    token.paired_at.isoformat(),
                    token.collected_from,
                ),
            )

    def set_token_collector(self, target_id: str, address: str) -> None:
        with self._locked() as conn:
            conn.execute(
                "UPDATE device_tokens SET collected_from = ? WHERE target_id = ?",
                (address, target_id),
            )

    def delete_token(self, target_id: str) -> bool:
        with self._locked() as conn:
            cursor = conn.execute("DELETE FROM device_tokens WHERE target_id = ?", (target_id,))
            return cursor.rowcount > 0

    # -- secrets -------------------------------------------------------------------------

    def secrets(self) -> list[SecretInfo]:
        rows = self._query("SELECT name, updated_at FROM secrets ORDER BY name")
        return [SecretInfo(r["name"], datetime.fromisoformat(r["updated_at"])) for r in rows]

    def secret(self, name: str) -> str | None:
        rows = self._query("SELECT value FROM secrets WHERE name = ?", (name,))
        return str(rows[0]["value"]) if rows else None

    def put_secret(self, name: str, value: str, now: datetime) -> None:
        with self._locked() as conn:
            conn.execute(
                "INSERT INTO secrets (name, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT (name) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at WHERE value IS NOT excluded.value",
                (name, value, now.isoformat()),
            )

    def delete_secret(self, name: str) -> bool:
        with self._locked() as conn:
            return conn.execute("DELETE FROM secrets WHERE name = ?", (name,)).rowcount > 0

    # -- admin credentials and sessions --------------------------------------------------

    def password_hash(self) -> str | None:
        rows = self._query("SELECT password_hash FROM admin WHERE id = 1")
        return str(rows[0]["password_hash"]) if rows else None

    def set_password_hash(self, password_hash: str, now: datetime) -> None:
        with self._locked() as conn:
            conn.execute(
                "INSERT INTO admin (id, password_hash, updated_at) VALUES (1, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET password_hash = excluded.password_hash, "
                "updated_at = excluded.updated_at",
                (password_hash, now.isoformat()),
            )

    def clear_admin(self) -> None:
        """Forget the admin password and every session: the next start runs setup again."""
        with self._locked() as conn:
            conn.execute("DELETE FROM admin")
            conn.execute("DELETE FROM sessions")

    def sessions(self) -> list[SessionRecord]:
        return [
            SessionRecord(
                r["token_hash"],
                datetime.fromisoformat(r["created_at"]),
                datetime.fromisoformat(r["expires_at"]),
            )
            for r in self._query("SELECT * FROM sessions")
        ]

    def add_session(self, record: SessionRecord) -> None:
        with self._locked() as conn:
            conn.execute(
                "INSERT INTO sessions (token_hash, created_at, expires_at) VALUES (?, ?, ?)",
                (record.token_hash, record.created_at.isoformat(), record.expires_at.isoformat()),
            )

    def delete_sessions(self, token_hashes: Iterable[str]) -> None:
        hashes = [(h,) for h in token_hashes]
        if not hashes:
            return
        with self._locked() as conn:
            conn.executemany("DELETE FROM sessions WHERE token_hash = ?", hashes)


def _upsert_setting(conn: sqlite3.Connection, key: str, value: object) -> bool:
    cursor = conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value "
        "WHERE value IS NOT excluded.value",
        (key, _dumps(value)),
    )
    return cursor.rowcount > 0


def _upsert_target(conn: sqlite3.Connection, target: TargetRecord, position: int) -> bool:
    cursor = conn.execute(
        "INSERT INTO targets (id, position, document) VALUES (?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET position = excluded.position, "
        "document = excluded.document "
        "WHERE position IS NOT excluded.position OR document IS NOT excluded.document",
        (target.id, position, _dumps(target.document)),
    )
    return cursor.rowcount > 0


def _upsert_app(conn: sqlite3.Connection, app_id: str, record: AppRecord) -> bool:
    cursor = conn.execute(
        "INSERT INTO apps (app_id, enabled, config) VALUES (?, ?, ?) "
        "ON CONFLICT (app_id) DO UPDATE SET enabled = excluded.enabled, config = excluded.config "
        "WHERE enabled IS NOT excluded.enabled OR config IS NOT excluded.config",
        (app_id, int(record.enabled), _dumps(record.config)),
    )
    return cursor.rowcount > 0


class _Transaction:
    """Hold the lock and run the body in ``BEGIN IMMEDIATE`` ... ``COMMIT``/``ROLLBACK``."""

    def __init__(self, conn: sqlite3.Connection, lock: threading.Lock) -> None:
        self._conn = conn
        self._lock = lock

    def __enter__(self) -> sqlite3.Connection:
        self._lock.acquire()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            self._lock.release()
            raise StoreError(f"database write failed: {exc}") from exc
        return self._conn

    def __exit__(self, exc_type: type[BaseException] | None, exc: object, tb: object) -> None:
        try:
            if exc_type is None:
                self._conn.execute("COMMIT")
            else:
                self._conn.execute("ROLLBACK")
        except sqlite3.Error as error:
            raise StoreError(f"database write failed: {error}") from error
        finally:
            self._lock.release()
        if isinstance(exc, sqlite3.Error):
            raise StoreError(f"database write failed: {exc}") from exc
