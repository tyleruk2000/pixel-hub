"""Encoders against protocol/v1/vectors, byte for byte; header, region and decoder checks."""

from __future__ import annotations

import importlib.util
import json
import struct
import sys
import time
import zlib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from PIL import Image

from pixelhub.devices import encode as enc
from pixelhub.devices.assembler import FrameAssembler
from pixelhub.devices.capabilities import Compression, PixelFormat

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "protocol" / "v1" / "vectors"
MANIFEST = json.loads((VECTORS / "manifest.json").read_text())


def _generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "gen_vectors", ROOT / "scripts" / "gen_protocol_vectors.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GEN = _generator()


def _image(rows: list[list[tuple[int, int, int]]]) -> Image.Image:
    image = Image.new("RGB", (len(rows[0]), len(rows)))
    image.putdata([p for row in rows for p in row])
    return image


IMAGES = {
    "8x4": _image(GEN.IMAGE_8X4),
    "13x5": _image(GEN._image_13x5()),
    "128x64": _image(GEN._image_128x64(variant=1)),
}
PAYLOADS = [v for v in MANIFEST["vectors"] if "image" in v]


@pytest.mark.parametrize("vector", PAYLOADS, ids=lambda v: v["file"])
def test_payload_vectors(vector: dict[str, Any]) -> None:
    image = IMAGES[vector["image"]]
    data = (VECTORS / vector["file"]).read_bytes()
    fmt = vector["format"]
    payload = enc.encode_pixels(image, fmt)
    assert (
        len(payload)
        == enc.stride(fmt, image.width) * image.height
        == vector["stride"] * image.height
    )
    assert f"{zlib.crc32(payload):08x}" == vector["crc32"]
    if vector["compression"] == "none":
        assert payload == data
    elif vector["compression"] == "rle":
        assert enc.packbits(payload, enc.element_size(fmt)) == data
        assert enc.unpackbits(data, enc.element_size(fmt), len(payload)) == payload
    else:  # deflate vectors come from a fixed-Huffman encoder: equal after decoding
        window = vector.get("deflate_window_bits", 15)
        assert enc.inflate(data, window, len(payload)) == payload
        assert enc.inflate(enc.deflate(payload, window), window, len(payload)) == payload
    decoded = enc.decode_pixels(payload, fmt, image.width, image.height)
    assert enc.encode_pixels(decoded, fmt) == payload


def test_rgb565_is_big_endian_and_expands_by_replication() -> None:
    image = Image.new("RGB", (1, 1), (0xF8, 0xFC, 0xF8))
    assert enc.encode_pixels(image, "RGB565") == b"\xff\xff"
    orange = Image.new("RGB", (1, 1), (0xF0, 0x80, 0x10))
    assert enc.encode_pixels(orange, "RGB565") == bytes.fromhex("f402")
    assert enc.decode_pixels(bytes.fromhex("f402"), "RGB565", 1, 1).getpixel((0, 0)) == (
        0xF7,
        0x82,
        0x10,
    )


def test_mono1_white_is_one_msb_first_rows_padded() -> None:
    image = Image.new("RGB", (9, 1), (0, 0, 0))
    image.putpixel((0, 0), (255, 255, 255))
    image.putpixel((8, 0), (255, 255, 255))
    assert enc.encode_pixels(image, "MONO1") == bytes([0b1000_0000, 0b1000_0000])


@pytest.mark.parametrize(
    "stem", ["push.keyframe.rgb565.none", "push.region.rgb565.rle", "push.region.mono1.none"]
)
def test_push_messages_are_byte_identical(stem: str) -> None:
    vectors = sorted(
        (v for v in MANIFEST["vectors"] if v.get("sequence") == stem), key=lambda v: v["index"]
    )
    frame2 = _image(GEN._image_128x64(variant=2))
    fmt: PixelFormat = "MONO1" if "mono1" in stem else "RGB565"
    compression: Compression = "rle" if "rle" in stem else "none"
    if "region" in stem:
        source = frame2 if "rgb565" in stem else IMAGES["128x64"]
        region = enc.encode_region(source, GEN.REGION_BOX, fmt, compression)
        keyframe = False
    else:
        region = enc.encode_region(IMAGES["128x64"], (0, 0, 128, 64), fmt, compression)
        keyframe = True
    messages = enc.chunk_messages(
        region,
        frame_id=vectors[0]["frame_id"],
        keyframe=keyframe,
        max_message_bytes=vectors[0]["max_message_bytes"],
    )
    assert messages == [(VECTORS / v["file"]).read_bytes() for v in vectors]


