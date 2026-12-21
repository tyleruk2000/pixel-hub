#include "pixelhub/framebuffer.h"

#include <cstring>

namespace pixelhub {

bool RegionWriter::begin(const FramebufferView& fb, const Rect& r) {
  base_ = nullptr;
  written_ = expected_ = 0;
  contiguous_ = false;
  crc_.reset();
  if (!fb.valid() || r.w == 0 || r.h == 0) return false;
  if (static_cast<uint32_t>(r.x) + r.w > fb.width || static_cast<uint32_t>(r.y) + r.h > fb.height)
    return false;
  const uint8_t bpp = bits_per_pixel(fb.format);
  const uint64_t x_bits = static_cast<uint64_t>(r.x) * bpp;
  if (x_bits % 8 != 0) return false;  // validate_frame_geometry enforces alignment
  fb_stride_ = fb.stride();
  row_bytes_ = row_stride(fb.format, r.w);
  const uint64_t x_byte = x_bits / 8;
  if (x_byte + row_bytes_ > fb_stride_) return false;
  base_ = fb.data + static_cast<size_t>(r.y) * fb_stride_ + x_byte;
  expected_ = static_cast<size_t>(row_bytes_) * r.h;
  contiguous_ = (row_bytes_ == fb_stride_);
  return true;
}

bool RegionWriter::write(const uint8_t* data, size_t len) {
  if (base_ == nullptr || len > remaining()) return false;
  crc_.update(data, len);
  while (len > 0) {
    const size_t row = written_ / row_bytes_;
    const size_t col = written_ % row_bytes_;
    size_t n = row_bytes_ - col;
    if (n > len) n = len;
    std::memcpy(base_ + row * fb_stride_ + col, data, n);
    data += n;
    len -= n;
    written_ += n;
  }
  return true;
}

bool RegionWriter::commit_contiguous(size_t n) {
  if (!contiguous_ || n > remaining()) return false;
  crc_.update(base_ + written_, n);
  written_ += n;
  return true;
}

}  // namespace pixelhub
