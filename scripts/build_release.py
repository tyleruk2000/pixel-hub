"""Build the complete PixelHub wheel in a private stage, then test a clean installation."""

from __future__ import annotations

import argparse
import hashlib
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


def build(work: Path, *, offline: bool) -> Path:
    stage = work / "source"
    snapshot = work / "source.zip"
    run(
        ROOT,
        "git",
        "archive",
        "--format=zip",
        f"--output={snapshot}",
        "HEAD",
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
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pixelhub-release-") as temp:
        wheel = build(Path(temp).resolve(), offline=args.offline)
        checksum = hashlib.sha256(wheel.read_bytes()).hexdigest()
        args.out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(wheel, args.out_dir / wheel.name)
        line = f"{checksum}  {wheel.name}\n"
        (args.out_dir / (wheel.name + ".sha256")).write_text(line, encoding="ascii")
        sys.stdout.write(line)


if __name__ == "__main__":
    main()
