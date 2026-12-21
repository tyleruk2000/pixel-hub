"""Pixel formats, compression and binary frame messages (docs/display-protocol.md §6-§8).

Pure functions over Pillow images and bytes. The hot paths use Pillow and
C-level bytes operations, never a Python loop per pixel: a Pi encodes an
800x480 frame in milliseconds. ``protocol/v1/vectors`` pins every layout.
"""

from __future__ import annotations

import hashlib
import re
import struct
import zlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from PIL import Image, ImageChops

if TYPE_CHECKING:
    from pixelhub.devices.capabilities import Compression, PixelFormat

FORMAT_IDS: Final[dict[PixelFormat, int]] = {
    "RGB888": 1,
    "RGB565": 2,
    "GRAY8": 3,
    "GRAY4": 4,
    "GRAY2": 5,
    "MONO1": 6,
}
FORMATS_BY_ID: Final[dict[int, PixelFormat]] = {v: k for k, v in FORMAT_IDS.items()}
BITS_PER_PIXEL: Final[dict[PixelFormat, int]] = {
    "RGB888": 24,
    "RGB565": 16,
    "GRAY8": 8,
    "GRAY4": 4,
    "GRAY2": 2,
    "MONO1": 1,
}
COMPRESSION_IDS: Final[dict[Compression, int]] = {"none": 0, "rle": 1, "deflate": 2}
COMPRESSIONS_BY_ID: Final[dict[int, Compression]] = {v: k for k, v in COMPRESSION_IDS.items()}

MONO1_THRESHOLD = 128
"""Reference conversion (§7.3): grey >= 128 is white."""
DEFLATE_LEVEL = 6
PACKBITS_MAX = 128


class FrameError(ValueError):
    """Bytes that do not follow the protocol (bad header, bad payload, bad compression)."""


# -- pixel formats (§7) --------------------------------------------------------------------


def stride(fmt: PixelFormat, width: int) -> int:
    """Bytes per row: rows are packed with no gap, padded to a whole byte."""
    return (width * BITS_PER_PIXEL[fmt] + 7) // 8


def payload_length(fmt: PixelFormat, width: int, height: int) -> int:
    return stride(fmt, width) * height


def _or_bytes(a: bytes, b: bytes) -> bytes:
    """Bitwise OR of two equally long byte strings (big-int arithmetic runs in C)."""
    return (int.from_bytes(a, "big") | int.from_bytes(b, "big")).to_bytes(len(a), "big")


