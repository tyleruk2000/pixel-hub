"""Receiving frames as a device does: chunk reassembly, decoding, checks, region updates.

The reference for firmware (docs/display-protocol.md §6.5, §12.4): every field is
checked before anything is shown, allocations are bounded by the device's own
limits, and a bad frame leaves the previous image untouched.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from PIL import Image

from pixelhub.devices.encode import (
    BITS_PER_PIXEL,
    FLAG_FIRST,
    FLAG_FULL_REFRESH,
    FLAG_LAST,
    KEYFRAME,
    FrameError,
    Header,
    decode_pixels,
    decompress,
    stride,
    unpack_header,
)

if TYPE_CHECKING:
    from pixelhub.devices.capabilities import Compression, PixelFormat

AckError = Literal["crc_mismatch", "decode_error", "bad_header", "too_large"]


@dataclass(frozen=True, slots=True)
class Ack:
    frame_id: int
    result: Literal["shown", "error"]
    error: AckError | None = None
    full_refresh: bool = False

    def message(self) -> dict[str, object]:
        body: dict[str, object] = {"type": "ack", "frame_id": self.frame_id, "result": self.result}
        if self.error:
            body["error"] = self.error
        return body


@dataclass
class FrameAssembler:
    """Reassembles chunked messages into a native framebuffer (RGB, for inspection)."""

    width: int
    height: int
    max_message_bytes: int
    window_bits: int = 15
    formats: tuple[PixelFormat, ...] = ("RGB888", "RGB565", "GRAY8", "GRAY4", "GRAY2", "MONO1")
    compressions: tuple[Compression, ...] = ("none", "rle", "deflate")
    framebuffer: Image.Image = field(init=False)
    _first: Header | None = field(default=None, init=False)
    _data: bytearray = field(default_factory=bytearray, init=False)
    frames_shown: int = field(default=0, init=False)
    last_frame_id: int | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.framebuffer = Image.new("RGB", (self.width, self.height))

    def receive(self, message: bytes) -> Ack | None:
        """One binary message; an ``Ack`` once a frame completed or failed, else None."""
        if len(message) > self.max_message_bytes:
            return self._fail(None, "too_large")
        try:
            header = unpack_header(message)
        except FrameError:
            return self._fail(self._first, "bad_header")
        data = message[header.header_len :]
        try:
            self._accept(header, data)
        except FrameError:
            return self._fail(header, "bad_header")
        if not header.flags & FLAG_LAST:
            return None
        first, self._first = self._first, None
        payload_data, self._data = bytes(self._data), bytearray()
        assert first is not None  # noqa: S101 - _accept requires a FIRST chunk
        return self._complete(first, payload_data)

    def _accept(self, header: Header, data: bytes) -> None:
        if header.flags & FLAG_FIRST:
            self._first, self._data = None, bytearray()
            self._check_new(header)
            self._first = header
        first = self._first
        if first is None:
            raise FrameError("chunk without a FIRST chunk")
        if _identity(first) != _identity(header):
            raise FrameError("chunk header disagrees with the first chunk")
        if header.chunk_offset != len(self._data):
            raise FrameError("gap or overlap in chunk_offset")
        if len(self._data) + len(data) > header.payload_length:
            raise FrameError("data beyond payload_length")
        self._data += data

    def _check_new(self, header: Header) -> None:
        if header.format not in self.formats or header.compression not in self.compressions:
            raise FrameError("format or compression not supported")
        x, y, w, h = header.x, header.y, header.w, header.h
        if header.type == KEYFRAME and (x, y, w, h) != (0, 0, self.width, self.height):
            raise FrameError("keyframe does not cover the framebuffer")
        if x + w > self.width or y + h > self.height:
            raise FrameError("region outside the framebuffer")
        bits = BITS_PER_PIXEL[header.format]
        if bits < 8:  # noqa: PLR2004
            per_byte = 8 // bits
            if x % per_byte or (w % per_byte and x + w != self.width):
                raise FrameError("packed region not byte-aligned")
        limit = stride(header.format, w) * h
        if header.payload_length > limit and header.compression != "none":
            raise FrameError("compressed payload larger than the frame")

    def _complete(self, header: Header, data: bytes) -> Ack:
        if len(data) != header.payload_length:
            return self._error(header, "bad_header")
        expected = stride(header.format, header.w) * header.h
        try:
            payload = decompress(
                data, header.format, header.compression, expected, self.window_bits
            )
        except FrameError:
            return self._error(header, "decode_error")
        if len(payload) != expected:
            return self._error(header, "decode_error")
        if zlib.crc32(payload) != header.crc32:
            return self._error(header, "crc_mismatch")
        region = decode_pixels(payload, header.format, header.w, header.h)
        self.framebuffer.paste(region, (header.x, header.y))
        self.frames_shown += 1
        self.last_frame_id = header.frame_id
        return Ack(header.frame_id, "shown", full_refresh=bool(header.flags & FLAG_FULL_REFRESH))

    def _fail(self, header: Header | None, error: AckError) -> Ack | None:
        """Discard the frame; an error ack if something identifies it (else drop silently)."""
        self._first, self._data = None, bytearray()
        return None if header is None else Ack(header.frame_id, "error", error)

    def _error(self, header: Header, error: AckError) -> Ack:
        self._first, self._data = None, bytearray()
        return Ack(header.frame_id, "error", error)


def _identity(header: Header) -> tuple[object, ...]:
    """Every header field the chunks of one frame share (all but flags and offset)."""
    return (
        header.type,
        header.format,
        header.compression,
        header.frame_id,
        header.x,
        header.y,
        header.w,
        header.h,
        header.payload_length,
        header.crc32,
    )
