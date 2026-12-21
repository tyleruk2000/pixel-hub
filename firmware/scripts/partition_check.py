"""Check PixelHub ESP32-S3 USB build directories offline. Never write or flash an image."""

from __future__ import annotations

import argparse
import hashlib
import struct
import sys
from pathlib import Path
from typing import NamedTuple

# Build limits, not a measurement of the physical module.
HMI = "crowpanel-50-hmi"
FLASH_MIB = {
    HMI: 4,
    "crowpanel-579-epaper": 8,
    "matrixportal-s3-hub75": 8,
    "esp32s3-hub75": 16,
    "esp32s3-hub75-octal": 16,
    "t-display-s3-amoled": 16,
    "esp32s3-ssd1306": 16,
}
SECTOR = 0x1000
PAGE = 0x10000
TABLE_OFFSET = 0x8000
TABLE_SIZE = 0xC00
APP_OFFSET = 0x10000
APP, DATA = 0, 1
OTA_0, OTA_1 = 0x10, 0x11
# Arduino-ESP32 tools/gen_esp32part.py emits 32-byte entries, MD5 and erased padding.
ENTRY = struct.Struct("<2sBBII16sI")
MD5_PREFIX = b"\xeb\xeb" + b"\xff" * 14


class Partition(NamedTuple):
    kind: int
    subtype: int
    offset: int
    size: int


def _read(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path.name} must be a regular file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError(f"invalid size for {path.name} (limit {limit} bytes)")
    return data


def _parse(table: bytes) -> list[Partition]:
    if len(table) != TABLE_SIZE:
        raise ValueError("truncated partition table")
    parts: list[Partition] = []
    labels = set()
    for pos in range(0, TABLE_SIZE, ENTRY.size):
        if table.startswith(MD5_PREFIX, pos):
            # This is the format's corruption check, never proof of authenticity.
            checksum = hashlib.md5(table[:pos], usedforsecurity=False).digest()
            if table[pos + len(MD5_PREFIX) : pos + ENTRY.size] != checksum:
                raise ValueError("bad partition table checksum")
            padding = table[pos + ENTRY.size :]
            if not padding or padding != b"\xff" * len(padding):
                raise ValueError("bad partition table end marker or padding")
            return parts
        magic, kind, subtype, offset, size, label, flags = ENTRY.unpack_from(table, pos)
        if magic != b"\xaa\x50" or kind not in (APP, DATA) or flags:
            raise ValueError(f"unsupported partition entry at byte {pos}")
        name = label.rstrip(b"\x00")
        if not name or b"\x00" in name or name in labels:
            raise ValueError(f"invalid or duplicate partition label at byte {pos}")
        labels.add(name)
        parts.append(Partition(kind, subtype, offset, size))
    raise ValueError("missing partition table checksum")


def _slots(parts: list[Partition], board: str, flash: int) -> list[Partition]:
    end = TABLE_OFFSET + SECTOR
    ordered = sorted(parts, key=lambda part: part.offset)
    for part in ordered:
        alignment = PAGE if part.kind == APP else SECTOR
        if not part.size or part.offset % alignment or part.size % SECTOR:
            raise ValueError(f"bad partition size or alignment at {part.offset:#x}")
        if part.offset < end:
            raise ValueError(f"partition overlap at {part.offset:#x}")
        end = part.offset + part.size
        if end > flash:
            raise ValueError(f"partition ending at {end:#x} exceeds configured flash")
    ota = [p for p in parts if p.kind == DATA and p.subtype == 0]
    if ota != [Partition(DATA, 0, 0xE000, 0x2000)]:
        raise ValueError("expected one OTA data partition at 0xe000 of size 0x2000")
    apps = [p for p in ordered if p.kind == APP]
    expected = [OTA_0] if board == HMI else [OTA_0, OTA_1]
    if [p.subtype for p in apps] != expected:
        raise ValueError(f"expected app slots: {'ota_0' if board == HMI else 'ota_0 and ota_1'}")
    if apps[0].offset != APP_OFFSET:
        raise ValueError("expected ota_0 at 0x10000 for the USB image")
    return apps


def check_build(directory: Path) -> str:
    """Require today's app to fit every expected slot. Report future padding separately."""
    board = directory.name
    if board not in FLASH_MIB:
        raise ValueError(f"unknown firmware target {board}")
    flash = FLASH_MIB[board] * 1024 * 1024
    table = _read(directory / "partitions.bin", TABLE_SIZE)
    slots = _slots(_parse(table), board, flash)
    capacity = min(slot.size for slot in slots)
    app = _read(directory / "firmware.bin", capacity)
    merged = _read(directory / f"{board}.merged.bin", flash)
    if not merged.startswith(table, TABLE_OFFSET) or merged[APP_OFFSET:] != app:
        raise ValueError("merged.bin does not match partitions.bin and firmware.bin")

    # Assume the default 64 KiB MMU page and a separate Secure Boot v2 signature sector.
    estimate = ((len(app) + PAGE - 1) // PAGE) * PAGE + SECTOR
    margin = capacity - estimate
    layout = "single-slot" if board == HMI else "two-slot"
    return (
        f"{board} USB-only ({layout}): firmware.bin {len(app)} bytes, "
        f"smallest slot {capacity} bytes, {capacity - len(app)} bytes free. "
        f"Secure Boot v2 estimate {estimate} bytes, "
        f"{abs(margin)} bytes {'short' if margin < 0 else 'free'}."
    )


def report_build(directory: Path) -> None:
    """Print one result or stop the calling release command on failure."""
    try:
        sys.stdout.write(check_build(directory) + "\n")
    except (OSError, ValueError) as exc:
        sys.exit(f"{directory}: partition check failed: {exc}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path, metavar="BUILD_DIR")
    for directory in parser.parse_args().directories:
        report_build(directory)