def test_deflate_push_sequence_reassembles_with_the_assembler() -> None:
    cases: tuple[tuple[str, int, PixelFormat], ...] = (
        ("push.keyframe.rgb565.deflate", 4096, "RGB565"),
        ("push.keyframe.mono1.deflate", 1024, "MONO1"),
    )
    for stem, size, fmt in cases:
        vectors = sorted(
            (v for v in MANIFEST["vectors"] if v.get("sequence") == stem), key=lambda v: v["index"]
        )
        assembler = FrameAssembler(128, 64, size, formats=(fmt,))
        acks = [assembler.receive((VECTORS / v["file"]).read_bytes()) for v in vectors]
        assert all(a is None for a in acks[:-1])
        last = acks[-1]
        assert last is not None
        assert last.result == "shown"
        assert last.full_refresh == (fmt == "MONO1")


def test_header_round_trip_and_rejections() -> None:
    region = enc.encode_region(IMAGES["13x5"], (0, 0, 13, 5), "RGB888", "none")
    message = enc.chunk_messages(region, frame_id=9, keyframe=True, max_message_bytes=1024)[0]
    header = enc.unpack_header(message)
    assert (header.frame_id, header.w, header.h, header.format) == (9, 13, 5, "RGB888")
    assert header.flags == enc.FLAG_FIRST | enc.FLAG_LAST
    bad: dict[str, bytes] = {
        "shorter": message[:35],
        "bad magic": b"PXHX" + message[4:],
        "version": message[:4] + b"\x02" + message[5:],
        "header_len": message[:5] + b"\x20" + message[6:],
        "message type": message[:6] + b"\x03" + message[7:],
        "reserved flag": message[:7] + b"\x08" + message[8:],
        "pixel format": message[:8] + b"\x00" + message[9:],
        "compression": message[:9] + b"\x07" + message[10:],
        "reserved field": message[:10] + b"\x01\x00" + message[12:],
        "at least 1": message[:12] + struct.pack("<I", 0) + message[16:],
    }
    for reason, data in bad.items():
        with pytest.raises(enc.FrameError):
            enc.unpack_header(data)
        del reason
    longer = message[:5] + b"\x28" + message[6:36] + b"\0" * 4 + message[36:]
    assert enc.unpack_header(longer).header_len == 40  # receivers skip what they do not know


def test_assembler_rejects_bad_chunks_and_keeps_the_image() -> None:
    region = enc.encode_region(IMAGES["128x64"], (0, 0, 128, 64), "RGB565", "none")
    messages = enc.chunk_messages(region, frame_id=5, keyframe=True, max_message_bytes=4096)
    good = FrameAssembler(128, 64, 4096)
    for m in messages:
        result = good.receive(m)
    assert result is not None
    assert result.result == "shown"
    shown = good.framebuffer.tobytes()

    def corrupt(index: int, data: bytes) -> str | None:
        assembler = FrameAssembler(128, 64, 4096)
        assembler.framebuffer = Image.frombytes("RGB", (128, 64), shown)
        outcome = None
        for i, m in enumerate(messages):
            outcome = assembler.receive(data if i == index else m)
            if outcome is not None:
                break
        assert assembler.framebuffer.tobytes() == shown  # previous image kept
        return outcome.error if outcome else None

    assert corrupt(1, messages[2]) == "bad_header"  # gap in chunk_offset
    flipped = bytearray(messages[-1])
    flipped[-1] ^= 0xFF
    assert corrupt(len(messages) - 1, bytes(flipped)) == "crc_mismatch"
    # A truncated first chunk is dropped unread; the next chunk has no FIRST chunk to join.
    assert corrupt(0, messages[0][:20]) == "bad_header"
    big = FrameAssembler(128, 64, 1024)
    assert big.receive(messages[0]) is None  # larger than this device's limit: dropped


