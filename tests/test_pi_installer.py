"""Exercise installer argument handling without changing the host or invoking pip or apt."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BASH = shutil.which("bash")
INSTALLER = Path(__file__).resolve().parents[1] / "scripts" / "install.sh"
pytestmark = pytest.mark.skipif(
    BASH is None or sys.platform == "win32", reason="Pi installer requires Unix bash"
)


def run_step(step: str, *args: str) -> str:
    assert BASH is not None
    return subprocess.run(
        [BASH, "-c", 'source "$1"; shift; parse_args "$@"; ' + step, "test", str(INSTALLER), *args],
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    ).stdout.strip()


@pytest.mark.parametrize(
    ("options", "extras"),
    [
        ((), ""),
        (("--with-tls",), "[tls]"),
        (("--with-mqtt",), "[mqtt]"),
        (("--with-broker",), "[broker]"),
        (("--with-mqtt", "--with-tls", "--with-mqtt"), "[tls,mqtt]"),
        (("--with-broker", "--with-mqtt", "--with-tls"), "[tls,broker]"),
    ],
)
def test_installer_optional_packages(tmp_path: Path, options: tuple[str, ...], extras: str) -> None:
    root = tmp_path / "Pi build"
    static = root / "src/pixelhub/web/static"
    static.mkdir(parents=True)
    (static / "index.html").touch()
    (root / "pyproject.toml").touch()
    wheel = root / "pixelhub-1.0-py3-none-any.whl"
    wheel.touch()
    remote = "https://example.invalid/pixelhub-1.0-py3-none-any.whl"
    for source in (str(root), str(wheel), remote):
        result = run_step("resolve_source; pixelhub_requirement", "--source", source, *options)
        expected = (
            f"pixelhub{extras} @ {remote}" if source == remote and extras else source + extras
        )
        assert result == expected


@pytest.mark.parametrize("mode", ["--browser-only", "--with-matrix"])
def test_installer_supplies_pillow_runtime(mode: str) -> None:
    commands = run_step('apt-get() { printf "%s\\n" "$@"; }; install_packages', mode)
    assert "libfribidi0" in commands.splitlines()
