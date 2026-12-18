"""Build the complete PixelHub wheel in a private stage, then test a clean installation."""

from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
STATIC = "pixelhub/web/static/"
FILES = {"LICENSE", "README.md", "pyproject.toml", "uv.lock"}
UI_FILES = {
    "package.json",
    "package-lock.json",
    "index.html",
    "vite.config.ts",
    "playwright.config.ts",
    "tsconfig.app.json",
    "tsconfig.json",
    "tsconfig.node.json",
}
SUFFIXES = {".py", ".json", ".gz", ".typed", ".bdf", ".bin", ".ttf", ".txt", ".md"}


def included(path: Path) -> bool:
    if path.is_absolute() or ".." in path.parts or any(part.startswith(".") for part in path.parts):
        return False
    if path.as_posix() in FILES:
        return True
    if path.is_relative_to("frontend"):
        return path.parts[1:2] in (("src",), ("public",), ("dev",), ("e2e",)) or (
            path.parent == Path("frontend") and path.name in UI_FILES
        )
    return (
        path.is_relative_to("src/pixelhub")
        and not path.is_relative_to("src/pixelhub/web/static")
        and path.suffix in SUFFIXES
    )


def stage_source(archive: Path, stage: Path) -> None:
    """Read a single committed snapshot, never a build or dirty working copy."""
    with ZipFile(archive) as snapshot:
        for name in snapshot.namelist():
            path = Path(name)
            if name.endswith("/") or not included(path):
                continue
            destination = stage / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(snapshot.read(name))


def check_wheel(wheel: Path, expected: set[str]) -> None:
    """Require source resources, the entire fresh UI and working index links."""
    with ZipFile(wheel) as archive:
        members = set(archive.namelist())
        missing = (expected | {STATIC + "index.html"}) - members
        if missing:
            raise ValueError(f"Wheel is missing {sorted(missing)}")
        unexpected = {name for name in members - expected if ".dist-info/" not in name}
        if unexpected:
            raise ValueError(f"Unexpected files in wheel: {sorted(unexpected)}")
        index = archive.read(STATIC + "index.html").decode()
        assets = re.findall(r'(?:src|href)="/([^"]+)"', index)
        for suffix in (".js", ".css"):
            if not any(ref.startswith("assets/") and ref.endswith(suffix) for ref in assets):
                raise ValueError(f"Expected production {suffix} bundle")
        for path in assets:
            if STATIC + path not in members or not archive.getinfo(STATIC + path).file_size:
                raise ValueError(f"Index references missing asset {path}")


def run(cwd: Path, *args: str) -> None:
    subprocess.run(args, cwd=cwd, check=True)  # noqa: S603 - explicit executable and argument vector


def smoke(wheel: Path, stage: Path, work: Path, flags: list[str]) -> None:
    """Resolve only the runtime lock, then install the wheel with no source fallback."""
    env = work / "isolated"
    bin_dir = env / ("Scripts" if os.name == "nt" else "bin")
    python = str(bin_dir / ("python.exe" if os.name == "nt" else "python"))
    requirements = work / "requirements.txt"
    run(
        stage,
        "uv",
        "export",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "--no-header",
        "--no-annotate",
        "--quiet",
        "--output-file",
        str(requirements),
        *flags,
    )
    run(work, "uv", "venv", "--python", sys.executable, str(env), *flags)
    run(
        work,
        "uv",
        "pip",
        "install",
        "--python",
        python,
        "--require-hashes",
        "-r",
        str(requirements),
        *flags,
    )
    run(work, "uv", "pip", "install", "--python", python, "--no-deps", "--offline", str(wheel))
    run(work, "uv", "pip", "check", "--python", python, "--offline")
    run(work, python, "-I", str(ROOT / "scripts" / "release_smoke.py"))
    cli = bin_dir / ("pixelhub.exe" if os.name == "nt" else "pixelhub")
    run(
        work,
        str(cli),
        "--data-dir",
        str(work / "data"),
        "render",
        "--app",
        "clock",
        "--out",
        str(work / "clock.png"),
        "--at",
        "2026-01-02T12:00:00Z",
    )


