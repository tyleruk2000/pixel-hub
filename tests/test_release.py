"""Release gate contracts without network or mutable checkout builds."""

from __future__ import annotations

import runpy
from pathlib import Path
from zipfile import ZipFile

import pytest

script = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "build_release.py"))
check_wheel = script["check_wheel"]
stage_source = script["stage_source"]

UI = "pixelhub/web/static/"
INDEX = '<script src="/assets/main.js"></script><link rel="stylesheet" href="/assets/main.css">'
BASE = {
    UI + "index.html": INDEX,
    UI + "assets/main.js": "js",
    UI + "assets/main.css": "css",
    "pixelhub/__init__.py": "code",
}


def wheel(root: Path, files: dict[str, str]) -> Path:
    output = root / "pixelhub-0.1.0-py3-none-any.whl"
    with ZipFile(output, "w") as archive:
        for key, value in files.items():
            archive.writestr(key, value)
    return output


def test_wheel_requires_every_build_input_and_referenced_asset(tmp_path: Path) -> None:
    check_wheel(wheel(tmp_path, BASE), set(BASE))
    for bad in ("pixelhub/__init__.py", UI + "index.html", UI + "assets/main.js"):
        with pytest.raises(ValueError, match="missing"):
            check_wheel(wheel(tmp_path, {k: v for k, v in BASE.items() if k != bad}), set(BASE))
    malformed = {**BASE, UI + "index.html": INDEX.replace("main.js", "missing.js")}
    with pytest.raises(ValueError, match="missing"):
        check_wheel(wheel(tmp_path, malformed), set(malformed))
    with pytest.raises(ValueError, match="production"):
        check_wheel(
            wheel(tmp_path, {**BASE, UI + "index.html": '<script src="/src/main.tsx"></script>'}),
            set(BASE),
        )


def test_release_stage_omits_build_outputs_and_local_data(tmp_path: Path) -> None:
    source = tmp_path / "source.zip"
    stage = tmp_path / "stage"
    paths = [
        "src/pixelhub/a.py",
        "src/pixelhub/web/static/old.js",
        "src/pixelhub/.env",
        "src/pixelhub/demo.db",
        "frontend/src/a.ts",
        "frontend/node_modules/cache",
        "frontend/.env.production",
        "frontend/test-results/leak",
        "frontend/.npmrc",
        "README.md",
    ]
    with ZipFile(source, "w") as snapshot:
        for name in paths:
            snapshot.writestr(name, "fixture")
    stage_source(source, stage)
    assert {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()} == {
        "src/pixelhub/a.py",
        "frontend/src/a.ts",
        "README.md",
    }
