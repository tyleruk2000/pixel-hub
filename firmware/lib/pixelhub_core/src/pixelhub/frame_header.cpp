#include "pixelhub/frame_header.h"

namespace pixelhub {
namespace {

uint16_t rd16(const uint8_t* p) { return static_cast<uint16_t>(p[0] | (p[1] << 8)); }
uint32_t rd32(const uint8_t* p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
         (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}
void wr16(uint8_t* p, uint16_t v) {
  p[0] = static_cast<uint8_t>(v);
  p[1] = static_cast<uint8_t>(v >> 8);
}
void wr32(uint8_t* p, uint32_t v) {
  for (int i = 0; i < 4; ++i) p[i] = static_cast<uint8_t>(v >> (8 * i));
}

}  // namespace

uint32_t FrameHeader::uncompressed_length() const {
  const uint64_t n = payload_size(format, w, h);
  return n > 0xFFFFFFFFull ? 0xFFFFFFFFu : static_cast<uint32_t>(n);
}

const char* frame_error_name(FrameError e) {
  switch (e) {
    case FrameError::None: return "none";
    case FrameError::Truncated: return "truncated";
    case FrameError::BadMagic: return "bad_magic";
    case FrameError::BadVersion: return "bad_version";
    case FrameError::BadHeaderLen: return "bad_header_len";
    case FrameError::BadType: return "bad_type";
    case FrameError::BadFlags: return "bad_flags";
    case FrameError::BadFormat: return "bad_format";
    case FrameError::BadCompression: return "bad_compression";
    case FrameError::BadReserved: return "bad_reserved";
    case FrameError::BadFrameId: return "bad_frame_id";
    case FrameError::BadGeometry: return "bad_geometry";
    case FrameError::OutOfBounds: return "out_of_bounds";
    case FrameError::Misaligned: return "misaligned";
    case FrameError::BadPayloadLength: return "bad_payload_length";
    case FrameError::WrongFormat: return "wrong_format";
    case FrameError::UnsupportedCompression: return "unsupported_compression";
    case FrameError::ChunkNotFirst: return "chunk_not_first";
    case FrameError::ChunkMismatch: return "chunk_mismatch";
    case FrameError::ChunkGap: return "chunk_gap";
    case FrameError::ChunkOverflow: return "chunk_overflow";
    case FrameError::Incomplete: return "incomplete";
    case FrameError::DecodeError: return "decode_error";
    case FrameError::LengthMismatch: return "length_mismatch";
    case FrameError::CrcMismatch: return "crc_mismatch";
    case FrameError::NoMemory: return "no_memory";
  }
  return "unknown";
}

const char* frame_error_ack_code(FrameError e) {
  switch (e) {
    case FrameError::DecodeError:
    case FrameError::LengthMismatch: return "decode_error";
    case FrameError::CrcMismatch: return "crc_mismatch";
    case FrameError::WrongFormat:
    case FrameError::UnsupportedCompression: return "unsupported";
    case FrameError::NoMemory: return "out_of_memory";
    default: return "bad_header";
  }
}

FrameError parse_frame_header(const uint8_t* msg, size_t len, FrameHeader& out) {
  if (msg == nullptr || len < kFrameHeaderLen) return FrameError::Truncated;
  if (msg[0] != 'P' || msg[1] != 'X' || msg[2] != 'H' || msg[3] != 'F') return FrameError::BadMagic;
  if (msg[4] != 1) return FrameError::BadVersion;
  if (msg[5] < kFrameHeaderLen) return FrameError::BadHeaderLen;
  if (msg[5] > len) return FrameError::Truncated;
  FrameHeader h;
  h.version = msg[4];
  h.header_len = msg[5];
  if (msg[6] != 1 && msg[6] != 2) return FrameError::BadType;
  h.type = static_cast<FrameType>(msg[6]);
  h.flags = msg[7];
  if (h.flags & frame_flags::kReservedMask) return FrameError::BadFlags;
  if (!is_valid_format_id(msg[8])) return FrameError::BadFormat;
  h.format = static_cast<PixelFormat>(msg[8]);
  if (!is_valid_compression_id(msg[9])) return FrameError::BadCompression;
  h.compression = static_cast<Compression>(msg[9]);
  if (msg[10] != 0 || msg[11] != 0) return FrameError::BadReserved;
  h.frame_id = rd32(msg + 12);
  if (h.frame_id == 0) return FrameError::BadFrameId;
  h.x = rd16(msg + 16);
  h.y = rd16(msg + 18);
  h.w = rd16(msg + 20);
  h.h = rd16(msg + 22);
  if (h.w == 0 || h.h == 0) return FrameError::BadGeometry;
  h.payload_length = rd32(msg + 24);
  h.chunk_offset = rd32(msg + 28);
  h.crc32 = rd32(msg + 32);
  out = h;
  return FrameError::None;
}

uint64_t max_compressed_length(uint64_t uncompressed) {
  return uncompressed + uncompressed / 8u + 64u;
}

FrameError validate_frame_geometry(const FrameHeader& h, uint16_t native_w, uint16_t native_h) {
  if (h.w == 0 || h.h == 0) return FrameError::BadGeometry;
  if (h.type == FrameType::Keyframe) {
    if (h.x != 0 || h.y != 0 || h.w != native_w || h.h != native_h) return FrameError::BadGeometry;
  } else {
    if (static_cast<uint32_t>(h.x) + h.w > native_w || static_cast<uint32_t>(h.y) + h.h > native_h)
      return FrameError::OutOfBounds;
    const uint8_t ppb = pixels_per_byte(h.format);
    if (ppb > 1) {
      if (h.x % ppb != 0) return FrameError::Misaligned;
      if (h.w % ppb != 0 && static_cast<uint32_t>(h.x) + h.w != native_w) return FrameError::Misaligned;
    }
  }
  const uint64_t raw = payload_size(h.format, h.w, h.h);
  if (raw == 0) return FrameError::BadFormat;
  if (h.compression == Compression::None) {
    if (h.payload_length != raw) return FrameError::BadPayloadLength;
  } else {
    if (h.payload_length == 0 || h.payload_length > max_compressed_length(raw))
      return FrameError::BadPayloadLength;
  }
  if (h.chunk_offset > h.payload_length) return FrameError::ChunkOverflow;
  return FrameError::None;
}

void encode_frame_header(const FrameHeader& h, uint8_t out[kFrameHeaderLen]) {
  out[0] = 'P';
  out[1] = 'X';
  out[2] = 'H';
  out[3] = 'F';
  out[4] = h.version;
  out[5] = kFrameHeaderLen;
  out[6] = static_cast<uint8_t>(h.type);
  out[7] = h.flags;
  out[8] = static_cast<uint8_t>(h.format);
  out[9] = static_cast<uint8_t>(h.compression);
  out[10] = 0;
  out[11] = 0;
  wr32(out + 12, h.frame_id);
  wr16(out + 16, h.x);
  wr16(out + 18, h.y);
  wr16(out + 20, h.w);
  wr16(out + 22, h.h);
  wr32(out + 24, h.payload_length);
  wr32(out + 28, h.chunk_offset);
  wr32(out + 32, h.crc32);
}

}  // namespace pixelhub
