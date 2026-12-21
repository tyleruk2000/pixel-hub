// Pixel formats and compression ids (display-protocol.md §7, §8).
#pragma once

#include <cstddef>
#include <cstdint>

namespace pixelhub {

enum class PixelFormat : uint8_t {
  Invalid = 0,
  RGB888 = 1,
  RGB565 = 2,
  GRAY8 = 3,
  GRAY4 = 4,
  GRAY2 = 5,
  MONO1 = 6,
};

enum class Compression : uint8_t { None = 0, Rle = 1, Deflate = 2 };

// Largest native dimension the protocol allows (§12.1).
constexpr uint32_t kMaxNativeDimension = 4096;

bool is_valid_format_id(uint8_t id);
bool is_valid_compression_id(uint8_t id);

// 0 for Invalid.
uint8_t bits_per_pixel(PixelFormat f);

// stride = ceil(width × bpp / 8) (§7.2). 0 for Invalid.
uint32_t row_stride(PixelFormat f, uint32_t width);

// stride × height, computed in 64 bits; 0 on Invalid.
uint64_t payload_size(PixelFormat f, uint32_t width, uint32_t height);

// Pixels per byte for formats under 8 bpp (8, 4 or 2); 1 otherwise.
uint8_t pixels_per_byte(PixelFormat f);

// PackBits element size (§8.2): 3 for RGB888, 2 for RGB565, 1 otherwise.
uint8_t rle_element_size(PixelFormat f);

// Wire names ("MONO1", "deflate", ...). Parsing is exact (case-sensitive).
const char* format_name(PixelFormat f);
bool parse_format_name(const char* s, PixelFormat& out);
const char* compression_name(Compression c);
bool parse_compression_name(const char* s, Compression& out);

// RGB565 on the wire is big-endian: byte 0 = RRRRRGGG, byte 1 = GGGBBBBB.
inline uint16_t rgb565_read_be(const uint8_t* p) {
  return static_cast<uint16_t>((p[0] << 8) | p[1]);
}
inline void rgb565_write_be(uint8_t* p, uint16_t v) {
  p[0] = static_cast<uint8_t>(v >> 8);
  p[1] = static_cast<uint8_t>(v & 0xFFu);
}
// Truncating pack, as the reference conversion (§7.3).
inline uint16_t rgb565_pack(uint8_t r, uint8_t g, uint8_t b) {
  return static_cast<uint16_t>(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
}
// Expand to 8 bits per channel by replicating high bits (§7.3).
inline void rgb565_unpack(uint16_t v, uint8_t& r, uint8_t& g, uint8_t& b) {
  const uint8_t r5 = static_cast<uint8_t>((v >> 11) & 0x1Fu);
  const uint8_t g6 = static_cast<uint8_t>((v >> 5) & 0x3Fu);
  const uint8_t b5 = static_cast<uint8_t>(v & 0x1Fu);
  r = static_cast<uint8_t>((r5 << 3) | (r5 >> 2));
  g = static_cast<uint8_t>((g6 << 2) | (g6 >> 4));
  b = static_cast<uint8_t>((b5 << 3) | (b5 >> 2));
}
// In-place swap to native little-endian uint16 order (for esp_lcd-style
// consumers). `len` is in bytes; a trailing odd byte is left alone.
void rgb565_swap_bytes(uint8_t* buf, size_t len);

// MONO1: 8 pixels per byte, first pixel in bit 7, 1 = white (§7.2).
inline bool mono1_is_white(const uint8_t* fb, uint32_t stride, uint32_t x, uint32_t y) {
  return (fb[y * stride + x / 8] >> (7 - (x % 8))) & 1u;
}
inline void mono1_set(uint8_t* fb, uint32_t stride, uint32_t x, uint32_t y, bool white) {
  uint8_t& b = fb[y * stride + x / 8];
  const uint8_t mask = static_cast<uint8_t>(0x80u >> (x % 8));
  b = white ? static_cast<uint8_t>(b | mask) : static_cast<uint8_t>(b & ~mask);
}

}  // namespace pixelhub
