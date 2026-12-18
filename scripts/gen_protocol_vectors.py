"""Generate the PixelHub Display Protocol v1 test vectors and example messages.

Usage: python scripts/gen_protocol_vectors.py [OUT_DIR]

``OUT_DIR`` defaults to ``protocol/v1`` next to this script's repository. The
script writes ``vectors/`` (binary payloads, push messages, ``manifest.json``
and ``README.md``) and ``examples/`` (one JSON document per message type).
It never touches ``schemas/``.

The output is deterministic: it depends only on this file and the Python
standard library. Deflate vectors are produced by the small fixed-Huffman
encoder below, not by the system zlib, whose output differs between zlib and
zlib-ng builds. One extra vector (``*.zlib9.deflate``) is made by the system
zlib so decoders also see dynamic Huffman blocks; it is marked
``"byte_exact": false`` in the manifest and is checked by decoding only.

Nothing here imports PixelHub: the vectors must not change when ``src/`` does.
The layouts are specified in ``docs/display-protocol.md``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# --- Protocol constants (docs/display-protocol.md §6, §7, §8) -------------

MAGIC = b"PXHF"
HEADER_VERSION = 1
HEADER = struct.Struct("<4sBBBBBBHIHHHHIII")
HEADER_LEN = HEADER.size  # 36

MSG_KEYFRAME = 1
MSG_REGION = 2

FLAG_FIRST = 0x01
FLAG_LAST = 0x02
FLAG_FULL_REFRESH = 0x04

FORMAT_IDS = {"RGB888": 1, "RGB565": 2, "GRAY8": 3, "GRAY4": 4, "GRAY2": 5, "MONO1": 6}
BITS_PER_PIXEL = {"RGB888": 24, "RGB565": 16, "GRAY8": 8, "GRAY4": 4, "GRAY2": 2, "MONO1": 1}
COMPRESSION_IDS = {"none": 0, "rle": 1, "deflate": 2}

MONO1_THRESHOLD = 128  # grey >= threshold is white (bit 1)
PACKBITS_MAX = 128  # longest literal or repeat run in one PackBits packet
DEFLATE_MIN_MATCH = 3
DEFLATE_MAX_MATCH = 258
DEFLATE_MAX_CHAIN = 32

Pixel = tuple[int, int, int]
Image = list[list[Pixel]]


# --- Source images ---------------------------------------------------------

IMAGE_8X4: Image = [
    # Primaries and secondaries.
    [
        (0, 0, 0),
        (255, 255, 255),
        (255, 0, 0),
        (0, 255, 0),
        (0, 0, 255),
        (0, 255, 255),
        (255, 0, 255),
        (255, 255, 0),
    ],
    # A grey ramp.
    [(v, v, v) for v in (0, 36, 73, 109, 146, 182, 219, 255)],
    # RGB565 truncation edges: values just below and at a quantisation step.
    [
        (0x07, 0x03, 0x07),
        (0x08, 0x04, 0x08),
        (0xF7, 0xFB, 0xF7),
        (0xF8, 0xFC, 0xF8),
        (0x7F, 0x7F, 0x7F),
        (0x80, 0x80, 0x80),
        (0x01, 0x02, 0x03),
        (0xFE, 0xFD, 0xFC),
    ],
    # Mixed colours; byte order mistakes show up as wrong channels here.
    [
        (0x12, 0x34, 0x56),
        (0xAA, 0x55, 0xAA),
        (0x55, 0xAA, 0x55),
        (0xC0, 0x40, 0x20),
        (0x20, 0x40, 0xC0),
        (0x40, 0xC0, 0x20),
        (0x99, 0x66, 0x33),
        (0x33, 0x66, 0x99),
    ],
]


def _image_13x5() -> Image:
    """Odd width: every packed format needs row padding."""
    rows: Image = []
    for y in range(5):
        row: list[Pixel] = []
        for x in range(13):
            if x == 12:  # noqa: PLR2004 - last column is white so padding is visible
                row.append((255, 255, 255))
            elif (x + y) % 2:
                row.append(((x * 20) % 256, (y * 60) % 256, 200))
            else:
                row.append((x * 3, y * 5, 10))
        rows.append(row)
    return rows


REGION_BOX = (16, 8, 32, 16)  # x, y, w, h: x and w are multiples of 8 (MONO1-aligned)


def _image_128x64(*, variant: int) -> Image:
    """Gradients, a white border and a flat box; ``variant`` 2 recolours the box."""
    bx, by, bw, bh = REGION_BOX
    box = (0x20, 0x40, 0xC0) if variant == 1 else (0xF0, 0x80, 0x10)
    rows: Image = []
    for y in range(64):
        row: list[Pixel] = []
        for x in range(128):
            if x in (0, 127) or y in (0, 63):
                row.append((255, 255, 255))
            elif bx <= x < bx + bw and by <= y < by + bh:
                row.append(box)
            else:
                row.append((x * 2, y * 4, ((x ^ y) & 0x1F) * 8))
        rows.append(row)
    return rows


def crop(image: Image, box: tuple[int, int, int, int]) -> Image:
    x, y, w, h = box
    return [row[x : x + w] for row in image[y : y + h]]


# --- Pixel formats (§7) ----------------------------------------------------


def grey(pixel: Pixel) -> int:
    """ITU-R BT.601 luma in 16-bit fixed point, rounded (the same as Pillow's ``L``)."""
    r, g, b = pixel
    return (r * 19595 + g * 38470 + b * 7471 + 0x8000) >> 16


def stride(fmt: str, width: int) -> int:
    return (width * BITS_PER_PIXEL[fmt] + 7) // 8


def _pack(values: list[list[int]], bits: int) -> bytes:
    """Pack each row MSB-first, ``bits`` per value, rows padded with zero bits."""
    out = bytearray()
    per_byte = 8 // bits
    for row in values:
        for start in range(0, len(row), per_byte):
            byte = 0
            for i in range(per_byte):
                value = row[start + i] if start + i < len(row) else 0
                byte |= value << (8 - bits * (i + 1))
            out.append(byte)
    return bytes(out)


def encode(image: Image, fmt: str) -> bytes:
    if fmt == "RGB888":
        return bytes(c for row in image for p in row for c in p)
    if fmt == "RGB565":
        out = bytearray()
        for row in image:
            for r, g, b in row:
                value = (r >> 3) << 11 | (g >> 2) << 5 | b >> 3
                out += value.to_bytes(2, "big")
        return bytes(out)
    greys = [[grey(p) for p in row] for row in image]
    if fmt == "GRAY8":
        return bytes(v for row in greys for v in row)
    if fmt == "GRAY4":
        return _pack([[v >> 4 for v in row] for row in greys], 4)
    if fmt == "GRAY2":
        return _pack([[v >> 6 for v in row] for row in greys], 2)
    if fmt == "MONO1":
        return _pack([[int(v >= MONO1_THRESHOLD) for v in row] for row in greys], 1)
    raise ValueError(fmt)


# --- Compression (§8) ------------------------------------------------------


def element_size(fmt: str) -> int:
    """PackBits counts whole pixels for byte-aligned formats and single bytes for packed ones."""
    return max(1, BITS_PER_PIXEL[fmt] // 8)


def packbits(data: bytes, unit: int = 1) -> bytes:
    """The reference PackBits encoder over ``unit``-byte elements.

    Any run of two or more equal elements becomes a repeat packet; everything else is
    collected into literal packets of up to 128 elements.
    """
    if len(data) % unit:
        raise ValueError("payload is not a whole number of elements")
    items = [data[i : i + unit] for i in range(0, len(data), unit)]
    out = bytearray()
    i, n = 0, len(items)
    while i < n:
        run = 1
        while i + run < n and run < PACKBITS_MAX and items[i + run] == items[i]:
            run += 1
        if run >= 2:  # noqa: PLR2004
            out.append((1 - run) & 0xFF)
            out += items[i]
            i += run
            continue
        start = i
        while i < n and i - start < PACKBITS_MAX and not (i + 1 < n and items[i] == items[i + 1]):
            i += 1
        out.append(i - start - 1)
        out += b"".join(items[start:i])
    return bytes(out)


class _BitWriter:
    def __init__(self) -> None:
        self.out = bytearray()
        self.acc = 0
        self.n = 0

    def bits(self, value: int, count: int) -> None:
        """Write ``count`` bits of ``value``, least significant first (RFC 1951 §3.1.1)."""
        self.acc |= value << self.n
        self.n += count
        while self.n >= 8:  # noqa: PLR2004
            self.out.append(self.acc & 0xFF)
            self.acc >>= 8
            self.n -= 8

    def huffman(self, code: int, length: int) -> None:
        """Huffman codes are packed most significant bit first."""
        self.bits(int(f"{code:0{length}b}"[::-1], 2), length)

    def flush(self) -> bytes:
        if self.n:
            self.out.append(self.acc & 0xFF)
        self.acc = self.n = 0
        return bytes(self.out)


_LENGTH_BASE: tuple[int, ...] = (
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    13,
    15,
    17,
    19,
    23,
    27,
    31,
    35,
    43,
    51,
    59,
    67,
    83,
)
_LENGTH_BASE += (99, 115, 131, 163, 195, 227, 258)
_LENGTH_EXTRA = (0,) * 8 + (1,) * 4 + (2,) * 4 + (3,) * 4 + (4,) * 4 + (5,) * 4 + (0,)
_DIST_BASE: tuple[int, ...] = (
    1,
    2,
    3,
    4,
    5,
    7,
    9,
    13,
    17,
    25,
    33,
    49,
    65,
    97,
    129,
    193,
    257,
    385,
    513,
    769,
)
_DIST_BASE += (1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577)
_DIST_EXTRA = (0, 0, 0, 0, *tuple(i // 2 for i in range(2, 28)))


def _fixed_literal(w: _BitWriter, symbol: int) -> None:
    if symbol < 144:  # noqa: PLR2004
        w.huffman(0x30 + symbol, 8)
    elif symbol < 256:  # noqa: PLR2004
        w.huffman(0x190 + symbol - 144, 9)
    elif symbol < 280:  # noqa: PLR2004
        w.huffman(symbol - 256, 7)
    else:
        w.huffman(0xC0 + symbol - 280, 8)


def _code_for(value: int, bases: tuple[int, ...]) -> int:
    code = 0
    while code + 1 < len(bases) and bases[code + 1] <= value:
        code += 1
    return code


def deflate_fixed(data: bytes, wbits: int = 15) -> bytes:
    """A zlib stream (RFC 1950) of one fixed-Huffman block with greedy LZ77 matching."""
    window = 1 << wbits
    w = _BitWriter()
    w.bits(1, 1)  # BFINAL
    w.bits(1, 2)  # BTYPE = 01, fixed Huffman codes
    chains: dict[bytes, list[int]] = {}

    def remember(pos: int) -> None:
        if pos + DEFLATE_MIN_MATCH <= len(data):
            chains.setdefault(data[pos : pos + DEFLATE_MIN_MATCH], []).append(pos)

    i = 0
    while i < len(data):
        best_len = best_dist = 0
        for pos in reversed(chains.get(data[i : i + DEFLATE_MIN_MATCH], [])[-DEFLATE_MAX_CHAIN:]):
            if i - pos > window:
                break
            length = 0
            while (
                length < DEFLATE_MAX_MATCH
                and i + length < len(data)
                and data[pos + length] == data[i + length]
            ):
                length += 1
            if length > best_len:
                best_len, best_dist = length, i - pos
        if best_len >= DEFLATE_MIN_MATCH:
            lcode = _code_for(best_len, _LENGTH_BASE)
            _fixed_literal(w, 257 + lcode)
            w.bits(best_len - _LENGTH_BASE[lcode], _LENGTH_EXTRA[lcode])
            dcode = _code_for(best_dist, _DIST_BASE)
            w.huffman(dcode, 5)
            w.bits(best_dist - _DIST_BASE[dcode], _DIST_EXTRA[dcode])
            for pos in range(i, i + best_len):
                remember(pos)
            i += best_len
        else:
            _fixed_literal(w, data[i])
            remember(i)
            i += 1
    _fixed_literal(w, 256)  # end of block
    cmf = (wbits - 8) << 4 | 8
    flg = (31 - (cmf << 8) % 31) % 31
    return bytes((cmf, flg)) + w.flush() + zlib.adler32(data).to_bytes(4, "big")


def compress(compression: str, payload: bytes, fmt: str) -> bytes:
    if compression == "none":
        return payload
    if compression == "rle":
        return packbits(payload, element_size(fmt))
    if compression == "deflate":
        return deflate_fixed(payload)
    raise ValueError(compression)


# --- Push messages (§6) ----------------------------------------------------


def push_messages(
    payload: bytes,
    *,
    msg_type: int,
    fmt: str,
    compression: str,
    frame_id: int,
    region: tuple[int, int, int, int],
    max_message_bytes: int,
    extra_flags: int = 0,
) -> list[bytes]:
    """Split one frame or region into binary WebSocket messages of at most ``max_message_bytes``."""
    encoded = compress(compression, payload, fmt)
    room = max_message_bytes - HEADER_LEN
    chunks = [encoded[i : i + room] for i in range(0, len(encoded), room)] or [b""]
    crc = zlib.crc32(payload)
    x, y, w, h = region
    out = []
    offset = 0
    for index, chunk in enumerate(chunks):
        flags = extra_flags
        flags |= FLAG_FIRST if index == 0 else 0
        flags |= FLAG_LAST if index == len(chunks) - 1 else 0
        header = HEADER.pack(
            MAGIC,
            HEADER_VERSION,
            HEADER_LEN,
            msg_type,
            flags,
            FORMAT_IDS[fmt],
            COMPRESSION_IDS[compression],
            0,
            frame_id,
            x,
            y,
            w,
            h,
            len(encoded),
            offset,
            crc,
        )
        out.append(header + chunk)
        offset += len(chunk)
    return out


# --- Example JSON messages (validated against schemas/ by the tests) ------


def _example_secret(label: str) -> str:
    """43 base64url characters (32 bytes), derived from a label: obviously not a real secret."""
    digest = hashlib.sha256(b"pixelhub example " + label.encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


EXAMPLES: dict[str, dict[str, Any]] = {
    "capabilities.eink": {
        "id": "esp32s3-7cdfa1b2c3d4",
        "model": "elecrow-crowpanel-579-epaper",
        "firmware_version": "0.1.0",
        "technology": "eink",
        "native_width": 792,
        "native_height": 272,
        "orientations": [0, 90, 180, 270],
        "colour": "mono",
        "pixel_formats": ["MONO1"],
        "max_frame_rate": 0.5,
        "min_refresh_interval_s": 5,
        "touch": None,
        "buttons": ["menu", "back", "up", "down", "confirm"],
        "brightness_control": False,
        "partial_refresh": True,
        "battery": False,  # no battery ADC on this board: battery fields are always null
        "deep_sleep": True,
        "compression": ["none", "rle", "deflate"],
        "free_memory": {
            "heap_bytes": 251904,
            "psram_bytes": 8257536,
            "largest_block_bytes": 110592,
        },
        "transport": {
            "protocol_versions": [1],
            "modes": ["pull"],
            "max_message_bytes": 15360,
            "deflate_window_bits": 15,
            "range_requests": True,
        },
    },
    "capabilities.lcd": {
        "id": "esp32s3-3485180a1b2c",
        "model": "elecrow-crowpanel-50-hmi",
        "firmware_version": "0.1.0",
        "technology": "lcd",
        "native_width": 800,
        "native_height": 480,
        "orientations": [0, 180],
        "colour": "rgb",
        "pixel_formats": ["RGB565"],
        "max_frame_rate": 10,
        "min_refresh_interval_s": 0,
        "touch": {"max_points": 1, "gestures": ["tap", "long_press", "swipe"]},
        "buttons": [],
        "brightness_control": True,
        "partial_refresh": True,
        "battery": False,
        "deep_sleep": False,
        "compression": ["none", "rle", "deflate"],
        "free_memory": {"heap_bytes": 190000, "psram_bytes": 6500000, "largest_block_bytes": 90000},
        "transport": {
            "protocol_versions": [1],
            "modes": ["push", "pull"],
            "max_message_bytes": 15360,
            "deflate_window_bits": 15,
            "range_requests": True,
        },
    },
    "register-request": {"capabilities": {"$ref_example": "capabilities.eink"}},
    "capabilities-update": {"capabilities": {"$ref_example": "capabilities.lcd"}},
    "register-response": {
        "pairing_id": "pr_4Jx9Qb2LmV7sTz1K",
        "code": "K7Q-M4R",
        "poll_secret": _example_secret("poll"),
        "expires_in_s": 600,
        "poll_interval_s": 5,
        "server_id": "srv_8f3a2c71d94b4e06",
    },
    "pairing-status.pending": {"status": "pending", "expires_in_s": 540, "poll_interval_s": 5},
    "pairing-status.approved": {
        "status": "approved",
        "token": "phd1_" + _example_secret("token"),
        "device_key": "dev_5c1e9a",
        "name": "Hallway e-paper",
        "server_id": "srv_8f3a2c71d94b4e06",
    },
    "info": {
        "server_id": "srv_8f3a2c71d94b4e06",
        "name": "PixelHub",
        "version": "0.1.0",
        "protocol_versions": [1],
        "time": "2026-11-29T12:00:00Z",
        "pairing_open": True,
    },
    "config.eink": {
        "config_version": 3,
        "name": "Hallway e-paper",
        "mode": "pull",
        "orientation": 90,
        "brightness": None,
        "pixel_format": "MONO1",
        "compression": "deflate",
        "deflate_window_bits": 15,
        "poll_interval_s": 300,
        "status_interval_s": 3600,
        "max_frame_rate": 0.5,
        "max_bandwidth_bps": 0,
        "full_refresh_every": 20,
        "sleep": {
            "policy": "deep_sleep",
            "quiet": {"start": "23:00", "end": "06:30", "poll_interval_s": 3600},
        },
        "input": {"raw_touch": False},
        "time": {
            "server_time": "2026-11-29T12:00:00Z",
            "timezone": "Europe/London",
            "utc_offset_s": 0,
            "next_offset_change": "2027-03-28T01:00:00Z",
        },
        "heartbeat_s": 20,
        "commands": [{"id": "c12", "command": "identify", "duration_s": 10, "pattern": "flash"}],
    },
    "status": {
        "frame_id_shown": 42,
        "etag_shown": '"f-3a7bd3e2360a3d29"',
        "firmware_version": "0.1.0",
        "uptime_s": 12,
        "wake_reason": "timer",
        "boot_count": 311,
        "rssi_dbm": -61,
        "battery_mv": None,  # the CrowPanel cannot measure its battery (§2 battery: false)
        "battery_pct": None,
        "charging": None,
        "free_heap_bytes": 201234,
        "min_free_heap_bytes": 180002,
        "free_psram_bytes": 8100000,
        "commands_done": [{"id": "c12", "result": "ok"}],
        "errors": [{"uptime_s": 3, "code": "wifi_retry", "message": "AP not found, retry 1"}],
    },
    "input": {
        "events": [
            {"kind": "tap", "x": 400, "y": 240, "t_ms": 123456},
            {
                "kind": "swipe",
                "direction": "left",
                "x": 700,
                "y": 240,
                "x_end": 120,
                "y_end": 252,
                "t_ms": 124001,
            },
            {"kind": "button", "button": "confirm", "action": "press", "t_ms": 125000},
            {"kind": "action", "name": "next", "t_ms": 125100},
        ]
    },
    "ws.hello": {
        "type": "hello",
        "protocol": 1,
        "firmware_version": "0.1.0",
        "last_frame_id": 41,
        "config_version": 3,
        "credits": 1,
        "max_message_bytes": 15360,
    },
    "ws.welcome": {
        "type": "welcome",
        "protocol": 1,
        "server_id": "srv_8f3a2c71d94b4e06",
        "session_id": "ws_71b2",
        "heartbeat_s": 20,
        "ack_timeout_s": 15,
        "credits": 1,
        "max_message_bytes": 15360,
    },
    "ws.config": {"type": "config", "config": {"$ref_example": "config.eink"}},
    "ws.ack": {"type": "ack", "frame_id": 42, "result": "shown"},
    "ws.ack-error": {"type": "ack", "frame_id": 43, "result": "error", "error": "crc_mismatch"},
    "ws.input": {"type": "input", "events": [{"kind": "tap", "x": 12, "y": 470, "t_ms": 9000}]},
    "ws.status": {"type": "status", "status": {"$ref_example": "status"}},
    "ws.command": {"type": "command", "id": "c13", "command": "set_brightness", "value": 40},
    "ws.command-result": {"type": "command_result", "id": "c13", "result": "ok"},
    "ws.error": {"type": "error", "code": "protocol_error", "detail": "bad magic"},
    "error": {"detail": "device token revoked", "code": "token_revoked"},
}


def _resolve(value: Any) -> Any:  # noqa: ANN401 - JSON
    if isinstance(value, dict):
        if set(value) == {"$ref_example"}:
            return _resolve(EXAMPLES[value["$ref_example"]])
        return {k: _resolve(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v) for v in value]
    return value


# --- Writing ---------------------------------------------------------------


@dataclass
class Vector:
    file: str
    description: str
    data: bytes
    meta: dict[str, Any]
    byte_exact: bool = True


def _payload_vectors() -> list[Vector]:
    images = {
        "8x4": IMAGE_8X4,
        "13x5": _image_13x5(),
        "128x64": _image_128x64(variant=1),
    }
    out: list[Vector] = []
    for name, image in images.items():
        width, height = len(image[0]), len(image)
        for fmt in FORMAT_IDS:
            payload = encode(image, fmt)
            meta = {
                "image": name,
                "width": width,
                "height": height,
                "format": fmt,
                "stride": stride(fmt, width),
                "crc32": f"{zlib.crc32(payload):08x}",
            }
            out.append(
                Vector(
                    f"{name}.{fmt.lower()}.bin",
                    f"{name} image as {fmt}, uncompressed",
                    payload,
                    {**meta, "compression": "none"},
                )
            )
            if name == "8x4":
                continue
            out.extend(
                Vector(
                    f"{name}.{fmt.lower()}.{compression}",
                    f"{name} image as {fmt}, {compression}",
                    compress(compression, payload, fmt),
                    {**meta, "compression": compression, "of": f"{name}.{fmt.lower()}.bin"},
                )
                for compression in ("rle", "deflate")
            )
    rgb565 = encode(images["128x64"], "RGB565")
    out.append(
        Vector(
            "128x64.rgb565.zlib9.deflate",
            "128x64 RGB565 compressed by the system zlib at level 9 (dynamic Huffman); "
            "check by decoding, bytes vary by zlib build",
            zlib.compress(rgb565, 9),
            {
                "image": "128x64",
                "width": 128,
                "height": 64,
                "format": "RGB565",
                "stride": 256,
                "compression": "deflate",
                "of": "128x64.rgb565.bin",
                "crc32": f"{zlib.crc32(rgb565):08x}",
            },
            byte_exact=False,
        )
    )
    window = deflate_fixed(rgb565, wbits=9)
    out.append(
        Vector(
            "128x64.rgb565.w9.deflate",
            "128x64 RGB565, deflate with a 512-byte window (deflate_window_bits = 9)",
            window,
            {
                "image": "128x64",
                "width": 128,
                "height": 64,
                "format": "RGB565",
                "stride": 256,
                "compression": "deflate",
                "deflate_window_bits": 9,
                "of": "128x64.rgb565.bin",
                "crc32": f"{zlib.crc32(rgb565):08x}",
            },
        )
    )
    return out


def _push_vectors() -> list[Vector]:
    frame1 = _image_128x64(variant=1)
    frame2 = _image_128x64(variant=2)
    sequences: list[tuple[str, str, list[bytes], dict[str, Any]]] = []

    key = push_messages(
        encode(frame1, "RGB565"),
        msg_type=MSG_KEYFRAME,
        fmt="RGB565",
        compression="none",
        frame_id=1,
        region=(0, 0, 128, 64),
        max_message_bytes=4096,
    )
    sequences.append(
        (
            "push.keyframe.rgb565.none",
            "Keyframe 1, 128x64 RGB565, uncompressed, max_message_bytes 4096: 5 chunks",
            key,
            {"frame_id": 1, "max_message_bytes": 4096, "of": "128x64.rgb565.bin"},
        )
    )
    streamed = push_messages(
        encode(frame1, "RGB565"),
        msg_type=MSG_KEYFRAME,
        fmt="RGB565",
        compression="deflate",
        frame_id=7,
        region=(0, 0, 128, 64),
        max_message_bytes=4096,
    )
    sequences.append(
        (
            "push.keyframe.rgb565.deflate",
            "Keyframe 7, 128x64 RGB565, one deflate stream split across messages of 4096",
            streamed,
            {"frame_id": 7, "max_message_bytes": 4096, "of": "128x64.rgb565.bin"},
        )
    )
    region = push_messages(
        encode(crop(frame2, REGION_BOX), "RGB565"),
        msg_type=MSG_REGION,
        fmt="RGB565",
        compression="rle",
        frame_id=2,
        region=REGION_BOX,
        max_message_bytes=4096,
    )
    sequences.append(
        (
            "push.region.rgb565.rle",
            "Region update frame 2: the box (16,8 32x16) recoloured, RGB565, rle, 1 message",
            region,
            {"frame_id": 2, "max_message_bytes": 4096, "applies_to": "push.keyframe.rgb565.none"},
        )
    )
    mono = push_messages(
        encode(frame2, "MONO1"),
        msg_type=MSG_KEYFRAME,
        fmt="MONO1",
        compression="deflate",
        frame_id=3,
        region=(0, 0, 128, 64),
        max_message_bytes=1024,
        extra_flags=FLAG_FULL_REFRESH,
    )
    sequences.append(
        (
            "push.keyframe.mono1.deflate",
            "Keyframe 3, 128x64 MONO1, deflate, full-refresh hint, max_message_bytes 1024",
            mono,
            {"frame_id": 3, "max_message_bytes": 1024},
        )
    )
    mono_region = push_messages(
        encode(crop(frame1, REGION_BOX), "MONO1"),
        msg_type=MSG_REGION,
        fmt="MONO1",
        compression="none",
        frame_id=4,
        region=REGION_BOX,
        max_message_bytes=1024,
    )
    sequences.append(
        (
            "push.region.mono1.none",
            "Region update frame 4 restoring the box in MONO1, uncompressed (64 bytes)",
            mono_region,
            {"frame_id": 4, "max_message_bytes": 1024, "applies_to": "push.keyframe.mono1.deflate"},
        )
    )
    out = []
    for stem, description, messages, meta in sequences:
        for index, message in enumerate(messages):
            out.append(
                Vector(
                    f"{stem}.{index:02d}.bin",
                    f"{description} (message {index + 1} of {len(messages)})",
                    message,
                    {**meta, "sequence": stem, "index": index, "count": len(messages)},
                )
            )
    return out


def _readme(vectors: list[Vector]) -> str:
    lines = [
        "# Display protocol v1 test vectors",
        "",
        "Generated by `scripts/gen_protocol_vectors.py`; do not edit by hand.",
        "`tests/protocol/test_vectors.py` regenerates them and decodes each one.",
        "The layouts are defined in [docs/display-protocol.md](../../../docs/display-protocol.md).",
        "",
        "Source images (RGB888 files are the source pixels, row-major, top-left first):",
        "",
        "- `8x4`: primaries, a grey ramp, RGB565 truncation edges, mixed colours.",
        "- `13x5`: odd width; the last column is white so row padding is visible.",
        "- `128x64`: gradients, a white border and a flat box at x=16 y=8 32x16;",
        "  push frame 2 recolours the box.",
        "",
        "Grey values use BT.601 luma `(19595 R + 38470 G + 7471 B + 32768) >> 16`;",
        "MONO1 is white (1) where grey >= 128. `rle` is PackBits, `deflate` a zlib stream.",
        "",
        "`manifest.json` lists each file with its SHA-256, geometry and CRC-32 of the",
        "uncompressed payload. Files with `byte_exact: false` are checked by decoding only.",
        "",
        "The payload vectors are decoder tests, not frames a server would send: some",
        "(`13x5.rgb888.rle`, `13x5.rgb565.rle`) are larger than the raw payload, which a",
        "server never sends (§8: it sends `none` instead). A decoder must still decode",
        "them; whether it accepts such a `payload_length` in a frame is its choice (§8).",
        "",
        "| File | Bytes | Description |",
        "|---|---:|---|",
    ]
    lines += [f"| `{v.file}` | {len(v.data)} | {v.description} |" for v in vectors]
    return "\n".join(lines) + "\n"


def build() -> dict[str, bytes]:
    """Every generated file, keyed by its path relative to the output directory."""
    vectors = _payload_vectors() + _push_vectors()
    files: dict[str, bytes] = {f"vectors/{v.file}": v.data for v in vectors}
    manifest = {
        "protocol": 1,
        "header_len": HEADER_LEN,
        "vectors": [
            {
                "file": v.file,
                "description": v.description,
                "bytes": len(v.data),
                "sha256": hashlib.sha256(v.data).hexdigest(),
                "byte_exact": v.byte_exact,
                **v.meta,
            }
            for v in vectors
        ],
    }
    files["vectors/manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    files["vectors/README.md"] = _readme(vectors).encode()
    for name, example in EXAMPLES.items():
        text = json.dumps(_resolve(example), indent=2, ensure_ascii=False) + "\n"
        files[f"examples/{name}.json"] = text.encode()
    return files


def write(out_dir: Path) -> list[Path]:
    written = []
    for relative, data in build().items():
        path = out_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written.append(path)
    return written


def main(argv: list[str]) -> int:
    default = Path(__file__).resolve().parent.parent / "protocol" / "v1"
    out_dir = Path(argv[1]) if len(argv) > 1 else default
    written = write(out_dir)
    sys.stdout.write(f"wrote {len(written)} files to {out_dir}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
