from __future__ import annotations

import os
from pathlib import Path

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


@pytest.mark.skipif(os.name != "nt", reason="Windows profile path")
def test_windows_config_uses_appdata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert default_path() == tmp_path / "PixelHub" / "Sim Bridge" / "config.json"
