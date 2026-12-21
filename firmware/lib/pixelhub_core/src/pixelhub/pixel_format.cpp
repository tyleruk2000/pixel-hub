#include "pixelhub/pixel_format.h"

#include <cstring>

namespace pixelhub {

bool is_valid_format_id(uint8_t id) { return id >= 1 && id <= 6; }
bool is_valid_compression_id(uint8_t id) { return id <= 2; }

uint8_t bits_per_pixel(PixelFormat f) {
  switch (f) {
    case PixelFormat::RGB888: return 24;
    case PixelFormat::RGB565: return 16;
    case PixelFormat::GRAY8: return 8;
    case PixelFormat::GRAY4: return 4;
    case PixelFormat::GRAY2: return 2;
    case PixelFormat::MONO1: return 1;
    case PixelFormat::Invalid: break;
  }
  return 0;
}

uint32_t row_stride(PixelFormat f, uint32_t width) {
  const uint64_t bits = static_cast<uint64_t>(width) * bits_per_pixel(f);
  return static_cast<uint32_t>((bits + 7u) / 8u);
}

uint64_t payload_size(PixelFormat f, uint32_t width, uint32_t height) {
  return static_cast<uint64_t>(row_stride(f, width)) * height;
}

uint8_t pixels_per_byte(PixelFormat f) {
  const uint8_t bpp = bits_per_pixel(f);
  return (bpp > 0 && bpp < 8) ? static_cast<uint8_t>(8 / bpp) : static_cast<uint8_t>(1);
}

uint8_t rle_element_size(PixelFormat f) {
  switch (f) {
    case PixelFormat::RGB888: return 3;
    case PixelFormat::RGB565: return 2;
    default: return 1;
  }
}

namespace {
struct FormatName {
  PixelFormat f;
  const char* name;
};
constexpr FormatName kFormats[] = {
    {PixelFormat::RGB888, "RGB888"}, {PixelFormat::RGB565, "RGB565"},
    {PixelFormat::GRAY8, "GRAY8"},   {PixelFormat::GRAY4, "GRAY4"},
    {PixelFormat::GRAY2, "GRAY2"},   {PixelFormat::MONO1, "MONO1"},
};
}  // namespace

const char* format_name(PixelFormat f) {
  for (const auto& e : kFormats)
    if (e.f == f) return e.name;
  return "invalid";
}

bool parse_format_name(const char* s, PixelFormat& out) {
  if (s == nullptr) return false;
  for (const auto& e : kFormats) {
    if (std::strcmp(s, e.name) == 0) {
      out = e.f;
      return true;
    }
  }
  return false;
}

const char* compression_name(Compression c) {
  switch (c) {
    case Compression::None: return "none";
    case Compression::Rle: return "rle";
    case Compression::Deflate: return "deflate";
  }
  return "invalid";
}

bool parse_compression_name(const char* s, Compression& out) {
  if (s == nullptr) return false;
  if (std::strcmp(s, "none") == 0) out = Compression::None;
  else if (std::strcmp(s, "rle") == 0) out = Compression::Rle;
  else if (std::strcmp(s, "deflate") == 0) out = Compression::Deflate;
  else return false;
  return true;
}

void rgb565_swap_bytes(uint8_t* buf, size_t len) {
  for (size_t i = 0; i + 1 < len; i += 2) {
    const uint8_t t = buf[i];
    buf[i] = buf[i + 1];
    buf[i + 1] = t;
  }
}

}  // namespace pixelhub
