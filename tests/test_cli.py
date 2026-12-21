from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from PIL import Image

from pixelhub import __version__
from pixelhub.cli import main
from pixelhub.config import resolve_boot_config
from pixelhub.store import AppRecord, Store
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

AT = "2026-11-28T21:47:38Z"


def seed(data_dir: Path) -> None:
    store = Store.open(data_dir)
    store.put_setting("general", {"timezone": "Europe/London"})
    store.put_app("testpattern", AppRecord(enabled=False, config={"pattern": "grid"}))
    store.close()


def test_render_uses_stored_settings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = tmp_path / "data"
    seed(data)
    out = tmp_path / "clock.png"
    assert (
        main(["--data-dir", str(data), "render", "--app", "clock", "--out", str(out), "--at", AT])
        == 0
    )
    assert "wrote" in capsys.readouterr().out
    with Image.open(out) as image:
        assert_golden(image, "clock_128x64", tmp_path)
    grid = tmp_path / "grid.png"
    args = ["--data-dir", str(data), "render", "--app", "testpattern", "--out", str(grid)]
    assert main(args) == 0
    with Image.open(grid) as image:
        assert_golden(image, "testpattern_grid_128x64", tmp_path)


def test_render_size_and_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "env-data"
    seed(data)
    monkeypatch.setenv("PIXELHUB_FIXED_TIME", AT)
    monkeypatch.setenv("PIXELHUB_DATA_DIR", str(data))
    out = tmp_path / "small.png"
    args = ["render", "--app", "clock", "--out", str(out), "--width", "64", "--height", "32"]
    assert main(args) == 0
    with Image.open(out) as image:
        assert_golden(image, "clock_64x32", tmp_path)


@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_default_cli_data_stays_in_test_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", platform)
        data_dir = resolve_boot_config().data_dir
    assert data_dir.is_relative_to(tmp_path)


def test_render_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = str(tmp_path / "x.png")
    assert main(["render", "--app", "nope", "--out", out]) == 2
    assert "unknown app 'nope'" in capsys.readouterr().err
    assert main(["render", "--app", "alert", "--out", out]) == 2  # system apps are not public
    assert main(["render", "--app", "clock", "--out", out, "--width", "16", "--height", "16"]) == 2
    assert "needs at least 32x16" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["render", "--app", "clock", "--out", out, "--at", "2026-11-28T21:47:38"])
    assert "UTC offset" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["render", "--app", "clock", "--out", out, "--width", "4"])


def test_invalid_boot_options(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PIXELHUB_FIXED_TIME", "yesterday")
    assert main(["apps"]) == 2
    assert "not an ISO 8601 time" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["run", "--port", "0"])
    assert "port must be 1..65535" in capsys.readouterr().err


def test_unusable_data_dir_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory", encoding="utf-8")
    assert main(["--data-dir", str(blocker / "data"), "apps"]) == 2
    assert "cannot create data directory" in capsys.readouterr().err


def test_apps_lists_installed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = tmp_path / "data"
    seed(data)
    assert main(["--data-dir", str(data), "apps"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split()[:3] == ["clock", "1.0.0", "enabled"]
    assert lines[-1].split()[:3] == ["testpattern", "1.0.0", "disabled"]


def test_reset_password_is_no_longer_a_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_status:
        main(["--help"])
    assert exit_status.value.code == 0
    assert "reset-password" not in capsys.readouterr().out


def test_python_dash_m(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "pixelhub", "--version"],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
    )
    assert result.stdout.strip() == f"pixelhub {__version__}"
