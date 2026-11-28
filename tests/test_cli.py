from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from PIL import Image

from pixelhub import __version__
from pixelhub.cli import main
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path


def test_render_clock_at_fixed_time(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = tmp_path / "pixelhub.toml"
    config.write_text('[apps.clock]\ntimezone = "Europe/London"\n', encoding="utf-8")
    out = tmp_path / "clock.png"
    code = main(
        [
            "render",
            "--config",
            str(config),
            "--app",
            "clock",
            "--out",
            str(out),
            "--at",
            "2026-11-28T21:47:38Z",
        ]
    )
    assert code == 0
    assert "wrote" in capsys.readouterr().out
    with Image.open(out) as image:
        assert_golden(image, "clock_128x64", tmp_path)


def test_render_size_and_env_fixed_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIXELHUB_FIXED_TIME", "2026-11-28T21:47:38Z")
    monkeypatch.setenv("PIXELHUB_APPS__CLOCK__TIMEZONE", "Europe/London")
    out = tmp_path / "small.png"
    assert (
        main(["render", "--app", "clock", "--out", str(out), "--width", "64", "--height", "32"])
        == 0
    )
    with Image.open(out) as image:
        assert_golden(image, "clock_64x32", tmp_path)


def test_render_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = str(tmp_path / "x.png")
    assert main(["render", "--app", "nope", "--out", out]) == 2
    assert "unknown app 'nope'" in capsys.readouterr().err
    assert main(["render", "--app", "clock", "--out", out, "--width", "16", "--height", "16"]) == 2
    assert "needs at least 32x16" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["render", "--app", "clock", "--out", out, "--at", "2026-11-28T21:47:38"])
    assert "UTC offset" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["render", "--app", "clock", "--out", out, "--width", "4"])


def test_invalid_config_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text("[display]\nwidth = 2\n", encoding="utf-8")
    assert main(["apps", "--config", str(bad)]) == 2
    err = capsys.readouterr().err
    assert "invalid configuration" in err
    assert "display.width" in err


def test_apps_lists_installed(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["apps"]) == 0
    out = capsys.readouterr().out
    assert "clock" in out
    assert "(default)" in out
    assert "testpattern" in out


def test_python_dash_m(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "pixelhub", "--version"],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
    )
    assert result.stdout.strip() == f"pixelhub {__version__}"
