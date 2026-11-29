"""Per-app storage: limits, the cache directory, batched writes to a real database, and
persistence across a restart of the whole service."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from pixelhub.core.appdata import AppData
from pixelhub.engine import AppServices, Engine
from pixelhub.registry import AppRegistry, InstalledApp
from pixelhub.sdk import AppCache, AppContext, AppPlugin, AppStorage, NoConfig, StorageError
from pixelhub.sdk.storage import MAX_APP_BYTES, MAX_KEYS, MAX_VALUE_BYTES
from pixelhub.store import Store
from tests.apiclient import hub_of, running
from tests.fakes import FakeClock, manifest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pixelhub.config import BootConfig
    from pixelhub.sdk import Canvas, RenderContext

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def test_values_round_trip_as_copies() -> None:
    storage = AppStorage()
    value: dict[str, Any] = {"a": [1, 2], "b": None}
    storage.set("k", value)
    value["a"].append(3)
    assert storage.get("k") == {"a": [1, 2], "b": None}
    assert storage.get("missing", 5) == 5
    assert storage.keys() == ["k"]
    assert storage.delete("k") is True
    assert storage.delete("k") is False


def test_limits() -> None:
    storage = AppStorage()
    with pytest.raises(StorageError, match="key"):
        storage.set("bad key", 1)
    with pytest.raises(StorageError, match="key"):
        storage.set("k" * 65, 1)
    with pytest.raises(StorageError, match="bytes"):
        storage.set("big", "x" * MAX_VALUE_BYTES)
    with pytest.raises(StorageError, match="JSON"):
        storage.set("nan", float("nan"))
    chunk = "x" * (MAX_VALUE_BYTES - 100)
    fits = MAX_APP_BYTES // (len(chunk) + 20)
    for i in range(fits):
        storage.set(f"chunk{i}", chunk)
    with pytest.raises(StorageError, match="limited"):
        storage.set("overflow", chunk)
    assert storage.size <= MAX_APP_BYTES
    small = AppStorage()
    for i in range(MAX_KEYS):
        small.set(f"k{i}", i)
    with pytest.raises(StorageError, match="keys"):
        small.set("one-more", 1)
    small.set("k0", "replacing is fine")


def test_unchanged_values_are_not_marked() -> None:
    changes: list[None] = []
    storage = AppStorage(on_change=lambda: changes.append(None))
    storage.set("k", 1)
    storage.set("k", 1)
    assert len(changes) == 1
    assert storage.take_changes() == {"k": "1"}
    assert storage.take_changes() == {}


def test_cache_names_cap_and_eviction(tmp_path: Path) -> None:
    cache = AppCache(tmp_path / "cache" / "app", max_bytes=100)
    for bad in ("../x", "a/b", ".hidden", "", "x" * 101):
        with pytest.raises(StorageError):
            cache.path(bad)
    assert cache.read("none") is None
    cache.write("one.bin", b"1" * 40)
    cache.write("two.bin", b"2" * 40)
    assert cache.size() == 80
    cache.write("three.bin", b"3" * 40)  # the oldest file goes
    assert cache.read("one.bin") is None
    assert cache.read("three.bin") == b"3" * 40
    assert cache.size() <= 100
    with pytest.raises(StorageError, match="larger"):
        cache.write("huge", b"x" * 101)
    assert (cache.directory.stat().st_mode & 0o777) == 0o700
    assert cache.age("two.bin") is not None
    assert cache.delete("two.bin") is True


async def test_changes_are_written_in_one_batch_after_the_delay(tmp_path: Path) -> None:
    store = Store.open(tmp_path)
    data = AppData(store, tmp_path, lambda: NOW, flush_delay=0.05)
    first, second = data.storage("one"), data.storage("two")
    for i in range(50):
        first.set("count", i)
    second.set("name", "x")
    assert data.writes == 0
    assert store.app_data("one") == {}
    await asyncio.sleep(0.15)
    assert data.writes == 1
    assert store.app_data("one") == {"count": "49"}
    assert store.app_data("two") == {"name": '"x"'}
    second.delete("name")
    await data.close()
    assert data.writes == 2
    assert store.app_data("two") == {}
    store.close()


async def test_an_explicit_flush_writes_now(tmp_path: Path) -> None:
    store = Store.open(tmp_path)
    data = AppData(store, tmp_path, lambda: NOW, flush_delay=3600)
    data.storage("app").set("k", True)
    await data.storage("app").flush()
    assert store.app_data("app") == {"k": "true"}
    await data.close()
    store.close()


class Remembers(AppPlugin[NoConfig]):
    manifest = manifest("remembers")

    async def start(self, ctx: AppContext) -> None:
        ctx.storage.set("starts", int(ctx.storage.get("starts", 0)) + 1)  # type: ignore[arg-type]
        assert ctx.cache is not None
        ctx.cache.write("blob.bin", b"data")

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        del canvas, ctx


async def test_the_engine_flushes_when_an_app_stops(tmp_path: Path) -> None:
    store = Store.open(tmp_path)
    data = AppData(store, tmp_path, lambda: NOW, flush_delay=3600)
    plugin = Remembers(NoConfig())
    registry = AppRegistry({"remembers": InstalledApp(plugin, "builtin")})
    engine = Engine(
        registry, clock=FakeClock(), services=AppServices(storage=data.storage, cache=data.cache)
    )
    await engine.keep_running(["remembers"])
    assert store.app_data("remembers") == {}
    await engine.keep_running([])
    assert store.app_data("remembers") == {"starts": "1"}
    assert (tmp_path / "cache" / "remembers" / "blob.bin").read_bytes() == b"data"
    await engine.shutdown()
    await data.close()
    store.close()


def test_storage_survives_a_restart_and_is_not_in_backups(
    make_boot: Callable[..., BootConfig],
) -> None:
    boot = make_boot()
    with running(boot) as client:
        assert client.post("/api/apps/timers/actions/start", json={}).status_code == 200
        backup = client.get("/api/settings/backup").text
        assert "anchor" not in backup
    with running(boot, logged_in=False) as client:
        stored = hub_of(client).engine.storage("timers").get("timer")
        assert isinstance(stored, dict)
        assert stored["status"] == "running"
