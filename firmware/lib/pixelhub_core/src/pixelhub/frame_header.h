// Binary frame header (display-protocol.md §6.4) and frame-level errors.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/pixel_format.h"

namespace pixelhub {

constexpr size_t kFrameHeaderLen = 36;

enum class FrameType : uint8_t { Keyframe = 1, Region = 2 };

namespace frame_flags {
constexpr uint8_t kFirst = 0x01;
constexpr uint8_t kLast = 0x02;
constexpr uint8_t kFullRefresh = 0x04;
constexpr uint8_t kReservedMask = 0xF8;
}  // namespace frame_flags

struct FrameHeader {
  uint8_t version = 1;
  uint8_t header_len = kFrameHeaderLen;
  FrameType type = FrameType::Keyframe;
  uint8_t flags = 0;
  PixelFormat format = PixelFormat::Invalid;
  Compression compression = Compression::None;
  uint32_t frame_id = 0;
  uint16_t x = 0, y = 0, w = 0, h = 0;
  uint32_t payload_length = 0;
  uint32_t chunk_offset = 0;
  uint32_t crc32 = 0;

  bool first() const { return flags & frame_flags::kFirst; }
  bool last() const { return flags & frame_flags::kLast; }
  bool full_refresh() const { return flags & frame_flags::kFullRefresh; }
  // stride(w) × h, the uncompressed size of this frame's or region's payload.
  uint32_t uncompressed_length() const;
};

enum class FrameError : uint8_t {
  None = 0,
  Truncated,         // message shorter than header_len
  BadMagic,
  BadVersion,
  BadHeaderLen,
  BadType,
  BadFlags,
  BadFormat,
  BadCompression,
  BadReserved,
  BadFrameId,
  BadGeometry,       // w or h is 0, keyframe not at 0,0 native size
  OutOfBounds,       // region outside the native framebuffer
  Misaligned,        // sub-byte format region not on byte boundaries
  BadPayloadLength,  // inconsistent with format/size/compression
  WrongFormat,       // format the device does not display
  UnsupportedCompression,
  ChunkNotFirst,     // continuation without a started frame
  ChunkMismatch,     // header differs from the frame's first chunk
  ChunkGap,          // chunk_offset is not where the last chunk ended
  ChunkOverflow,     // data beyond payload_length
  Incomplete,        // LAST chunk but payload_length not reached
  DecodeError,       // corrupt compressed data, or decoded output too long
  LengthMismatch,    // decoded length != stride × h
  CrcMismatch,
  NoMemory,          // decoder work buffer missing for this case
};

const char* frame_error_name(FrameError e);

// The ack `error` value (ws-ack.json) for a failure: bad_header,
// decode_error, crc_mismatch, unsupported, out_of_memory.
const char* frame_error_ack_code(FrameError e);

// Parse and check the fields that need no device context. `len` is the whole
// message length; the header's header_len must fit inside it.
FrameError parse_frame_header(const uint8_t* msg, size_t len, FrameHeader& out);

// Check geometry and payload length against the device's native size.
FrameError validate_frame_geometry(const FrameHeader& h, uint16_t native_w, uint16_t native_h);

// Encode a 36-byte v1 header (for tests and for the virtual pull path).
void encode_frame_header(const FrameHeader& h, uint8_t out[kFrameHeaderLen]);

// Upper bound accepted for a compressed payload of `uncompressed` bytes. The
// spec lets receivers reject payload_length >= uncompressed when compressed
// (§8); we accept a little expansion so a server that misses that MUST still
// interoperates, while bounding work per frame.
uint64_t max_compressed_length(uint64_t uncompressed);

}  // namespace pixelhub
