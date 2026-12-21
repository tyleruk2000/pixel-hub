"""Display protocol v1: the committed vectors are reproducible and self-consistent.

Self-contained on purpose: nothing from ``pixelhub`` is imported, and the
decoders below are written independently of ``scripts/gen_protocol_vectors.py``
so a layout mistake in the generator cannot hide behind the same mistake here.
Run with ``uv run pytest tests/protocol -q --confcutdir=tests/protocol``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import struct
import sys
import zlib
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
V1 = ROOT / "protocol" / "v1"
VECTORS = V1 / "vectors"
SCHEMAS = V1 / "schemas"
EXAMPLES = V1 / "examples"
GENERATOR = ROOT / "scripts" / "gen_protocol_vectors.py"

MANIFEST = json.loads((VECTORS / "manifest.json").read_text())
ENTRIES = {entry["file"]: entry for entry in MANIFEST["vectors"]}

BPP = {"RGB888": 24, "RGB565": 16, "GRAY8": 8, "GRAY4": 4, "GRAY2": 2, "MONO1": 1}
FORMAT_BY_ID = {1: "RGB888", 2: "RGB565", 3: "GRAY8", 4: "GRAY4", 5: "GRAY2", 6: "MONO1"}
COMPRESSION_BY_ID = {0: "none", 1: "rle", 2: "deflate"}

Value = int | tuple[int, ...]


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_protocol_vectors", GENERATOR)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _read(name: str) -> bytes:
    return (VECTORS / name).read_bytes()


# --- Independent decoders --------------------------------------------------


def unpackbits(data: bytes, unit: int) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        n = data[i]
        i += 1
        if n < 128:
            size = (n + 1) * unit
            assert i + size <= len(data), "literal runs past the end"
            out += data[i : i + size]
            i += size
        elif n > 128:
            assert i + unit <= len(data), "repeat runs past the end"
            out += data[i : i + unit] * (257 - n)
            i += unit
        # 128 is a no-op
    return bytes(out)


def decompress(data: bytes, compression: str, fmt: str, window_bits: int = 15) -> bytes:
    if compression == "none":
        return data
    if compression == "rle":
        return unpackbits(data, 3 if fmt == "RGB888" else 2 if fmt == "RGB565" else 1)
    assert compression == "deflate"
    assert data[0] & 0x0F == 8, "CM must be 8 (deflate)"
    assert (data[0] >> 4) + 8 <= window_bits, "window larger than negotiated"
    assert (data[0] << 8 | data[1]) % 31 == 0, "bad zlib FCHECK"
    return zlib.decompress(data, window_bits)


def decode_pixels(payload: bytes, fmt: str, width: int, height: int) -> list[list[Value]]:
    """Back to one value per pixel: (r, g, b) for colour formats, an integer level otherwise."""
    stride = (width * BPP[fmt] + 7) // 8
    assert len(payload) == stride * height
    rows: list[list[Value]] = []
    for y in range(height):
        row = payload[y * stride : (y + 1) * stride]
        if fmt == "RGB888":
            rows.append([tuple(row[3 * x : 3 * x + 3]) for x in range(width)])
        elif fmt == "RGB565":
            values = [row[2 * x] << 8 | row[2 * x + 1] for x in range(width)]  # big-endian
            rows.append([(v >> 11, (v >> 5) & 0x3F, v & 0x1F) for v in values])
        elif fmt == "GRAY8":
            rows.append([*row])
        else:
            bits = BPP[fmt]
            per_byte = 8 // bits
            mask = (1 << bits) - 1
            levels: list[Value] = []
            for x in range(width):
                byte = row[x // per_byte]
                shift = 8 - bits * (x % per_byte + 1)  # first pixel in the most significant bits
                levels.append((byte >> shift) & mask)
            # Padding bits after the last pixel of the row are zero.
            used = width * bits
            if used % 8:
                assert row[-1] & ((1 << (8 - used % 8)) - 1) == 0
            rows.append(levels)
    return rows


def source_rgb(image: str) -> list[list[tuple[int, ...]]]:
    entry = ENTRIES[f"{image}.rgb888.bin"]
    data = _read(entry["file"])
    w, h = entry["width"], entry["height"]
    return [
        [tuple(data[(y * w + x) * 3 : (y * w + x) * 3 + 3]) for x in range(w)] for y in range(h)
    ]


def pillow_grey(image: str) -> list[list[int]]:
    entry = ENTRIES[f"{image}.rgb888.bin"]
    w, h = entry["width"], entry["height"]
    grey = Image.frombytes("RGB", (w, h), _read(entry["file"])).convert("L")
    data = grey.tobytes()
    return [list(data[y * w : (y + 1) * w]) for y in range(h)]


# --- Regeneration ------------------------------------------------------------


def test_regenerated_output_matches_committed_files(tmp_path: Path) -> None:
    generator = _load_generator()
    written = {p.relative_to(tmp_path).as_posix() for p in generator.write(tmp_path)}
    committed = {f"vectors/{p.name}" for p in VECTORS.iterdir()} | {
        f"examples/{p.name}" for p in EXAMPLES.iterdir()
    }
    assert written == committed
    for relative in sorted(written):
        name = relative.removeprefix("vectors/")
        if ENTRIES.get(name, {}).get("byte_exact", True):
            assert (tmp_path / relative).read_bytes() == (V1 / relative).read_bytes(), relative
        else:
            entry = ENTRIES[name]
            fresh = decompress((tmp_path / relative).read_bytes(), "deflate", entry["format"])
            assert fresh == _read(entry["of"])


@pytest.mark.parametrize("entry", MANIFEST["vectors"], ids=lambda e: e["file"])
def test_manifest_hash_and_size(entry: dict[str, Any]) -> None:
    data = _read(entry["file"])
    assert len(data) == entry["bytes"]
    assert hashlib.sha256(data).hexdigest() == entry["sha256"]


# --- Pixel formats -----------------------------------------------------------

PAYLOADS = [e for e in MANIFEST["vectors"] if "format" in e and "sequence" not in e]


@pytest.mark.parametrize("entry", PAYLOADS, ids=lambda e: e["file"])
def test_payload_decodes_to_the_source_image(entry: dict[str, Any]) -> None:
    fmt, w, h = entry["format"], entry["width"], entry["height"]
    payload = decompress(
        _read(entry["file"]), entry["compression"], fmt, entry.get("deflate_window_bits", 15)
    )
    assert entry["stride"] == (w * BPP[fmt] + 7) // 8
    assert f"{zlib.crc32(payload):08x}" == entry["crc32"]
    if "of" in entry:
        assert payload == _read(entry["of"])
    pixels = decode_pixels(payload, fmt, w, h)
    src = source_rgb(entry["image"])
    greys = pillow_grey(entry["image"])
    for y in range(h):
        for x in range(w):
            r, g, b = src[y][x]
            value = pixels[y][x]
            if fmt == "RGB888":
                assert value == (r, g, b)
            elif fmt == "RGB565":
                assert value == (r >> 3, g >> 2, b >> 3), (x, y)
            elif fmt == "GRAY8":
                assert value == greys[y][x], (x, y)
            elif fmt == "GRAY4":
                assert value == greys[y][x] >> 4
            elif fmt == "GRAY2":
                assert value == greys[y][x] >> 6
            else:
                assert value == (1 if greys[y][x] >= 128 else 0), (x, y)  # 1 = white


def test_rgb565_is_big_endian() -> None:
    """Pixel (2, 0) of the 8x4 image is pure red: 0xF800 on the wire as F8 00."""
    data = _read("8x4.rgb565.bin")
    assert data[4:6] == b"\xf8\x00"
    assert data[6:8] == b"\x07\xe0"  # green
    assert data[8:10] == b"\x00\x1f"  # blue


def test_mono1_bit_order_and_padding() -> None:
    """Row 0 of 8x4 is black, white, then colours; 13x5 rows take two bytes each."""
    row0 = _read("8x4.mono1.bin")[0]
    assert row0 >> 7 == 0  # black, most significant bit first
    assert (row0 >> 6) & 1 == 1  # white
    assert len(_read("13x5.mono1.bin")) == 2 * 5
    assert len(_read("13x5.gray4.bin")) == 7 * 5
    assert len(_read("13x5.gray2.bin")) == 4 * 5


def test_crc32_check_value() -> None:
    assert zlib.crc32(b"123456789") == 0xCBF43926


# --- Push messages -----------------------------------------------------------

HEADER = struct.Struct("<4sBBBBBBHIHHHHIII")
HEADER_FIELDS = [  # the table in display-protocol.md §6.4
    "magic",
    "version",
    "header_len",
    "type",
    "flags",
    "format",
    "compression",
    "reserved",
    "frame_id",
    "x",
    "y",
    "w",
    "h",
    "payload_length",
    "chunk_offset",
    "crc32",
]


def _sequences() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for entry in MANIFEST["vectors"]:
        if "sequence" in entry:
            out.setdefault(entry["sequence"], []).append(entry)
    return out


SEQUENCES = _sequences()


def _reassemble(stem: str) -> tuple[dict[str, Any], bytes]:
    entries = sorted(SEQUENCES[stem], key=lambda e: e["index"])
    encoded = bytearray()
    first: dict[str, Any] = {}
    for position, entry in enumerate(entries):
        message = _read(entry["file"])
        assert len(message) <= entry["max_message_bytes"]
        fields = HEADER.unpack_from(message)
        header = dict(zip(HEADER_FIELDS, fields, strict=True))
        assert header["magic"] == b"PXHF"
        assert header["version"] == 1
        assert header["header_len"] == HEADER.size == 36
        assert header["reserved"] == 0
        assert header["flags"] & 0xF8 == 0
        assert bool(header["flags"] & 0x01) == (position == 0)
        assert bool(header["flags"] & 0x02) == (position == len(entries) - 1)
        assert header["chunk_offset"] == len(encoded)
        if position == 0:
            first = header
        else:
            for key in ("type", "format", "compression", "frame_id", "x", "y", "w", "h"):
                assert header[key] == first[key], key
            assert header["payload_length"] == first["payload_length"]
            assert header["crc32"] == first["crc32"]
        encoded += message[header["header_len"] :]
    assert len(encoded) == first["payload_length"]
    fmt = FORMAT_BY_ID[first["format"]]
    payload = decompress(bytes(encoded), COMPRESSION_BY_ID[first["compression"]], fmt)
    assert zlib.crc32(payload) == first["crc32"]
    assert len(payload) == (first["w"] * BPP[fmt] + 7) // 8 * first["h"]
    assert entries[0]["frame_id"] == first["frame_id"]
    return first, payload


@pytest.mark.parametrize("stem", sorted(SEQUENCES))
def test_push_sequence_reassembles(stem: str) -> None:
    header, _ = _reassemble(stem)
    if header["type"] == 1:  # keyframe
        assert (header["x"], header["y"]) == (0, 0)
    else:
        assert header["type"] == 2


def test_deflate_stream_decodes_chunk_by_chunk() -> None:
    """A device can inflate each message as it arrives, without holding the whole stream."""
    entries = sorted(SEQUENCES["push.keyframe.rgb565.deflate"], key=lambda e: e["index"])
    assert len(entries) > 1
    inflater = zlib.decompressobj(15)
    out = bytearray()
    for entry in entries:
        message = _read(entry["file"])
        out += inflater.decompress(message[HEADER.size :])
    out += inflater.flush()
    assert inflater.eof
    assert bytes(out) == _read("128x64.rgb565.bin")


def _blit(frame: bytearray, frame_w: int, fmt: str, header: dict[str, Any], region: bytes) -> None:
    bits = BPP[fmt]
    frame_stride = (frame_w * bits + 7) // 8
    region_stride = (header["w"] * bits + 7) // 8
    assert (header["x"] * bits) % 8 == 0, "region must start on a byte boundary"
    start = header["x"] * bits // 8
    for row in range(header["h"]):
        at = (header["y"] + row) * frame_stride + start
        frame[at : at + region_stride] = region[row * region_stride : (row + 1) * region_stride]


@pytest.mark.parametrize(
    ("keyframe", "update", "expected", "fmt"),
    [
        ("push.keyframe.rgb565.none", "push.region.rgb565.rle", "variant2", "RGB565"),
        ("push.keyframe.mono1.deflate", "push.region.mono1.none", "128x64.mono1.bin", "MONO1"),
    ],
)
def test_region_update_applies_to_keyframe(
    keyframe: str, update: str, expected: str, fmt: str
) -> None:
    generator = _load_generator()
    key_header, key_payload = _reassemble(keyframe)
    region_header, region_payload = _reassemble(update)
    assert region_header["frame_id"] > key_header["frame_id"]
    frame = bytearray(key_payload)
    _blit(frame, key_header["w"], fmt, region_header, region_payload)
    if expected == "variant2":
        want = generator.encode(generator._image_128x64(variant=2), fmt)
    else:
        want = _read(expected)
    assert bytes(frame) == want


def test_full_refresh_hint_only_on_the_mono_keyframe() -> None:
    for stem, entries in SEQUENCES.items():
        flags = HEADER.unpack_from(_read(entries[0]["file"]))[4]
        assert bool(flags & 0x04) == (stem == "push.keyframe.mono1.deflate"), stem


# --- JSON schemas and examples --------------------------------------------


class SchemaError(AssertionError):
    pass


_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def _type_ok(value: Any, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


def validate(value: Any, schema: dict[str, Any], path: str = "$", *, strict: bool = True) -> None:  # noqa: PLR0912
    """The subset of JSON Schema 2020-12 the protocol schemas use.

    ``strict`` rejects properties a schema does not name, to catch typos in the
    examples; receivers must still ignore unknown fields (§1.4).
    """
    if "$ref" in schema:
        validate(value, json.loads((SCHEMAS / schema["$ref"]).read_text()), path, strict=strict)
        return
    if "oneOf" in schema:
        matches = 0
        for option in schema["oneOf"]:
            try:
                validate(value, option, path, strict=strict)
            except SchemaError:
                continue
            matches += 1
        if matches != 1:
            raise SchemaError(f"{path}: matches {matches} oneOf options")
        return
    if "const" in schema and value != schema["const"]:
        raise SchemaError(f"{path}: expected {schema['const']!r}")
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(value, n) for n in names):
            raise SchemaError(f"{path}: {value!r} is not {names}")
    if value is None:
        return
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: {value!r} not in enum")
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(f"{path}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(f"{path}: above maximum")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", 1 << 30):
            raise SchemaError(f"{path}: length {len(value)} out of range")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise SchemaError(f"{path}: {value!r} does not match {schema['pattern']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 1 << 30):
            raise SchemaError(f"{path}: {len(value)} items out of range")
        if schema.get("uniqueItems") and len({json.dumps(v) for v in value}) != len(value):
            raise SchemaError(f"{path}: items not unique")
        for i, item in enumerate(value):
            validate(item, schema.get("items", {}), f"{path}[{i}]", strict=strict)
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                raise SchemaError(f"{path}: missing {key}")
        for key, item in value.items():
            if key in props:
                validate(item, props[key], f"{path}.{key}", strict=strict)
            elif strict and "properties" in schema:
                raise SchemaError(f"{path}: unexpected property {key}")


EXAMPLE_SCHEMAS = {
    "capabilities.eink": "capabilities",
    "capabilities.lcd": "capabilities",
    "register-request": "register-request",
    "capabilities-update": "capabilities-update",
    "register-response": "register-response",
    "pairing-status.pending": "pairing-status",
    "pairing-status.approved": "pairing-status",
    "info": "info",
    "config.eink": "config",
    "status": "status",
    "input": "input",
    "ws.hello": "ws-hello",
    "ws.welcome": "ws-welcome",
    "ws.config": "ws-config",
    "ws.ack": "ws-ack",
    "ws.ack-error": "ws-ack",
    "ws.input": "ws-input",
    "ws.status": "ws-status",
    "ws.command": "ws-command",
    "ws.command-result": "ws-command-result",
    "ws.error": "ws-error",
    "error": "error",
}


def test_every_example_has_a_schema() -> None:
    assert {p.stem for p in EXAMPLES.glob("*.json")} == set(EXAMPLE_SCHEMAS)
    used = set(EXAMPLE_SCHEMAS.values())
    assert {p.stem for p in SCHEMAS.glob("*.json")} == used


@pytest.mark.parametrize(("example", "schema"), sorted(EXAMPLE_SCHEMAS.items()))
def test_example_matches_schema(example: str, schema: str) -> None:
    document = json.loads((EXAMPLES / f"{example}.json").read_text())
    validate(document, json.loads((SCHEMAS / f"{schema}.json").read_text()))


def test_schemas_reject_bad_documents() -> None:
    caps = json.loads((EXAMPLES / "capabilities.eink.json").read_text())
    schema = json.loads((SCHEMAS / "capabilities.json").read_text())
    mutations: list[Callable[[dict[str, Any]], object]] = [
        lambda d: d.update(pixel_formats=["RGB565LE"]),
        lambda d: d.update(native_width=0),
        lambda d: d.pop("transport"),
        lambda d: d.update(id="has space"),
        lambda d: d["transport"].update(max_message_bytes=512),
    ]
    for mutate in mutations:
        bad = json.loads(json.dumps(caps))
        mutate(bad)
        with pytest.raises(SchemaError):
            validate(bad, schema)
    event = {"events": [{"kind": "swipe", "x": 1, "y": 1, "t_ms": 0}]}  # no direction
    with pytest.raises(SchemaError):
        validate(event, json.loads((SCHEMAS / "input.json").read_text()))
