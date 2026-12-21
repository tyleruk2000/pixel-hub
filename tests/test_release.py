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


def test_local_installer_rejects_missing_images_and_bad_checksums(tmp_path: Path) -> None:
    check = script["check_flasher"]
    catalogue = tmp_path / "boards.json"
    catalogue.write_text('{"boards": [{"env": null}]}')
    with pytest.raises(ValueError, match="No installable"):
        check(tmp_path)
    (tmp_path / "SHA256SUMS").write_text("")
    catalogue.write_text('{"boards": [{"env":"board","binary":null,"manifest":null}]}')
    with pytest.raises(ValueError, match="Missing flasher target"):
        check(tmp_path)
    catalogue.write_text(
        '{"boards": [{"env":"board","binary":"firmware/board/board.merged.bin",'
        '"manifest":"manifests/board.json"}]}'
    )
    directory = tmp_path / "firmware" / "board"
    directory.mkdir(parents=True)
    (directory / "board.merged.bin").write_bytes(b"wrong image")
    with pytest.raises(ValueError, match="checksum"):
        check(tmp_path)


def test_each_firmware_environment_has_its_own_selection_flag() -> None:
    project = Path(__file__).parents[1] / "firmware" / "platformio.ini"
    args = script["firmware_args"](project)
    assert args[::2] == ["-e"] * 7
    assert set(args[1::2]) == {
        "crowpanel-579-epaper",
        "crowpanel-50-hmi",
        "esp32s3-hub75",
        "esp32s3-hub75-octal",
        "matrixportal-s3-hub75",
        "t-display-s3-amoled",
        "esp32s3-ssd1306",
    }