def _pack(levels: Image.Image, bits: int) -> bytes:
    """Pack an ``L`` image of values below ``2**bits`` MSB-first, rows padded with zeros."""
    per_byte = 8 // bits
    width, height = levels.size
    padded_width = -(-width // per_byte) * per_byte
    if padded_width != width:
        page = Image.new("L", (padded_width, height))
        page.paste(levels, (0, 0))
        levels = page
    data = levels.tobytes()
    out = bytes(len(data) // per_byte)
    for i in range(per_byte):
        shift = 8 - bits * (i + 1)
        part = data[i::per_byte]
        out = _or_bytes(out, part.translate(_SHIFT_TABLES[shift]))
    return out


_SHIFT_TABLES: Final = {s: bytes((v << s) & 0xFF for v in range(256)) for s in range(8)}


def encode_pixels(image: Image.Image, fmt: PixelFormat) -> bytes:
    """``image`` (RGB) as a §7 payload, using the reference conversions of §7.3."""
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    if fmt == "RGB888":
        return rgb.tobytes()
    if fmt == "RGB565":
        r, g, b = rgb.split()
        high = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
        low = ImageChops.add(g.point(lambda v: (v << 3) & 0xE0), b.point(lambda v: v >> 3))
        return Image.merge("LA", (high, low)).tobytes()  # big-endian: high byte first
    grey = rgb.convert("L")  # BT.601 in fixed point, exactly §7.3
    if fmt == "GRAY8":
        return grey.tobytes()
    if fmt == "GRAY4":
        return _pack(grey.point(lambda v: v >> 4), 4)
    if fmt == "GRAY2":
        return _pack(grey.point(lambda v: v >> 6), 2)
    if fmt == "MONO1":
        return _pack(grey.point(lambda v: 1 if v >= MONO1_THRESHOLD else 0), 1)
    raise FrameError(f"unknown pixel format {fmt!r}")


def _unpack(data: bytes, bits: int, width: int, height: int) -> Image.Image:
    """The inverse of ``_pack``: an ``L`` image of levels 0..2**bits-1 (padding dropped)."""
    per_byte = 8 // bits
    row = stride_bits(width, bits)
    planes = [
        Image.frombytes("L", (row, height), data.translate(_UNPACK_TABLES[(bits, i)]))
        for i in range(per_byte)
    ]
    # Interleave the planes: each output byte i of a group of per_byte pixels comes from plane i.
    merged = bytearray(row * per_byte * height)
    for i, plane in enumerate(planes):
        merged[i::per_byte] = plane.tobytes()
    return Image.frombytes("L", (row * per_byte, height), bytes(merged)).crop((0, 0, width, height))


def stride_bits(width: int, bits: int) -> int:
    return (width * bits + 7) // 8


_UNPACK_TABLES: Final = {
    (bits, i): bytes((v >> (8 - bits * (i + 1))) & ((1 << bits) - 1) for v in range(256))
    for bits in (1, 2, 4)
    for i in range(8 // bits)
}
_LEVEL_SCALE: Final = {1: 255, 2: 85, 4: 17}


def decode_pixels(payload: bytes, fmt: PixelFormat, width: int, height: int) -> Image.Image:
    """A §7 payload back to an RGB image (devices' view: RGB565 expands by bit replication)."""
    expected = payload_length(fmt, width, height)
    if len(payload) != expected:
        raise FrameError(
            f"{fmt} {width}x{height} payload is {len(payload)} bytes, expected {expected}"
        )
    if fmt == "RGB888":
        return Image.frombytes("RGB", (width, height), payload)
    if fmt == "RGB565":
        high, low = Image.frombytes("LA", (width, height), payload).split()
        r = high.point(lambda v: (v & 0xF8) | (v >> 5))
        g = ImageChops.add(
            high.point(lambda v: ((v & 7) << 5) | ((v & 7) >> 1)),
            low.point(lambda v: (v >> 5) << 2),
        )
        b = low.point(lambda v: ((v & 0x1F) << 3) | ((v & 0x1F) >> 2))
        return Image.merge("RGB", (r, g, b))
    if fmt == "GRAY8":
        return Image.frombytes("L", (width, height), payload).convert("RGB")
    bits = BITS_PER_PIXEL[fmt]
    factor = _LEVEL_SCALE[bits]
    levels = _unpack(payload, bits, width, height)
    return levels.point(lambda v: v * factor).convert("RGB")


def quantise(image: Image.Image, fmt: PixelFormat) -> Image.Image:
    """What a device in ``fmt`` shows for ``image`` (for previews and the emulator)."""
    return decode_pixels(encode_pixels(image, fmt), fmt, image.width, image.height)


def frame_etag(fmt: PixelFormat, width: int, height: int, payload: bytes) -> str:
    """§5.1: the first 8 bytes of SHA-256 over format id, width, height (u16 LE) and payload."""
    digest = hashlib.sha256()
    digest.update(struct.pack("<BHH", FORMAT_IDS[fmt], width, height))
    digest.update(payload)
    return f'"f-{digest.hexdigest()[:16]}"'


# -- compression (§8) ----------------------------------------------------------------------


def element_size(fmt: PixelFormat) -> int:
    """PackBits counts whole pixels for 24/16-bit formats and bytes for the others."""
    return max(1, BITS_PER_PIXEL[fmt] // 8)


_RUNS: Final = {
    unit: re.compile(rb"(" + b"." * unit + rb")\1+|" + b"." * unit, re.DOTALL) for unit in (1, 2, 3)
}


def packbits(data: bytes, unit: int) -> bytes:
    """PackBits over ``unit``-byte elements: runs of 2+ equal elements repeat, the rest are
    literals of up to 128 (the reference encoder of §8.2, byte for byte)."""
    if len(data) % unit:
        raise FrameError("payload is not a whole number of elements")
    out = bytearray()
    literal = bytearray()

    def flush() -> None:
        for start in range(0, len(literal), PACKBITS_MAX * unit):
            chunk = literal[start : start + PACKBITS_MAX * unit]
            out.append(len(chunk) // unit - 1)
            out.extend(chunk)
        literal.clear()

    for match in _RUNS[unit].finditer(data):
        element = match.group(1)
        if element is None:
            literal.extend(match.group(0))
            continue
        flush()
        count = (match.end() - match.start()) // unit
        while count >= 2:  # noqa: PLR2004 - a repeat packet covers 2..128 elements
            run = min(count, PACKBITS_MAX)
            out.append((1 - run) & 0xFF)
            out.extend(element)
            count -= run
        if count:
            literal.extend(element)
    flush()
    return bytes(out)


def unpackbits(data: bytes, unit: int, limit: int) -> bytes:
    """Decode PackBits, refusing to write more than ``limit`` bytes or read past the input."""
    out = bytearray()
    i, n = 0, len(data)
    while i < n:
        header = data[i]
        i += 1
        if header < PACKBITS_MAX:
            size = (header + 1) * unit
            if i + size > n:
                raise FrameError("rle literal runs past the end of the data")
            chunk = data[i : i + size]
            i += size
        elif header > PACKBITS_MAX:
            if i + unit > n:
                raise FrameError("rle repeat runs past the end of the data")
            chunk = data[i : i + unit] * (257 - header)
            i += unit
        else:
            continue  # 128 is a no-op
        if len(out) + len(chunk) > limit:
            raise FrameError("rle output is longer than the frame")
        out += chunk
    return bytes(out)


def deflate(data: bytes, window_bits: int = 15) -> bytes:
    """A zlib stream whose window never exceeds ``2**window_bits`` bytes (§8.3)."""
    compressor = zlib.compressobj(DEFLATE_LEVEL, zlib.DEFLATED, window_bits)
    return compressor.compress(data) + compressor.flush()


def inflate(data: bytes, window_bits: int, limit: int) -> bytes:
    """Decode a zlib stream, stopping with an error past ``limit`` bytes of output."""
    if len(data) < 2 or data[0] & 0x0F != 8 or (data[0] >> 4) + 8 > window_bits:  # noqa: PLR2004
        raise FrameError("not a zlib stream within the negotiated window")
    decompressor = zlib.decompressobj(window_bits)
    try:
        out = decompressor.decompress(data, limit + 1)
    except zlib.error as exc:
        raise FrameError(f"bad deflate data: {exc}") from exc
    if len(out) > limit:
        raise FrameError("deflate output is longer than the frame")
    if not decompressor.eof:
        raise FrameError("deflate stream is truncated")
    return out


def compress(
    payload: bytes, fmt: PixelFormat, compression: Compression, window_bits: int = 15
) -> tuple[Compression, bytes]:
    """``payload`` compressed, or ``("none", payload)`` when compression would not help (§8)."""
    if compression == "rle":
        data = packbits(payload, element_size(fmt))
    elif compression == "deflate":
        data = deflate(payload, window_bits)
    else:
        return "none", payload
    return (compression, data) if len(data) < len(payload) else ("none", payload)


def decompress(
    data: bytes, fmt: PixelFormat, compression: Compression, limit: int, window_bits: int = 15
) -> bytes:
    if compression == "none":
        if len(data) > limit:
            raise FrameError("payload is longer than the frame")
        return data
    if compression == "rle":
        return unpackbits(data, element_size(fmt), limit)
    return inflate(data, window_bits, limit)


# -- binary messages (§6.4, §6.5) ----------------------------------------------------------

MAGIC: Final = b"PXHF"
HEADER: Final = struct.Struct("<4sBBBBBBHIHHHHIII")
HEADER_LEN: Final = HEADER.size
KEYFRAME, REGION = 1, 2
FLAG_FIRST, FLAG_LAST, FLAG_FULL_REFRESH = 0x01, 0x02, 0x04
_KNOWN_FLAGS = FLAG_FIRST | FLAG_LAST | FLAG_FULL_REFRESH

MessageType = Literal[1, 2]


@dataclass(frozen=True, slots=True)
class Header:
    type: int
    flags: int
    format: PixelFormat
    compression: Compression
    frame_id: int
    x: int
    y: int
    w: int
    h: int
    payload_length: int
    """Compressed bytes of the whole frame or region (all chunks)."""
    chunk_offset: int
    crc32: int
    """CRC-32 of the uncompressed region payload."""
    header_len: int = HEADER_LEN

    def pack(self) -> bytes:
        return HEADER.pack(
            MAGIC,
            1,
            HEADER_LEN,
            self.type,
            self.flags,
            FORMAT_IDS[self.format],
            COMPRESSION_IDS[self.compression],
            0,
            self.frame_id,
            self.x,
            self.y,
            self.w,
            self.h,
            self.payload_length,
            self.chunk_offset,
            self.crc32,
        )


def unpack_header(message: bytes) -> Header:
    """Parse and check a message header (raises ``FrameError`` with a reason)."""
    if len(message) < HEADER_LEN:
        raise FrameError("message is shorter than the 36-byte header")
    fields = HEADER.unpack_from(message)
    magic, version, header_len, msg_type, flags, fmt_id, comp_id, reserved = fields[:8]
    if magic != MAGIC:
        raise FrameError("bad magic")
    if version != 1:
        raise FrameError(f"unsupported header version {version}")
    if header_len < HEADER_LEN or header_len > len(message):
        raise FrameError(f"bad header_len {header_len}")
    if msg_type not in (KEYFRAME, REGION):
        raise FrameError(f"unknown message type {msg_type}")
    if flags & ~_KNOWN_FLAGS:
        raise FrameError("reserved flag bits are set")
    if fmt_id not in FORMATS_BY_ID:
        raise FrameError(f"unknown pixel format id {fmt_id}")
    if comp_id not in COMPRESSIONS_BY_ID:
        raise FrameError(f"unknown compression id {comp_id}")
    if reserved != 0:
        raise FrameError("reserved field is not zero")
    frame_id, x, y, w, h, length, offset, crc = fields[8:]
    if frame_id == 0 or w == 0 or h == 0:
        raise FrameError("frame_id, w and h must be at least 1")
    return Header(
        msg_type,
        flags,
        FORMATS_BY_ID[fmt_id],
        COMPRESSIONS_BY_ID[comp_id],
        frame_id,
        x,
        y,
        w,
        h,
        length,
        offset,
        crc,
        header_len,
    )


@dataclass(frozen=True, slots=True)
class EncodedRegion:
    """One frame or region, ready to send: pixels encoded and compressed."""

    format: PixelFormat
    compression: Compression
    box: tuple[int, int, int, int]
    """x, y, w, h in native pixels."""
    payload: bytes
    """Uncompressed (§7)."""
    data: bytes
    """As sent (§8)."""

    @property
    def crc32(self) -> int:
        return zlib.crc32(self.payload)


def encode_region(
    image: Image.Image,
    box: tuple[int, int, int, int],
    fmt: PixelFormat,
    compression: Compression,
    window_bits: int = 15,
) -> EncodedRegion:
    x, y, w, h = box
    crop = (
        image
        if (x, y, w, h) == (0, 0, image.width, image.height)
        else image.crop((x, y, x + w, y + h))
    )
    payload = encode_pixels(crop, fmt)
    used, data = compress(payload, fmt, compression, window_bits)
    return EncodedRegion(fmt, used, box, payload, data)


def chunk_messages(
    region: EncodedRegion, *, frame_id: int, keyframe: bool, max_message_bytes: int, flags: int = 0
) -> list[bytes]:
    """Split a frame or region into binary messages of at most ``max_message_bytes`` (§6.5)."""
    room = max_message_bytes - HEADER_LEN
    if room < 1:
        raise ValueError("max_message_bytes leaves no room for data")
    data = region.data
    chunks = [data[i : i + room] for i in range(0, len(data), room)] or [b""]
    x, y, w, h = region.box
    crc = region.crc32
    messages = []
    offset = 0
    for index, chunk in enumerate(chunks):
        chunk_flags = flags
        chunk_flags |= FLAG_FIRST if index == 0 else 0
        chunk_flags |= FLAG_LAST if index == len(chunks) - 1 else 0
        header = Header(
            KEYFRAME if keyframe else REGION,
            chunk_flags,
            region.format,
            region.compression,
            frame_id,
            x,
            y,
            w,
            h,
            len(data),
            offset,
            crc,
        )
        messages.append(header.pack() + chunk)
        offset += len(chunk)
    return messages


# -- region diffing (§6.4, §6.6) -----------------------------------------------------------

Box = tuple[int, int, int, int]


def changed_box(previous: Image.Image, current: Image.Image) -> Box | None:
    """The bounding box (x, y, w, h) of every pixel that differs, or None if none does."""
    bbox = ImageChops.difference(previous, current).getbbox()
    if bbox is None:
        return None
    left, top, right, bottom = bbox
    return left, top, right - left, bottom - top


def merge_boxes(a: Box | None, b: Box | None) -> Box | None:
    """The union bounding box of two boxes."""
    if a is None or b is None:
        return a or b
    left, top = min(a[0], b[0]), min(a[1], b[1])
    right, bottom = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return left, top, right - left, bottom - top


def align_box(box: Box, fmt: PixelFormat, width: int) -> Box:
    """Widen ``box`` so rows start and end on byte boundaries in packed formats (§6.4)."""
    bits = BITS_PER_PIXEL[fmt]
    if bits >= 8:  # noqa: PLR2004
        return box
    per_byte = 8 // bits
    x, y, w, h = box
    left = x - x % per_byte
    right = min(width, -(-(x + w) // per_byte) * per_byte)
    return left, y, right - left, h


def needs_keyframe(box: Box, width: int, height: int, threshold: float = 0.5) -> bool:
    """§6.6: a change covering more than ``threshold`` of the screen is sent whole."""
    return box[2] * box[3] > threshold * width * height
