"""Read-only partition preflight for the ESP32-S3 USB flasher."""

from __future__ import annotations

import hashlib
import runpy
import struct
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "firmware" / "scripts"
check = runpy.run_path(str(SCRIPTS / "partition_check.py"))["check_build"]
HMI = "crowpanel-50-hmi"
PAPER = "crowpanel-579-epaper"


def entry(kind: int, subtype: int, offset: int, size: int, label: bytes) -> bytes:
    return struct.pack("<2sBBII16sI", b"\xaa\x50", kind, subtype, offset, size, label, 0)


NVS = entry(1, 2, 0x9000, 0x5000, b"nvs")
OTA = entry(1, 0, 0xE000, 0x2000, b"otadata")
FIRST = entry(0, 0x10, 0x10000, 0x30000, b"app0")
SECOND = entry(0, 0x11, 0x40000, 0x20000, b"app1")
SINGLE = NVS + OTA + FIRST
DUAL = SINGLE + SECOND


def table(entries: bytes) -> bytes:
    checksum = hashlib.md5(entries, usedforsecurity=False).digest()
    return (entries + b"\xeb\xeb" + b"\xff" * 14 + checksum).ljust(0xC00, b"\xff")


def build(
    root: Path, board: str = PAPER, partitions: bytes = table(DUAL), size: int = 0x12001
) -> Path:
    folder = root / board
    folder.mkdir()
    app = b"\xe9" * size
    (folder / "partitions.bin").write_bytes(partitions)
    (folder / "firmware.bin").write_bytes(app)
    merged = bytearray(0x10000)
    merged[0x8000 : 0x8000 + len(partitions)] = partitions
    (folder / f"{board}.merged.bin").write_bytes(merged + app)
    return folder


def test_offline_cli_checks_all_platformio_boards(tmp_path: Path) -> None:
    boards = [
        line.removeprefix("[env:").removesuffix("]")
        for line in (SCRIPTS.parent / "platformio.ini").read_text().splitlines()
        if line.startswith("[env:") and line != "[env:native]"
    ]
    folders = [build(tmp_path, board, table(SINGLE if board == HMI else DUAL)) for board in boards]
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "partition_check.py"), *folders],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.count("single-slot") == 1
    assert result.stdout.count("two-slot") == 6
    for board in boards:
        assert f"{board} USB-only" in result.stdout


def test_reports_usb_fit_and_separate_secure_boot_estimate(tmp_path: Path) -> None:
    folder = build(tmp_path, size=0x20000)
    before = {file: file.read_bytes() for file in folder.iterdir()}
    result = check(folder)
    assert PAPER in result
    assert "USB-only" in result
    assert "two-slot" in result
    assert "131072 bytes" in result
    assert "0 bytes free" in result
    assert "estimate 135168 bytes" in result
    assert "4096 bytes short" in result
    assert before == {file: file.read_bytes() for file in folder.iterdir()}


def test_hmi_accepts_only_one_slot_and_rounds_estimate_up(tmp_path: Path) -> None:
    result = check(build(tmp_path, HMI, table(SINGLE)))
    assert "single-slot" in result
    assert "USB-only" in result
    assert "estimate 135168 bytes" in result


@pytest.mark.parametrize(
    ("board", "entries", "problem"),
    [
        (PAPER, SINGLE, "slots"),
        (HMI, DUAL, "slots"),
        (PAPER, SINGLE + entry(0, 0x10, 0x40000, 0x20000, b"app1"), "slots"),
        (PAPER, NVS + OTA + entry(0, 0, 0x10000, 0x30000, b"app0") + SECOND, "slots"),
        (PAPER, NVS + FIRST + SECOND, "OTA data"),
        (PAPER, NVS + entry(1, 0, 0xE000, 0x1000, b"otadata") + FIRST + SECOND, "OTA data"),
        (PAPER, OTA + FIRST + SECOND + entry(1, 0, 0x60000, 0x2000, b"extra"), "OTA data"),
        (PAPER, entry(1, 0, 0xD000, 0x2000, b"otadata") + FIRST + SECOND, "OTA data"),
        (PAPER, SINGLE + entry(0, 0x11, 0x41000, 0x20000, b"app1"), "alignment"),
        (PAPER, SINGLE + entry(0, 0x11, 0x40000, 0x20001, b"app1"), "alignment"),
        (PAPER, SINGLE + entry(0, 0x11, 0x30000, 0x20000, b"app1"), "overlap"),
        (PAPER, DUAL + entry(1, 2, 0x8000, 0x1000, b"extra"), "overlap"),
        (PAPER, DUAL + entry(1, 2, 0x800000, 0x1000, b"extra"), "flash"),
        (PAPER, DUAL + entry(1, 2, 0x60000, 0, b"extra"), "size"),
        (PAPER, DUAL + entry(1, 2, 0x60000, 0x1000, b"nvs"), "duplicate"),
        (HMI, OTA + entry(0, 0x10, 0x20000, 0x30000, b"app0"), "0x10000"),
        ("unknown", DUAL, "unknown"),
    ],
)
def test_rejects_incompatible_layout(
    tmp_path: Path, board: str, entries: bytes, problem: str
) -> None:
    with pytest.raises(ValueError, match=problem):
        check(build(tmp_path, board, table(entries)))


@pytest.mark.parametrize(
    "partitions",
    [
        b"",
        table(DUAL)[:-1],
        table(DUAL)[:-32],
        table(DUAL) + b"\xff" * 32,
        table(b"\x00" + DUAL[1:]),
        DUAL.ljust(0xC00, b"\xff"),
        table(DUAL).replace(b"app1", b"app2"),
        table(DUAL)[:-1] + b"\x00",
    ],
)
def test_rejects_malformed_tables(tmp_path: Path, partitions: bytes) -> None:
    with pytest.raises(ValueError, match="partition"):
        check(build(tmp_path, partitions=partitions))


@pytest.mark.parametrize("size", [0, 0x20001])
def test_app_must_be_nonempty_and_fit_smaller_second_slot(tmp_path: Path, size: int) -> None:
    with pytest.raises(ValueError, match=r"firmware\.bin"):
        check(build(tmp_path, size=size))


@pytest.mark.parametrize("offset", [0x8000, 0x10000])
def test_assembled_usb_image_must_match_checked_inputs(tmp_path: Path, offset: int) -> None:
    folder = build(tmp_path)
    with (folder / f"{PAPER}.merged.bin").open("r+b") as image:
        image.seek(offset)
        image.write(b"\x00")
    with pytest.raises(ValueError, match=r"merged\.bin"):
        check(folder)


def test_site_rejects_oversize_hmi_before_vendoring(tmp_path: Path) -> None:
    build(tmp_path, HMI, table(SINGLE), size=0x30001)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "build_flasher_site.py"),
            "--build-dir",
            str(tmp_path),
            "--out",
            str(tmp_path / "out"),
            "--esp-web-tools-tgz",
            str(tmp_path / "unused.tgz"),
        ],
        check=False,
        text=True,
        capture_output=True,
    )
    assert result.returncode != 0
    assert HMI in result.stderr
    assert "firmware.bin" in result.stderr
    assert not (tmp_path / "out" / "manifests" / f"{HMI}.json").exists()