def check_flasher(root: Path) -> None:
    """Refuse partial builds, including a catalogue without any installable targets."""
    data = json.loads((root / "boards.json").read_text(encoding="utf-8"))
    boards = [b for b in data["boards"] if b["env"]]
    if not boards:
        raise ValueError("No installable targets")
    required = [
        "index.html",
        "app.js",
        "style.css",
        "vendor/esp-web-tools/install-button.js",
        "licenses/index.html",
        "licenses/esp-web-tools-LICENSE.txt",
    ]
    sums = (root / "SHA256SUMS").read_text().splitlines()
    for board in boards:
        env = board["env"]
        image = f"firmware/{env}/{env}.merged.bin"
        manifest = f"manifests/{env}.json"
        if board["binary"] != image or board["manifest"] != manifest:
            raise ValueError(f"Missing flasher target {env}")
        required.extend([image, manifest])
        digest = hashlib.sha256((root / image).read_bytes()).hexdigest()
        if f"{digest}  {image}" not in sums:
            raise ValueError(f"Wrong firmware checksum for {env}")
    for name in required:
        if not (root / name).is_file() or not (root / name).stat().st_size:
            raise ValueError(f"Missing flasher asset {name}")


def firmware_args(project: Path) -> list[str]:
    """Compile each board in the committed project, excluding host tests."""
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(project.read_text(encoding="utf-8"))
    args: list[str] = []
    for section in config.sections():
        if section.startswith("env:") and section != "env:native":
            args.extend(("-e", section.removeprefix("env:")))
    if not args:
        raise ValueError("No firmware environments found")
    return args


def build_flasher(work: Path, stage: Path, revision: str) -> None:
    """Rebuild from the same commit as the UI, never from local firmware/dist."""
    archive = work / "boards.zip"
    run(
        ROOT,
        "git",
        "archive",
        "--format=zip",
        f"--output={archive}",
        revision,
        "--",
        "firmware",
        "hardware/catalogue",
    )
    with ZipFile(archive) as sources:
        sources.extractall(work)
    target = stage / "src" / STATIC / "flasher"
    run(
        work / "firmware",
        "uv",
        "run",
        "--no-project",
        "--with",
        "platformio==6.2.0",
        "pio",
        "run",
        *firmware_args(work / "firmware" / "platformio.ini"),
    )
    run(
        work,
        "uv",
        "run",
        "--no-project",
        "--with",
        "pyyaml",
        "python",
        "firmware/scripts/build_flasher_site.py",
        "--out",
        str(target),
        "--source-url",
        f"https://github.com/tyleruk2000/pixel-hub/tree/{revision}",
    )
    (target / ".nojekyll").unlink()
    check_flasher(target)


def build(work: Path, *, offline: bool, flasher: bool = False) -> Path:
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=ROOT,
        text=True,
    ).strip()
    stage = work / "source"
    snapshot = work / "source.zip"
    run(
        ROOT,
        "git",
        "archive",
        "--format=zip",
        f"--output={snapshot}",
        revision,
        "--",
        "frontend",
        "src/pixelhub",
        *sorted(FILES),
    )
    stage_source(snapshot, stage)
    flags = ["--offline"] if offline else []
    npm = "npm.cmd" if os.name == "nt" else "npm"
    run(stage / "frontend", npm, "ci", "--no-fund", "--no-audit", *flags)
    run(stage / "frontend", npm, "run", "build")
    if flasher:
        build_flasher(work, stage, revision)
    artifact = work / "wheel"
    expected = {
        p.relative_to(stage / "src").as_posix()
        for p in (stage / "src" / "pixelhub").rglob("*")
        if p.is_file()
    }
    run(stage, "uv", "build", "--wheel", "--no-sources", "--out-dir", str(artifact), *flags)
    (wheel,) = artifact.glob("pixelhub-*.whl")
    check_wheel(wheel, expected)
    smoke(wheel, stage, work, flags)
    return wheel


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--offline", action="store_true", help="Use only existing npm and uv caches"
    )
    parser.add_argument(
        "--with-flasher", action="store_true", help="Compile and bundle the USB installer"
    )
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    if args.offline and args.with_flasher:
        parser.error("PlatformIO and ESP Web Tools downloads require a connected build")
    with tempfile.TemporaryDirectory(prefix="pixelhub-release-") as temp:
        wheel = build(Path(temp).resolve(), offline=args.offline, flasher=args.with_flasher)
        checksum = hashlib.sha256(wheel.read_bytes()).hexdigest()
        args.out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(wheel, args.out_dir / wheel.name)
        line = f"{checksum}  {wheel.name}\n"
        (args.out_dir / (wheel.name + ".sha256")).write_text(line, encoding="ascii")
        sys.stdout.write(line)


if __name__ == "__main__":
    main()
