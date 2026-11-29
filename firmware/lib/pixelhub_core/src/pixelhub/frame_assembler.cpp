#include "pixelhub/frame_assembler.h"

namespace pixelhub {
namespace {

bool same_frame(const FrameHeader& a, const FrameHeader& b) {
  return a.type == b.type && a.format == b.format && a.compression == b.compression &&
         a.frame_id == b.frame_id && a.x == b.x && a.y == b.y && a.w == b.w && a.h == b.h &&
         a.payload_length == b.payload_length && a.crc32 == b.crc32;
}

}  // namespace

void FrameAssembler::reset() {
  active_ = false;
  received_ = 0;
}

AssemblyResult FrameAssembler::fail(FrameError e, uint32_t frame_id) {
  reset();
  have_failed_id_ = frame_id != 0;
  failed_frame_id_ = frame_id;
  AssemblyResult r;
  r.kind = AssemblyResult::Kind::Failed;
  r.error = e;
  r.frame_id = frame_id;
  return r;
}

FrameError FrameAssembler::start(const FrameHeader& h) {
  if (!fb_.valid()) return FrameError::NoMemory;
  if (h.type == FrameType::Region && !limits_.allow_regions) return FrameError::BadType;
  if (h.format != fb_.format) return FrameError::WrongFormat;
  const FrameError g = validate_frame_geometry(h, fb_.width, fb_.height);
  if (g != FrameError::None) return g;
  if (h.chunk_offset != 0) return FrameError::ChunkGap;
  if (!writer_.begin(fb_, Rect{h.x, h.y, h.w, h.h})) return FrameError::OutOfBounds;
  const FrameError d = decoder_.begin(h.compression, h.format, writer_, limits_.window_bits);
  if (d != FrameError::None) return d;
  first_ = h;
  received_ = 0;
  active_ = true;
  return FrameError::None;
}

FrameError FrameAssembler::begin_frame(const FrameHeader& h) {
  reset();
  return start(h);
}

FrameError FrameAssembler::feed_payload(const uint8_t* data, size_t len) {
  if (!active_) return FrameError::ChunkNotFirst;
  if (len > first_.payload_length - received_) {
    reset();
    return FrameError::ChunkOverflow;
  }
  const FrameError e = decoder_.feed(data, len);
  if (e != FrameError::None) {
    reset();
    return e;
  }
  received_ += static_cast<uint32_t>(len);
  return FrameError::None;
}

FrameError FrameAssembler::finish_frame() {
  if (!active_) return FrameError::ChunkNotFirst;
  FrameError e = FrameError::None;
  if (received_ != first_.payload_length) e = FrameError::Incomplete;
  if (e == FrameError::None) e = decoder_.finish();
  if (e == FrameError::None && writer_.crc() != first_.crc32) e = FrameError::CrcMismatch;
  reset();
  return e;
}

AssemblyResult FrameAssembler::on_message(const uint8_t* msg, size_t len) {
  FrameHeader h;
  const FrameError pe = parse_frame_header(msg, len, h);
  if (pe != FrameError::None) {
    // Unreadable header: we cannot tell which frame it belonged to, so any
    // frame in progress is lost too.
    const uint32_t id = active_ ? first_.frame_id : 0;
    return fail(pe, id);
  }
  AssemblyResult res;
  res.frame_id = h.frame_id;

  if (h.first()) {
    if (active_) {
      res.aborted_previous = true;
      res.aborted_frame_id = first_.frame_id;
      reset();
    }
    have_failed_id_ = false;
    const FrameError se = start(h);
    if (se != FrameError::None) {
      AssemblyResult f = fail(se, h.frame_id);
      f.aborted_previous = res.aborted_previous;
      f.aborted_frame_id = res.aborted_frame_id;
      return f;
    }
  } else if (!active_) {
    if (have_failed_id_ && h.frame_id == failed_frame_id_) {
      res.kind = AssemblyResult::Kind::Ignored;
      return res;
    }
    return fail(FrameError::ChunkNotFirst, h.frame_id);
  } else {
    if (!same_frame(h, first_)) return fail(FrameError::ChunkMismatch, first_.frame_id);
    if (h.chunk_offset != received_) return fail(FrameError::ChunkGap, h.frame_id);
  }

  const uint8_t* data = msg + h.header_len;
  const size_t data_len = len - h.header_len;
  const FrameError fe = feed_payload(data, data_len);
  if (fe != FrameError::None) {
    AssemblyResult f = fail(fe, h.frame_id);
    f.aborted_previous = res.aborted_previous;
    f.aborted_frame_id = res.aborted_frame_id;
    return f;
  }
  if (h.last()) {
    const FrameError ce = finish_frame();
    if (ce != FrameError::None) {
      AssemblyResult f = fail(ce, h.frame_id);
      f.aborted_previous = res.aborted_previous;
      f.aborted_frame_id = res.aborted_frame_id;
      return f;
    }
    res.kind = AssemblyResult::Kind::Complete;
    return res;
  }
  res.kind = AssemblyResult::Kind::InProgress;
  return res;
}

}  // namespace pixelhub
