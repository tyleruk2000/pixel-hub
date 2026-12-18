"""Assemble the PixelHub web flasher (static site) into firmware/dist/flasher/.

Inputs (single sources of truth):
  hardware/catalogue/*.yaml          board names, MCU, display, USB, warnings, env
  firmware/.pio/build/<env>/<env>.merged.bin   built images (pio run -e <env>)
  firmware/platformio.ini            firmware version (PIXELHUB_FIRMWARE_VERSION)
  firmware/web-flasher/              index.html, style.css, app.js
  ESP Web Tools 10.5.2 (npm tarball, sha512-verified)  vendored, served same-origin

Usage:
  uv run --no-project --with pyyaml python firmware/scripts/build_flasher_site.py
  [--out DIR] [--esp-web-tools-tgz FILE] [--source-url URL]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FW = ROOT / "firmware"
CATALOGUE = ROOT / "hardware" / "catalogue"

ESP_WEB_TOOLS_VERSION = "10.5.2"
ESP_WEB_TOOLS_URL = (
    f"https://registry.npmjs.org/esp-web-tools/-/esp-web-tools-{ESP_WEB_TOOLS_VERSION}.tgz"
)
ESP_WEB_TOOLS_SHA512 = (
    "i5qsHv1bnrb/9gmKEN7qIaDTMOMy6OctrgFVXStrU2s79erY2Z7IKydveNk0eDhQTarfwyR4eXspOUIF6kYawg=="
)
CHIP_FAMILY = {"ESP32-S3": "ESP32-S3", "ESP32": "ESP32"}
INSTALLABLE = {"compiles", "released"}


def firmware_version() -> str:
    text = (FW / "platformio.ini").read_text()
    m = re.search(r'PIXELHUB_FIRMWARE_VERSION=\\"([^"\\]+)\\"', text)
    if not m:
        sys.exit("PIXELHUB_FIRMWARE_VERSION not found in platformio.ini")
    return m.group(1)


def short(text: str, limit: int = 260) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def warnings_for(b: dict) -> list[str]:
    """Board warnings derived from catalogue fields (no separate list to drift)."""
    out: list[str] = []
    for listing in b.get("purchase_listings") or []:
        c = listing.get("consistency", "")
        if c.lower().startswith("inconsistent"):
            out.append(
                "Check the board before flashing (module marking and revision): " + short(c, 300)
            )
    rev = str(b.get("hardware_revision", ""))
    if rev and rev != "unknown" and ("," in rev or " and " in rev or "V1" in rev):
        out.append("Check your board revision: " + short(rev, 200))
    for lim in b.get("known_limitations") or []:
        if re.search(r"Wi-Fi radio|not recommend|warns|UF2 bootloader", lim):
            out.append(short(lim, 300))
    if b.get("display", {}).get("technology") == "led_matrix":
        out.append(
            "LED panels need their own 5 V supply sized for the panels; never power them from the "
            "board's USB port."
        )
    return out


def display_text(d: dict) -> str:
    tech = {"eink": "E-paper", "lcd": "LCD", "led_matrix": "HUB75 LED matrix"}.get(
        d.get("technology"), d.get("technology", "")
    )
    res = d.get("resolution", "unknown")
    if d.get("technology") == "led_matrix" and res == "unknown":
        res = "panels per build (firmware default 128×64 = 2 × 64×64)"
    size = d.get("size_inch")
    size_s = f'{size}" ' if isinstance(size, (int, float)) else ""
    return f"{size_s}{tech}, {res}, {d.get('colour', '')}".strip(", ")


def fetch_esp_web_tools(tgz: Path | None) -> bytes:
    data = tgz.read_bytes() if tgz else urllib.request.urlopen(ESP_WEB_TOOLS_URL, timeout=60).read()
    digest = base64.b64encode(hashlib.sha512(data).digest()).decode()
    if digest != ESP_WEB_TOOLS_SHA512:
        sys.exit(f"esp-web-tools {ESP_WEB_TOOLS_VERSION}: sha512 mismatch ({digest})")
    return data


def vendor_esp_web_tools(data: bytes, out: Path) -> None:
    dest = out / "vendor" / "esp-web-tools"
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            name = m.name
            if not m.isfile() or ".." in Path(name).parts:
                continue
            if name.startswith("package/dist/web/"):
                rel = name[len("package/dist/web/") :]
                target = dest / rel
            elif name == "package/LICENSE":
                target = out / "licenses" / "esp-web-tools-LICENSE.txt"
            else:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            if src is not None:
                target.write_bytes(src.read())


def write_licenses(out: Path, envs: list[str]) -> None:
    lic = out / "licenses"
    lic.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FW / "LICENSING.md", lic / "LICENSING.md")
    found = {"LICENSING.md": "Which licence each firmware image is under"}
    for env in envs:
        libdeps = FW / ".pio" / "libdeps" / env
        for src, name, what in [
            (
                libdeps / "LovyanGFX" / "license.txt",
                "LovyanGFX-license.txt",
                "LovyanGFX (MIT, BSD-2-Clause)",
            ),
            (libdeps / "GxEPD2" / "LICENSE", "GxEPD2-LICENSE.txt", "GxEPD2 (GPL-3.0)"),
            (
                libdeps / "ESP32 HUB75 LED MATRIX PANEL DMA Display" / "LICENSE.txt",
                "ESP32-HUB75-MatrixPanel-DMA-LICENSE.txt",
                "ESP32-HUB75-MatrixPanel-DMA (MIT)",
            ),
        ]:
            if src.exists():
                shutil.copy2(src, lic / name)
                found[name] = what
    if (lic / "esp-web-tools-LICENSE.txt").exists():
        found["esp-web-tools-LICENSE.txt"] = f"ESP Web Tools {ESP_WEB_TOOLS_VERSION} (Apache-2.0)"
    items = "\n".join(
        f'<li><a href="{html.escape(n)}">{html.escape(n)}</a> — {html.escape(w)}</li>'
        for n, w in found.items()
    )
    (lic / "index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>PixelHub Flasher Licences</title><link rel="stylesheet" href="../style.css">'
        f'<main><section class="panel"><h1 class="label-engraved">Licences</h1><ul class="plain">{items}</ul>'
        '<p class="dim">The CrowPanel 5.79" e-paper image links GxEPD2 and is distributed under GPL-3.0; '
        "its complete source is the PixelHub repository at the commit named in boards.json.</p>"
        '<p><a href="../">Back</a></p></section></main>'
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=FW / "dist" / "flasher")
    ap.add_argument("--build-dir", type=Path, default=FW / ".pio" / "build")
    ap.add_argument("--esp-web-tools-tgz", type=Path)
    ap.add_argument("--source-url", default="")
    args = ap.parse_args()

    source_url = args.source_url
    if not source_url and os.environ.get("GITHUB_REPOSITORY"):
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        source_url = f"{server}/{os.environ['GITHUB_REPOSITORY']}/tree/{os.environ.get('GITHUB_SHA', 'main')}"

    out: Path = args.out
    if out.exists():
        shutil.rmtree(out)
    (out / "manifests").mkdir(parents=True)
    for name in ("index.html", "style.css", "app.js"):
        shutil.copy2(FW / "web-flasher" / name, out / name)

    version = firmware_version()
    boards = []
    built_envs: list[str] = []
    sums: list[str] = []
    for path in sorted(CATALOGUE.glob("*.yaml")):
        b = yaml.safe_load(path.read_text())
        ft = b.get("firmware_target") or {}
        if ft.get("state") in INSTALLABLE and b["status"] in {"planned", "unsupported"}:
            sys.exit(f"{path.name}: an installable firmware target conflicts with {b['status']} status")
        env = ft.get("platformio_env")
        soc = b.get("processor", {}).get("soc", "unknown")
        image = args.build_dir / str(env) / f"{env}.merged.bin"
        entry = {
            "id": b["id"],
            "name": b["model"],
            "manufacturer": b["manufacturer"],
            "status": b["status"],
            "mcu": f"{soc} ({b.get('processor', {}).get('module', 'unknown')})",
            "display": display_text(b.get("display", {})),
            "transport": ft.get("transport", ""),
            "usb": short(b.get("usb", {}).get("interface", ""), 120),
            "download_mode": short(b.get("usb", {}).get("download_mode", ""), 400),
            "env": env if ft.get("state") in INSTALLABLE else None,
            "warnings": warnings_for(b),
            "manifest": None,
            "binary": None,
        }
        if ft.get("state") in INSTALLABLE and image.exists() and soc in CHIP_FAMILY:
            rel_bin = f"firmware/{env}/{env}.merged.bin"
            if env not in built_envs:
                (out / "firmware" / env).mkdir(parents=True)
                shutil.copy2(image, out / rel_bin)
                sums.append(f"{hashlib.sha256(image.read_bytes()).hexdigest()}  {rel_bin}")
                manifest = {
                    "name": f"PixelHub ({env})",
                    "version": version,
                    "new_install_prompt_erase": True,
                    "new_install_improv_wait_time": 20,
                    "builds": [
                        {
                            "chipFamily": CHIP_FAMILY[soc],
                            "parts": [{"path": f"../{rel_bin}", "offset": 0}],
                        }
                    ],
                }
                (out / "manifests" / f"{env}.json").write_text(
                    json.dumps(manifest, indent=2) + "\n"
                )
                built_envs.append(env)
            entry["manifest"] = f"manifests/{env}.json"
            entry["binary"] = rel_bin
        boards.append(entry)

    (out / "boards.json").write_text(
        json.dumps(
            {"firmware_version": version, "source_url": source_url, "boards": boards},
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    vendor_esp_web_tools(fetch_esp_web_tools(args.esp_web_tools_tgz), out)
    write_licenses(out, built_envs)
    (out / ".nojekyll").write_text("")
    print(
        f"flasher site: {out} ({len(built_envs)} installable envs: {', '.join(built_envs) or 'none'})"
    )
    missing = [b["id"] for b in boards if b["env"] and not b["manifest"]]
    if missing:
        print("note: no built image for: " + ", ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
