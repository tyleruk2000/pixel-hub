"""A binary without its required library notices must fail packaging."""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "firmware/scripts/firmware_notices.py"


@pytest.mark.parametrize("env", ["esp32s3-hub75", "esp32s3-hub75-octal", "matrixportal-s3-hub75"])
def test_all_hub75_images_include_dma_license(env: str, tmp_path: Path) -> None:
    collect = runpy.run_path(str(SCRIPT))["collect"]
    out = tmp_path / "out"
    for filename in ["WiFiManager/LICENSE", "ArduinoJson/LICENSE.txt"]:
        path = tmp_path / env / filename
        path.parent.mkdir(parents=True)
        path.write_text(filename)
    with pytest.raises(FileNotFoundError, match="HUB75"):
        collect(tmp_path, env, out)
    path = tmp_path / env / "ESP32 HUB75 LED MATRIX PANEL DMA Display" / "LICENSE.txt"
    path.parent.mkdir()
    path.write_text("fixture MIT notice")
    notices = collect(tmp_path, env, out)
    assert len(notices) == 3
    assert (out / "ESP32-HUB75-MatrixPanel-DMA-LICENSE.txt").read_text() == "fixture MIT notice"
    assert (out / "WiFiManager-LICENSE.txt").read_text() == "WiFiManager/LICENSE"
    assert (out / "ArduinoJson-LICENSE.txt").read_text() == "ArduinoJson/LICENSE.txt"
