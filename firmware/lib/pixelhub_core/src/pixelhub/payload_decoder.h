// Streaming payload decoders (display-protocol.md §8). Input may arrive in
// pieces of any size (WebSocket chunks, HTTP body reads); output goes through
// a RegionWriter, which never writes outside the region.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/frame_header.h"
#include "pixelhub/framebuffer.h"

namespace pixelhub {

// PackBits over elements (§8.2).
class RleDecoder {
 public:
  void begin(uint8_t element_size, RegionWriter& out);
  // false on a malformed stream or output past the region (sticky).
  bool feed(const uint8_t* in, size_t n);
  // True when the stream stopped on a packet boundary without error.
  bool at_packet_boundary() const { return !error_ && state_ == State::Header; }

 private:
  enum class State : uint8_t { Header, Literal, Repeat };
  RegionWriter* out_ = nullptr;
  State state_ = State::Header;
  uint8_t esize_ = 1;
  uint32_t literal_left_ = 0;  // bytes
  uint16_t repeat_count_ = 0;
  uint8_t elem_[3] = {0, 0, 0};
  uint8_t elem_fill_ = 0;
  bool error_ = false;
};

// zlib stream (§8.3) via miniz tinfl: the ESP32-S3 ROM copy on target, the
// miniz library on the host. Two output modes:
//  - contiguous: the region is one span of the framebuffer; tinfl writes into
//    it directly (TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF), no dictionary.
//  - windowed: a caller-supplied power-of-two buffer of at least
//    2^window_bits bytes serves as tinfl's dictionary and output staging.
class Inflater {
 public:
  // Storage for tinfl_decompressor (about 11 KB; checked with static_assert).
  static constexpr size_t kStateSize = 11264;

  FrameError begin(RegionWriter& out, uint8_t* window, size_t window_size, uint8_t window_bits);
  FrameError feed(const uint8_t* in, size_t n);
  FrameError finish();

 private:
  alignas(8) uint8_t state_[kStateSize];
  RegionWriter* out_ = nullptr;
  uint8_t* window_ = nullptr;
  size_t window_size_ = 0;
  size_t window_pos_ = 0;
  bool contiguous_ = false;
  bool done_ = false;
  bool failed_ = false;
};

class PayloadDecoder {
 public:
  // Optional work buffer for deflate into regions that are not whole rows.
  // Must be a power of two ≥ 2^window_bits. Without it such frames fail with
  // NoMemory (keyframes never need it).
  void set_window_buffer(uint8_t* buf, size_t size) {
    window_ = buf;
    window_size_ = size;
  }

  FrameError begin(Compression c, PixelFormat f, RegionWriter& out, uint8_t window_bits);
  FrameError feed(const uint8_t* data, size_t len);
  // Stream complete and output exactly fills the region.
  FrameError finish();

 private:
  Compression compression_ = Compression::None;
  RegionWriter* out_ = nullptr;
  RleDecoder rle_;
  Inflater inflate_;
  uint8_t* window_ = nullptr;
  size_t window_size_ = 0;
  bool failed_ = false;
};

}  // namespace pixelhub
