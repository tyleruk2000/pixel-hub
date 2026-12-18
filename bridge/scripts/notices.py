"""Collect original licence files from the locked environment used to freeze the bridge."""

from __future__ import annotations

import argparse
import sys
import sysconfig
from importlib.metadata import distribution
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

# Distribution names differ from their imports. Check the actual archive listing.
RUNTIME = {
    "pixelhub-sim-bridge": "pixelhub_bridge",
    "pyirsdk": "irsdk",
    "PyYAML": "yaml",
    "websockets": "websockets",
}


def check_modules(lines: Iterable[str]) -> None:
    names = {line.strip().split(".")[0] for line in lines}
    if "zeroconf" in names:
        msg = "Optional zeroconf must stay out of the frozen bridge"
        raise ValueError(msg)
    missing = set(RUNTIME.values()) - names
    if missing:
        msg = f"Missing runtime modules in the frozen bridge: {sorted(missing)}"
        raise ValueError(msg)


def licence_file(files: Iterable[Path]) -> Path:
    for path in files:
        if (
            path.name.upper() in {"LICENSE", "LICENSE.TXT", "COPYING.TXT"}
            and path.is_file()
            and path.read_bytes().strip()
        ):
            return path
    msg = "Missing or empty licence file"
    raise ValueError(msg)


def collect() -> dict[str, bytes]:
    python = licence_file(
        [Path(sys.base_prefix) / "LICENSE.txt", Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"]
    )
    texts = {f"Python-{sys.version.split()[0]}.txt": python.read_bytes()}
    for name in (*RUNTIME, "PyInstaller"):
        dist = distribution(name)
        paths = (Path(f.locate()) for f in dist.files or () if f.parts[0].endswith(".dist-info"))
        texts[f"{name}-{dist.version}.txt"] = licence_file(paths).read_bytes()
    return texts


def distribute(root: Path, texts: dict[str, bytes], *, check: bool) -> None:
    executable = root / "pixelhub-sim-bridge.exe"
    if not executable.is_file() or not executable.stat().st_size:
        msg = "Missing bridge executable"
        raise ValueError(msg)
    notices = root / "notices"
    if not check:
        notices.mkdir(exist_ok=True)
        for name, text in texts.items():
            (notices / name).write_bytes(text)

    expected = {executable, *(notices / name for name in texts)}
    if {p for p in root.rglob("*") if p.is_file()} != expected:
        msg = "Unexpected bridge artifact inventory"
        raise ValueError(msg)
    for name, text in texts.items():
        if (notices / name).read_bytes() != text:
            msg = f"Incorrect notice: {name}"
            raise ValueError(msg)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("listing", type=Path, help="pyi-archive_viewer -b -r output")
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--check", action="store_true", help="Verify a downloaded artifact")
    args = parser.parse_args()
    check_modules(args.listing.read_text(encoding="utf-8-sig").splitlines())
    distribute(args.artifact, collect(), check=args.check)
