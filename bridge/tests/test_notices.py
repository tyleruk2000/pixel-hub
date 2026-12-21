"""A Windows release needs its executable and matching dependency notices together."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from scripts.notices import check_modules, distribute, licence_file

if TYPE_CHECKING:
    from pathlib import Path


def test_check_frozen_imports() -> None:
    entries = ["Contents of 'PYZ.pyz' (PYZ):", " pixelhub_bridge", " irsdk", " yaml", " websockets"]
    check_modules(entries)
    with pytest.raises(ValueError, match="websockets"):
        check_modules(entries[:-1])
    with pytest.raises(ValueError, match="zeroconf"):
        check_modules([*entries, " zeroconf._services"])


def test_licences_from_modern_and_legacy_wheels(tmp_path: Path) -> None:
    for path in (
        "example.dist-info/licenses/LICENSE",
        "example.dist-info/LICENSE",
        "example.dist-info/licenses/COPYING.txt",
    ):
        source = tmp_path / path
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"Permission text\r\n")
        assert licence_file([source]) == source
        source.write_bytes(b"")
        with pytest.raises(ValueError, match="licence"):
            licence_file([source])
    with pytest.raises(ValueError, match="licence"):
        licence_file([])


def test_check_downloaded_artifact(tmp_path: Path) -> None:
    exe = tmp_path / "pixelhub-sim-bridge.exe"
    notices = {"websockets.txt": b"Example copyright\r\n", "Python.txt": b"Python terms\n"}
    with pytest.raises(ValueError, match="executable"):
        distribute(tmp_path, notices, check=False)
    exe.write_bytes(b"test executable")
    distribute(tmp_path, notices, check=False)
    assert (tmp_path / "notices" / "websockets.txt").read_bytes() == notices["websockets.txt"]
    distribute(tmp_path, notices, check=True)
    (tmp_path / "notices" / "websockets.txt").write_bytes(b"truncated")
    with pytest.raises(ValueError, match=r"websockets\.txt"):
        distribute(tmp_path, notices, check=True)
    (tmp_path / "notices" / "Python.txt").unlink()
    with pytest.raises(ValueError, match="inventory"):
        distribute(tmp_path, notices, check=True)
