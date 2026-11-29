from __future__ import annotations

import json
import os
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from pixelhub.scheduler import AutomationSettings
from pixelhub.store import DB_FILENAME, MIGRATIONS, AppRecord, SessionRecord, Store, StoreError
from pixelhub.store.database import connect, prepare_data_dir, schema_version

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

NOW = datetime(2026, 11, 28, 12, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    opened = Store.open(tmp_path / "data")
    yield opened
    opened.close()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_files_are_private_and_wal(tmp_path: Path, store: Store) -> None:
    data = tmp_path / "data"
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    assert stat.S_IMODE((data / DB_FILENAME).stat().st_mode) == 0o600
    store.put_setting("a", 1)
    wal = data / f"{DB_FILENAME}-wal"
    assert wal.exists()
    assert stat.S_IMODE(wal.stat().st_mode) == 0o600


def test_settings_round_trip_and_write_only_on_change(store: Store) -> None:
    assert store.settings() == {}
    assert store.put_setting("display", {"width": 64}) is True
    assert store.put_setting("display", {"width": 64}) is False
    assert store.put_setting("display", {"width": 32}) is True
    assert store.settings() == {"display": {"width": 32}}


def test_unchanged_writes_do_not_touch_the_wal(tmp_path: Path, store: Store) -> None:
    store.put_setting("k", {"v": 1})
    wal = tmp_path / "data" / f"{DB_FILENAME}-wal"
    size = wal.stat().st_size
    for _ in range(20):
        store.put_setting("k", {"v": 1})
        store.put_app("clock", AppRecord(enabled=True, config={}))
        store.put_app("clock", AppRecord(enabled=True, config={}))
    store.put_app("clock", AppRecord(enabled=True, config={}))
    grown = wal.stat().st_size - size
    assert grown < 3 * 4096 * 2  # one real app write, not forty


def test_apps(store: Store) -> None:
    assert store.put_app("clock", AppRecord(enabled=False, config={"color": "#00ff00"}))
    assert not store.put_app("clock", AppRecord(enabled=False, config={"color": "#00ff00"}))
    assert store.apps() == {"clock": AppRecord(enabled=False, config={"color": "#00ff00"})}


def test_replace_configuration_is_atomic(store: Store) -> None:
    store.put_setting("a", 1)
    with pytest.raises(TypeError):
        store.replace_configuration({"a": 2, "b": object()}, {})  # second value cannot be stored
    assert store.settings() == {"a": 1}
    store.replace_configuration({"a": 2}, {"x": AppRecord(enabled=True, config={})})
    assert store.settings() == {"a": 2}
    assert list(store.apps()) == ["x"]


def test_secrets_are_listed_by_name_only(store: Store) -> None:
    store.put_secret("owm.key", "s3cret", NOW)
    store.put_secret("owm.key", "s3cret", NOW + timedelta(hours=1))  # unchanged: keeps date
    [info] = store.secrets()
    assert (info.name, info.updated_at) == ("owm.key", NOW)
    assert store.secret("owm.key") == "s3cret"
    assert store.delete_secret("owm.key") is True
    assert store.delete_secret("owm.key") is False
    assert store.secret("owm.key") is None


def test_admin_and_sessions(store: Store) -> None:
    assert store.password_hash() is None
    store.set_password_hash("scrypt$1", NOW)
    store.set_password_hash("scrypt$2", NOW)
    assert store.password_hash() == "scrypt$2"
    record = SessionRecord("abc", NOW, NOW + timedelta(days=1))
    store.add_session(record)
    assert store.sessions() == [record]
    store.delete_sessions(["abc"])
    store.delete_sessions([])
    assert store.sessions() == []
    store.add_session(record)
    store.clear_admin()
    assert (store.password_hash(), store.sessions()) == (None, [])


def test_reopen_keeps_data(tmp_path: Path) -> None:
    first = Store.open(tmp_path / "d")
    first.put_setting("x", [1, 2])
    first.close()
    second = Store.open(tmp_path / "d")
    assert second.settings() == {"x": [1, 2]}
    second.close()


def test_migrations_run_forward_once(tmp_path: Path) -> None:
    db = prepare_data_dir(tmp_path / "m")
    conn = connect(db, MIGRATIONS[:1])
    assert schema_version(conn) == 1
    conn.execute("INSERT INTO settings VALUES ('k', '1')")
    conn.close()
    extra = (*MIGRATIONS[:1], "ALTER TABLE settings ADD COLUMN note TEXT;")
    conn = connect(db, extra)
    assert schema_version(conn) == 2
    assert conn.execute("SELECT key, note FROM settings").fetchall() == [("k", None)]
    conn.close()
    conn = connect(db, extra)  # already current: nothing to do
    assert schema_version(conn) == 2
    conn.close()


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    db = prepare_data_dir(tmp_path / "m")
    broken = (*MIGRATIONS, "CREATE TABLE ok (x);\nCREATE TABLE settings (x);")
    with pytest.raises(StoreError, match="not a usable"):
        connect(db, broken)
    conn = connect(db)
    assert schema_version(conn) == len(MIGRATIONS)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'ok'").fetchall() == []
    conn.close()


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    db = prepare_data_dir(tmp_path / "n")
    conn = sqlite3.connect(db)
    conn.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    conn.close()
    with pytest.raises(StoreError, match="newer than this PixelHub supports"):
        Store.open(tmp_path / "n")


def test_corrupt_file_is_a_clear_error(tmp_path: Path) -> None:
    data = tmp_path / "c"
    data.mkdir()
    (data / DB_FILENAME).write_bytes(b"this is not sqlite" * 100)
    with pytest.raises(StoreError, match="not a usable PixelHub database"):
        Store.open(data)


def test_unwritable_location(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(StoreError, match="cannot create data directory"):
        Store.open(blocker / "data")


@pytest.mark.parametrize(
    ("rotation", "selected", "default"),
    [
        (
            {"enabled": True, "default_dwell_s": 20, "items": [{"app": "weather"}]},
            {"app": "clock"},
            {"kind": "playlist", "playlist": "default"},
        ),
        (
            {"enabled": False, "default_dwell_s": 20, "items": [{"app": "weather"}]},
            {"app": "metar"},
            {"kind": "app", "app": "metar"},
        ),
    ],
)
def test_old_rotation_playlist_becomes_the_default_playlist(
    tmp_path: Path, rotation: dict[str, object], selected: dict[str, str], default: object
) -> None:
    """Installs from before Phase 5 keep their playlist as "Default" (schema version 2)."""
    db = prepare_data_dir(tmp_path / "old")
    conn = connect(db, MIGRATIONS[:1])
    conn.execute("INSERT INTO settings VALUES ('rotation', ?)", (json.dumps(rotation),))
    conn.execute("INSERT INTO settings VALUES ('selected', ?)", (json.dumps(selected),))
    conn.execute("INSERT INTO settings VALUES ('display', '{\"brightness\":40}')")
    conn.close()
    store = Store.open(tmp_path / "old")
    settings = store.settings()
    store.close()
    assert set(settings) == {"automation", "display"}
    automation = AutomationSettings.model_validate(settings["automation"])
    (playlist,) = automation.playlists
    assert (playlist.id, playlist.name, playlist.default_dwell_s) == ("default", "Default", 20)
    assert [i.app for i in playlist.items] == ["weather"]
    assert automation.default.model_dump() == default


def test_new_install_has_no_automation_document(store: Store) -> None:
    assert "automation" not in store.settings()  # defaults apply until the first save
