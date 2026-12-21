#include "pixelhub/payload_decoder.h"

#include <cstring>

#include "pixelhub/tinfl_api.h"

namespace pixelhub {

// ---- RLE ---------------------------------------------------------------

void RleDecoder::begin(uint8_t element_size, RegionWriter& out) {
  out_ = &out;
  esize_ = (element_size >= 1 && element_size <= 3) ? element_size : 1;
  state_ = State::Header;
  literal_left_ = 0;
  repeat_count_ = 0;
  elem_fill_ = 0;
  error_ = false;
}

bool RleDecoder::feed(const uint8_t* in, size_t n) {
  if (error_ || out_ == nullptr) return false;
  size_t i = 0;
  while (i < n) {
    switch (state_) {
      case State::Header: {
        const uint8_t b = in[i++];
        if (b < 128) {
          literal_left_ = static_cast<uint32_t>(b + 1u) * esize_;
          if (literal_left_ > out_->remaining()) return (error_ = true, false);
          state_ = State::Literal;
        } else if (b > 128) {
          repeat_count_ = static_cast<uint16_t>(257u - b);
          if (static_cast<size_t>(repeat_count_) * esize_ > out_->remaining())
            return (error_ = true, false);
          elem_fill_ = 0;
          state_ = State::Repeat;
        }  // 128: no-op
        break;
      }
      case State::Literal: {
        size_t take = n - i;
        if (take > literal_left_) take = literal_left_;
        if (!out_->write(in + i, take)) return (error_ = true, false);
        i += take;
        literal_left_ -= static_cast<uint32_t>(take);
        if (literal_left_ == 0) state_ = State::Header;
        break;
      }
      case State::Repeat: {
        while (elem_fill_ < esize_ && i < n) elem_[elem_fill_++] = in[i++];
        if (elem_fill_ < esize_) break;
        uint8_t run[128 * 3];
        const size_t bytes = static_cast<size_t>(repeat_count_) * esize_;
        for (size_t k = 0; k < bytes; k += esize_) std::memcpy(run + k, elem_, esize_);
        if (!out_->write(run, bytes)) return (error_ = true, false);
        state_ = State::Header;
        break;
      }
    }
  }
  return true;
}

// ---- Inflate -------------------------------------------------------------

static_assert(sizeof(tinfl_decompressor) <= Inflater::kStateSize,
              "Inflater::kStateSize too small for tinfl_decompressor");

static tinfl_decompressor* tinfl_state(uint8_t* storage) {
  return reinterpret_cast<tinfl_decompressor*>(storage);
}

FrameError Inflater::begin(RegionWriter& out, uint8_t* window, size_t window_size,
                           uint8_t window_bits) {
  out_ = &out;
  done_ = failed_ = false;
  window_pos_ = 0;
  contiguous_ = out.contiguous_dest() != nullptr;
  window_ = window;
  window_size_ = window_size;
  if (!contiguous_) {
    const size_t need = static_cast<size_t>(1) << (window_bits < 9 ? 9 : (window_bits > 15 ? 15 : window_bits));
    const bool pow2 = window_size != 0 && (window_size & (window_size - 1)) == 0;
    if (window == nullptr || !pow2 || window_size < need) return FrameError::NoMemory;
  }
  tinfl_init(tinfl_state(state_));
  return FrameError::None;
}

FrameError Inflater::feed(const uint8_t* in, size_t n) {
  if (out_ == nullptr || failed_) return FrameError::DecodeError;
  if (done_) {
    if (n == 0) return FrameError::None;
    failed_ = true;  // data after the end of the zlib stream
    return FrameError::DecodeError;
  }
  tinfl_decompressor* r = tinfl_state(state_);
  const mz_uint32 base_flags =
      TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_COMPUTE_ADLER32 | TINFL_FLAG_HAS_MORE_INPUT;
  for (;;) {
    size_t in_size = n;
    size_t out_size = 0;
    tinfl_status st;
    if (contiguous_) {
      uint8_t* start = out_->contiguous_dest();
      uint8_t* next = start + out_->written();
      out_size = out_->remaining();
      st = tinfl_decompress(r, in, &in_size, start, next, &out_size,
                            base_flags | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF);
      if (!out_->commit_contiguous(out_size)) st = TINFL_STATUS_FAILED;
    } else {
      uint8_t* next = window_ + window_pos_;
      out_size = window_size_ - window_pos_;
      st = tinfl_decompress(r, in, &in_size, window_, next, &out_size, base_flags);
      if (out_size > 0 && !out_->write(next, out_size)) st = TINFL_STATUS_FAILED;
      window_pos_ = (window_pos_ + out_size) & (window_size_ - 1);
    }
    in += in_size;
    n -= in_size;
    if (st < 0) break;
    if (st == TINFL_STATUS_DONE) {
      done_ = true;
      if (n != 0) break;
      return FrameError::None;
    }
    if (st == TINFL_STATUS_NEEDS_MORE_INPUT) {
      if (n == 0) return FrameError::None;
      if (in_size == 0 && out_size == 0) break;  // no progress
      continue;
    }
    // TINFL_STATUS_HAS_MORE_OUTPUT
    if (contiguous_) break;  // decoded output longer than the region
    if (in_size == 0 && out_size == 0) break;
  }
  failed_ = true;
  return FrameError::DecodeError;
}

FrameError Inflater::finish() {
  if (failed_ || !done_) return FrameError::DecodeError;
  return FrameError::None;
}

// ---- Facade ------------------------------------------------------------------

FrameError PayloadDecoder::begin(Compression c, PixelFormat f, RegionWriter& out,
                                 uint8_t window_bits) {
  compression_ = c;
  out_ = &out;
  failed_ = false;
  switch (c) {
    case Compression::None: return FrameError::None;
    case Compression::Rle: rle_.begin(rle_element_size(f), out); return FrameError::None;
    case Compression::Deflate: {
      const FrameError e = inflate_.begin(out, window_, window_size_, window_bits);
      failed_ = e != FrameError::None;
      return e;
    }
  }
  failed_ = true;
  return FrameError::UnsupportedCompression;
}

FrameError PayloadDecoder::feed(const uint8_t* data, size_t len) {
  if (failed_ || out_ == nullptr) return FrameError::DecodeError;
  FrameError e = FrameError::None;
  switch (compression_) {
    case Compression::None:
      if (!out_->write(data, len)) e = FrameError::DecodeError;
      break;
    case Compression::Rle:
      if (!rle_.feed(data, len)) e = FrameError::DecodeError;
      break;
    case Compression::Deflate: e = inflate_.feed(data, len); break;
  }
  if (e != FrameError::None) failed_ = true;
  return e;
}

FrameError PayloadDecoder::finish() {
  if (failed_ || out_ == nullptr) return FrameError::DecodeError;
  if (compression_ == Compression::Rle && !rle_.at_packet_boundary()) return FrameError::DecodeError;
  if (compression_ == Compression::Deflate) {
    const FrameError e = inflate_.finish();
    if (e != FrameError::None) return e;
  }
  if (out_->remaining() != 0) return FrameError::LengthMismatch;
  return FrameError::None;
}

}  // namespace pixelhub
