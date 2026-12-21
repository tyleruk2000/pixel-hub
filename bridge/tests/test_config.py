from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any, cast

import pytest

from pixelhub_bridge.config import BridgeConfig, default_path

TOKEN = "phsb1_" + "a" * 32


def test_round_trip_and_validation(tmp_path: Path) -> None:
    config = BridgeConfig(server_url="http://pixelhub.local:8080", token=TOKEN)
    assert config.validate() == []
    path = tmp_path / "c" / "config.json"
    config.save(path)
    assert BridgeConfig.load(path) == config
    bad = BridgeConfig(server_url="pixelhub", token="nope", sims=["gt7"], telemetry_hz=100)
    assert len(bad.validate()) == 4


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits do not represent Windows ACLs")
def test_saved_config_is_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    BridgeConfig(token=TOKEN).save(path)
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits and umask")
def test_save_keeps_config_owner_readable_under_restrictive_umask(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    config = BridgeConfig(token=TOKEN)
    previous_umask = os.umask(0o777)
    try:
        config.save(path)
    finally:
        os.umask(previous_umask)
    assert path.stat().st_mode & 0o777 == 0o600
    assert BridgeConfig.load(path) == config


@pytest.mark.skipif(os.name == "nt", reason="Windows total path limits vary")
def test_save_accepts_a_255_byte_filename(tmp_path: Path) -> None:
    path = tmp_path / ("a" * 250 + ".json")
    config = BridgeConfig(token=TOKEN)
    config.save(path)
    assert BridgeConfig.load(path) == config


@pytest.mark.skipif(os.name != "nt", reason="Windows profile path")
def test_windows_config_uses_appdata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert default_path() == tmp_path / "PixelHub" / "Sim Bridge" / "config.json"


@pytest.mark.skipif(os.name == "nt", reason="POSIX creation permissions")
def test_token_file_is_private_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_open = io.open
    inspected = []

    def inspect_open(*args: Any, **kwargs: Any) -> Any:
        stream = original_open(*args, **kwargs)
        if stream.writable():
            mode = os.fstat(stream.fileno()).st_mode & 0o777
            inspected.append(mode)
            if mode != 0o600:
                stream.close()
                pytest.fail(f"token file opened with mode {mode:o} before writing")
        return stream

    monkeypatch.setattr(io, "open", inspect_open)
    previous_umask = os.umask(0)
    try:
        BridgeConfig(token=TOKEN).save(tmp_path / "config.json")
    finally:
        os.umask(previous_umask)
    assert inspected == [0o600]


def test_save_preserves_existing_temp_file(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    existing = path.with_suffix(".tmp")
    existing.write_text("unrelated file", encoding="utf-8")
    config = BridgeConfig(token=TOKEN)
    config.save(path)
    assert existing.read_text(encoding="utf-8") == "unrelated file"
    assert BridgeConfig.load(path) == config


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink creation")
def test_save_does_not_follow_predictable_temp_symlink(tmp_path: Path) -> None:
    victim = tmp_path / "other.json"
    victim.write_text("leave intact", encoding="utf-8")
    path = tmp_path / "config.json"
    path.with_suffix(".tmp").symlink_to(victim)
    config = BridgeConfig(token=TOKEN)
    config.save(path)
    assert victim.read_text(encoding="utf-8") == "leave intact"
    assert BridgeConfig.load(path) == config


def test_serialization_failure_closes_and_removes_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_open = io.open
    streams = []

    def track_open(*args: Any, **kwargs: Any) -> Any:
        stream = original_open(*args, **kwargs)
        streams.append(stream)
        return stream

    monkeypatch.setattr(io, "open", track_open)
    config = BridgeConfig(telemetry_hz=cast(float, object()))
    with pytest.raises(TypeError, match="not JSON serializable"):
        config.save(tmp_path / "config.json")
    assert all(stream.closed for stream in streams)
    assert list(tmp_path.iterdir()) == []


def test_failed_replace_keeps_config_and_removes_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "config.json"
    original = BridgeConfig(token=TOKEN)
    original.save(path)

    def fail_replace(self: Path, target: Path) -> None:
        assert self.parent == target.parent
        raise OSError("replace failed")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        BridgeConfig(token=TOKEN, telemetry_hz=1).save(path)
    assert BridgeConfig.load(path) == original
    assert list(tmp_path.iterdir()) == [path]


def test_successful_save_preserves_new_file_at_temp_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "config.json"
    original_replace = Path.replace

    def replace_and_reuse_temp(source: Path, target: Path) -> Path:
        destination = original_replace(source, target)
        source.write_text("unrelated file", encoding="utf-8")
        return destination

    monkeypatch.setattr(Path, "replace", replace_and_reuse_temp)
    config = BridgeConfig(token=TOKEN)
    config.save(path)
    assert BridgeConfig.load(path) == config
    assert [file.read_text(encoding="utf-8") for file in tmp_path.iterdir() if file != path] == [
        "unrelated file"
    ]
