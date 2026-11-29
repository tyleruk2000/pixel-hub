from __future__ import annotations

from pathlib import Path

from pixelhub_bridge.config import BridgeConfig

TOKEN = "phsb1_" + "a" * 32


def test_round_trip_and_validation(tmp_path: Path) -> None:
    config = BridgeConfig(server_url="http://pixelhub.local:8080", token=TOKEN)
    assert config.validate() == []
    path = tmp_path / "c" / "config.json"
    config.save(path)
    assert BridgeConfig.load(path) == config
    assert path.stat().st_mode & 0o777 == 0o600
    bad = BridgeConfig(server_url="pixelhub", token="nope", sims=["gt7"], telemetry_hz=100)
    assert len(bad.validate()) == 4
