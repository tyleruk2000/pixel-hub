"""Collect the same required licence texts for CI binaries and the local flasher."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

COMMON = (
    ("ArduinoJson/LICENSE.txt", "ArduinoJson-LICENSE.txt", "ArduinoJson (MIT)"),
    ("WiFiManager/LICENSE", "WiFiManager-LICENSE.txt", "WiFiManager (MIT)"),
)
HUB75 = (
    "ESP32 HUB75 LED MATRIX PANEL DMA Display/LICENSE.txt",
    "ESP32-HUB75-MatrixPanel-DMA-LICENSE.txt",
    "ESP32-HUB75-MatrixPanel-DMA (MIT)",
)
EXTRA = {
    "esp32s3-hub75": (HUB75,),
    "esp32s3-hub75-octal": (HUB75,),
    "matrixportal-s3-hub75": (HUB75,),
    "crowpanel-579-epaper": (("GxEPD2/LICENSE", "GxEPD2-LICENSE.txt", "GxEPD2 (GPL-3.0)"),),
    "crowpanel-50-hmi": (
        ("LovyanGFX/license.txt", "LovyanGFX-license.txt", "LovyanGFX (MIT, BSD-2-Clause)"),
    ),
    "esp32s3-ssd1306": (),
    "t-display-s3-amoled": (),
}


def collect(libdeps: Path, env: str, destination: Path) -> dict[str, str]:
    if env not in EXTRA:
        raise ValueError(f"Review the licence requirements for new target {env}")
    destination.mkdir(parents=True, exist_ok=True)
    notices = {}
    for path, name, description in (*COMMON, *EXTRA[env]):
        source = libdeps / env / path
        if not source.is_file() or not source.stat().st_size:
            raise FileNotFoundError(f"Missing required firmware notice: {source}")
        shutil.copyfile(source, destination / name)
        notices[name] = description
    if env == "t-display-s3-amoled":
        name = "LilyGO-MIT.md"
        source = Path(__file__).resolve().parents[1] / "src/boards/oled/THIRD_PARTY.md"
        shutil.copyfile(source, destination / name)
        notices[name] = "LilyGO panel reference (MIT)"
    return notices


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env", choices=sorted(EXTRA))
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    collect(Path(__file__).resolve().parents[1] / ".pio/libdeps", args.env, args.destination)
