"""Opening the SQLite file: permissions, pragmas and forward-only schema migrations."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections.abc import Callable
from typing import TYPE_CHECKING

from pixelhub.store.legacy import automation_from_rotation

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

log = logging.getLogger(__name__)

DB_FILENAME = "pixelhub.db"
DIR_MODE = 0o700
FILE_MODE = 0o600

Migration = str | Callable[[sqlite3.Connection], None]
"""An SQL script, or a function run inside the migration's transaction (data changes)."""


def _automation_from_rotation(conn: sqlite3.Connection) -> None:
    """2: the single rotation playlist and manual selection become the automation document."""
    rows = dict(
        conn.execute("SELECT key, value FROM settings WHERE key IN ('rotation', 'selected')")
    )
    if not rows:
        return  # a new install: the defaults apply
    old = {key: json.loads(value) for key, value in rows.items()}
    converted = automation_from_rotation(old.get("rotation"), old.get("selected"))
    document = json.dumps(converted, separators=(",", ":"), sort_keys=True)
    conn.execute(
        "INSERT INTO settings (key, value) VALUES ('automation', ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (document,),
    )
    conn.execute("DELETE FROM settings WHERE key IN ('rotation', 'selected')")


def _display_targets(conn: sqlite3.Connection) -> None:
    """3: display targets. The main display keeps its settings (``display``, ``panel``,
    automation) unchanged: they are the ``main`` target, whose name defaults to "Main
    display". Other targets and their device tokens get tables."""
    conn.execute(
        "CREATE TABLE targets ("
        " id TEXT PRIMARY KEY, position INTEGER NOT NULL, document TEXT NOT NULL"
        ") WITHOUT ROWID"
    )
    conn.execute(
        "CREATE TABLE device_tokens ("
        " target_id TEXT PRIMARY KEY REFERENCES targets (id) ON DELETE CASCADE,"
        " token_hash TEXT NOT NULL UNIQUE,"
        " device_key TEXT NOT NULL UNIQUE,"
        " paired_at TEXT NOT NULL,"
        " collected_from TEXT NOT NULL"
        ") WITHOUT ROWID"
    )


APP_DATA_TABLE = """
CREATE TABLE app_data (
    app_id     TEXT NOT NULL,
    key        TEXT NOT NULL,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (app_id, key)
) WITHOUT ROWID;
"""
"""4: per-app persistent storage (``ctx.storage``); app state, not settings."""


DASHBOARDS_TABLES = """
CREATE TABLE dashboards (
    id       TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    document TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE dashboard_tokens (
    dashboard_id TEXT PRIMARY KEY REFERENCES dashboards (id) ON DELETE CASCADE,
    token_hash   TEXT NOT NULL UNIQUE,
    control      INTEGER NOT NULL CHECK (control IN (0, 1)),
    created_at   TEXT NOT NULL
) WITHOUT ROWID;
"""
"""5: browser dashboards (``pixelhub.dashboards``) and their display-link token hashes."""


MIGRATIONS: tuple[Migration, ...] = (
    # 1: initial schema
    """
    CREATE TABLE settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE apps (
        app_id  TEXT PRIMARY KEY,
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
        config  TEXT NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE secrets (
        name       TEXT PRIMARY KEY,
        value      TEXT NOT NULL,
        updated_at TEXT NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE admin (
        id            INTEGER PRIMARY KEY CHECK (id = 1),
        password_hash TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    );
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    ) WITHOUT ROWID;
    """,
    _automation_from_rotation,
    _display_targets,
    APP_DATA_TABLE,
    DASHBOARDS_TABLES,
    # 6: Retire human passwords. Keep onboarding completion separate from device,
    # bridge and integration credentials, which are unaffected by this migration.
    """
    INSERT OR REPLACE INTO settings (key, value)
        SELECT 'setup_complete', 'true' FROM admin WHERE id = 1;
    DROP TABLE admin;
    """,
)
"""``MIGRATIONS[n]`` upgrades schema version ``n`` to ``n + 1``. Append only; never edit."""


class StoreError(Exception):
    """The database cannot be opened, is corrupt, or is from a newer PixelHub."""


def _restrict(path: Path, mode: int) -> None:
    """Best-effort permission tightening; POSIX only (Windows uses ACLs)."""
    if os.name == "nt":
        return
    try:
        path.chmod(mode)
    except OSError as exc:
        log.warning("cannot set permissions %o on %s: %s", mode, path, exc)


def prepare_data_dir(data_dir: Path) -> Path:
    """Create ``data_dir`` (private to this user) and the database file; return its path."""
    try:
        data_dir.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
    except OSError as exc:
        raise StoreError(f"cannot create data directory {data_dir}: {exc}") from exc
    _restrict(data_dir, DIR_MODE)
    db_path = data_dir / DB_FILENAME
    if not db_path.exists():
        try:
            # Create it with 0600 up front; SQLite gives -wal/-shm the same mode.
            os.close(os.open(db_path, os.O_CREAT | os.O_WRONLY, FILE_MODE))
        except OSError as exc:
            raise StoreError(f"cannot create {db_path}: {exc}") from exc
    _restrict(db_path, FILE_MODE)
    return db_path


def connect(db_path: Path, migrations: Sequence[Migration] = MIGRATIONS) -> sqlite3.Connection:
    """Open ``db_path`` in WAL mode and bring its schema up to date."""
    try:
        conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
    except sqlite3.Error as exc:
        raise StoreError(f"cannot open {db_path}: {exc}") from exc
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA journal_mode = WAL")
        # In WAL mode NORMAL never corrupts the database; a power cut can lose only the
        # last commits. It avoids an fsync per write, which matters on SD cards.
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
        migrate(conn, migrations)
    except sqlite3.DatabaseError as exc:
        conn.close()
        raise StoreError(f"{db_path} is not a usable PixelHub database: {exc}") from exc
    except StoreError:
        conn.close()
        raise
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    version: int = conn.execute("PRAGMA user_version").fetchone()[0]
    return version


def migrate(conn: sqlite3.Connection, migrations: Sequence[Migration]) -> None:
    """Apply each pending migration in its own transaction."""
    current = schema_version(conn)
    if current > len(migrations):
        raise StoreError(
            f"database schema version {current} is newer than this PixelHub supports "
            f"({len(migrations)}); upgrade PixelHub or restore a backup"
        )
    for version in range(current, len(migrations)):
        target = version + 1
        conn.execute("BEGIN IMMEDIATE")
        try:
            step = migrations[version]
            if isinstance(step, str):
                for statement in _statements(step):
                    conn.execute(statement)
            else:
                step(conn)
            conn.execute(f"PRAGMA user_version = {target:d}")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        log.info("database schema migrated to version %d", target)


def _statements(script: str) -> list[str]:
    """Split a migration script into statements (``executescript`` would auto-commit)."""
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statements.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        raise StoreError(f"incomplete SQL statement in migration: {buffer.strip()[:60]!r}")
    return statements