def test_region_outside_or_unaligned_is_rejected() -> None:
    image = Image.new("RGB", (16, 4))
    region = enc.EncodedRegion(
        "MONO1", "none", (3, 0, 8, 1), enc.encode_pixels(image.crop((0, 0, 8, 1)), "MONO1"), b""
    )
    payload = region.payload
    unaligned = enc.chunk_messages(
        enc.EncodedRegion("MONO1", "none", (3, 0, 8, 1), payload, payload),
        frame_id=2,
        keyframe=False,
        max_message_bytes=1024,
    )
    assert FrameAssembler(16, 4, 1024).receive(unaligned[0]).error == "bad_header"  # type: ignore[union-attr]
    outside = enc.chunk_messages(
        enc.EncodedRegion("MONO1", "none", (8, 3, 16, 2), payload * 4, payload * 4),
        frame_id=2,
        keyframe=False,
        max_message_bytes=1024,
    )
    assert FrameAssembler(16, 4, 1024).receive(outside[0]).error == "bad_header"  # type: ignore[union-attr]


def test_decoders_stop_at_the_frame_size() -> None:
    with pytest.raises(enc.FrameError):
        enc.unpackbits(bytes([0x81, 7]), 1, 100)  # 128 repeats > 100
    with pytest.raises(enc.FrameError):
        enc.unpackbits(bytes([5, 1, 2]), 1, 100)  # literal past the end
    bomb = zlib.compress(b"\0" * 100_000)
    with pytest.raises(enc.FrameError):
        enc.inflate(bomb, 15, 1000)
    with pytest.raises(enc.FrameError):
        enc.inflate(zlib.compress(b"x" * 10), 9, 10)  # window larger than negotiated
    small_window = enc.deflate(b"abc" * 1000, 9)
    assert enc.inflate(small_window, 9, 3000) == b"abc" * 1000


def test_compression_falls_back_to_none_when_it_does_not_help() -> None:
    noise = Image.frombytes("RGB", (16, 16), bytes(range(256)) * 3)
    assert enc.compress(enc.encode_pixels(noise, "RGB888"), "RGB888", "rle")[0] == "none"
    flat = Image.new("RGB", (64, 64), (10, 20, 30))
    used, data = enc.compress(enc.encode_pixels(flat, "RGB565"), "RGB565", "rle")
    assert used == "rle"
    assert len(data) == 32 * 3  # 4096 pixels / 128 per packet, 3 bytes each


def test_changed_box_alignment_merge_and_keyframe_threshold() -> None:
    before = Image.new("RGB", (100, 50))
    after = before.copy()
    after.putpixel((13, 7), (255, 0, 0))
    after.putpixel((20, 9), (255, 0, 0))
    assert enc.changed_box(before, before) is None
    box = enc.changed_box(before, after)
    assert box == (13, 7, 8, 3)
    assert enc.align_box(box, "MONO1", 100) == (8, 7, 16, 3)
    assert enc.align_box((97, 0, 3, 1), "MONO1", 100) == (96, 0, 4, 1)  # may end at the edge
    assert enc.align_box(box, "RGB565", 100) == box
    assert enc.merge_boxes((0, 0, 2, 2), (5, 5, 1, 1)) == (0, 0, 6, 6)
    assert enc.merge_boxes(None, (1, 1, 1, 1)) == (1, 1, 1, 1)
    assert not enc.needs_keyframe((0, 0, 50, 50), 100, 50)
    assert enc.needs_keyframe((0, 0, 51, 50), 100, 50)


def test_etag_ignores_compression_and_covers_geometry() -> None:
    payload = enc.encode_pixels(IMAGES["8x4"], "GRAY8")
    tag = enc.frame_etag("GRAY8", 8, 4, payload)
    assert tag.startswith('"f-')
    assert len(tag) == 20  # quotes, "f-" and 16 hex digits
    assert tag != enc.frame_etag("GRAY8", 4, 8, payload)


def test_encode_speed_informative() -> None:
    """Not a performance claim: prints how long an 800x480 frame takes on this machine."""
    image = Image.effect_mandelbrot((800, 480), (-2, -1.2, 1, 1.2), 50).convert("RGB")
    started = time.perf_counter()
    region = enc.encode_region(image, (0, 0, 800, 480), "RGB565", "deflate")
    mono = enc.encode_region(image, (0, 0, 800, 480), "MONO1", "rle")
    elapsed = time.perf_counter() - started
    print(f"\n800x480 RGB565+deflate and MONO1+rle: {elapsed * 1000:.1f} ms")  # noqa: T201
    assert len(region.payload) == 768_000
    assert len(mono.payload) == 48_000
