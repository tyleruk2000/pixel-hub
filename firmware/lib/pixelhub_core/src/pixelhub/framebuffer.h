// Framebuffer view and the writer that places a region's payload bytes into
// it, row by row, with bounds checks and a running CRC-32.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/crc32.h"
#include "pixelhub/pixel_format.h"

namespace pixelhub {

// A caller-owned native framebuffer (§7.1): `width` pixels per row, rows of
// row_stride(format, width) bytes, top-left first.
struct FramebufferView {
  uint8_t* data = nullptr;
  size_t size = 0;
  uint16_t width = 0;
  uint16_t height = 0;
  PixelFormat format = PixelFormat::Invalid;

  uint32_t stride() const { return row_stride(format, width); }
  bool valid() const {
    return data != nullptr && width > 0 && height > 0 && format != PixelFormat::Invalid &&
           size >= payload_size(format, width, height);
  }
};

struct Rect {
  uint16_t x = 0, y = 0, w = 0, h = 0;
};

class RegionWriter {
 public:
  // The region must already have passed validate_frame_geometry() for this
  // framebuffer's size and format. Returns false if it does not fit anyway.
  bool begin(const FramebufferView& fb, const Rect& r);

  // Copies `len` payload bytes. Returns false, writing nothing, when they
  // would run past the end of the region.
  bool write(const uint8_t* data, size_t len);

  // When the region covers whole framebuffer rows, its payload is one
  // contiguous span of the framebuffer and a decoder can write straight into
  // it; otherwise nullptr.
  uint8_t* contiguous_dest() const { return contiguous_ ? base_ : nullptr; }
  // Account for `n` bytes a decoder wrote at contiguous_dest() + written().
  bool commit_contiguous(size_t n);

  size_t written() const { return written_; }
  size_t expected() const { return expected_; }
  size_t remaining() const { return expected_ - written_; }
  uint32_t crc() const { return crc_.value(); }

 private:
  uint8_t* base_ = nullptr;  // first byte of the region in the framebuffer
  uint32_t fb_stride_ = 0;
  uint32_t row_bytes_ = 0;
  size_t written_ = 0;
  size_t expected_ = 0;
  bool contiguous_ = false;
  Crc32 crc_;
};

}  // namespace pixelhub
