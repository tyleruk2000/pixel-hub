// Conversion between protocol v1 framebuffer rows and the two panel buses.
// Kept independent of Arduino so boundary and packing tests run on the host.
#pragma once

#include <array>
#include <cstring>

#include "pixelhub/framebuffer.h"

namespace board::panels {

using pixelhub::Rect;

inline bool within(const Rect& r, uint16_t width, uint16_t height) {
  return r.w && r.h && r.x + r.w <= width && r.y + r.h <= height;
}

// SSD1306 horizontal addressing. Eight vertical pixels per byte with the
// first row in bit 0. Keep the visible pages, including local overlays, apart
// from the server framebuffer so a short update preserves adjacent rows.
struct Pages {
  uint8_t data[128 * 8] = {};

  bool update(const uint8_t* src, const Rect& r, size_t stride) {
    if (!src || !within(r, 128, 64) || r.x % 8 || r.w % 8 || stride < r.w / 8u) return false;
    for (uint16_t y = 0; y < r.h; ++y) {
      uint8_t* row = data + ((r.y + y) / 8) * 128 + r.x;
      const uint8_t mask = static_cast<uint8_t>(1u << ((r.y + y) % 8));
      for (uint16_t x = 0; x < r.w; ++x) {
        if (pixelhub::mono1_is_white(src, stride, x, y))
          row[x] |= mask;
        else
          row[x] &= ~mask;
      }
    }
    return true;
  }
};

// RM67162 CASET and RASET use inclusive coordinates, high byte first.
inline std::array<uint8_t, 4> address_range(uint16_t start, uint16_t length) {
  const uint16_t end = start + length - 1;
  return {static_cast<uint8_t>(start >> 8), static_cast<uint8_t>(start), static_cast<uint8_t>(end >> 8),
          static_cast<uint8_t>(end)};
}

// Transfer independent windows of whole RGB565 rows from PSRAM. No conversion
// or byte swap: RM67162 accepts the protocol's big-endian pixels directly.
template <typename Send>
bool blit(const uint8_t* src, const Rect& r, size_t stride, uint8_t* dma, size_t capacity, Send send) {
  const size_t row = r.w * 2u;
  if (!src || !dma || !within(r, 240, 536) || stride < row || capacity < row) return false;
  for (uint16_t y = 0; y < r.h;) {
    const size_t remain = r.h - y;
    const size_t lines = capacity / row < remain ? capacity / row : remain;
    for (size_t i = 0; i < lines; ++i) std::memcpy(dma + i * row, src + (y + i) * stride, row);
    const Rect strip{r.x, static_cast<uint16_t>(r.y + y), r.w, static_cast<uint16_t>(lines)};
    if (!send(strip, dma, lines * row)) return false;
    y += lines;
  }
  return true;
}

}  // namespace board::panels
