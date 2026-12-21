// Reassembles one frame or region from chunk messages (§6.5) — or from an
// HTTP body (§5.1) via begin_frame()/feed_payload()/finish_frame() — and
// decodes it into the caller's framebuffer. All checks of §12.4 happen here.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/frame_header.h"
#include "pixelhub/framebuffer.h"
#include "pixelhub/payload_decoder.h"

namespace pixelhub {

struct AssemblyResult {
  enum class Kind : uint8_t {
    InProgress,  // chunk accepted, frame not complete
    Complete,    // LAST chunk accepted; decoded length and CRC verified
    Failed,      // frame discarded; ack `error` with frame_error_ack_code(error)
    Ignored,     // further chunk of a frame already failed (already reported)
  };
  Kind kind = Kind::InProgress;
  FrameError error = FrameError::None;
  uint32_t frame_id = 0;  // 0 when the header was unreadable
  // A FIRST chunk arrived while another frame was unfinished: that frame was
  // discarded and should be acked `error`/`bad_header`.
  bool aborted_previous = false;
  uint32_t aborted_frame_id = 0;
};

struct AssemblerLimits {
  uint8_t window_bits = 15;  // negotiated deflate_window_bits
  bool allow_regions = true;
};

class FrameAssembler {
 public:
  explicit FrameAssembler(PayloadDecoder& decoder) : decoder_(decoder) {}

  void set_target(const FramebufferView& fb, const AssemblerLimits& limits) {
    fb_ = fb;
    limits_ = limits;
    reset();
  }

  // One binary WebSocket message.
  AssemblyResult on_message(const uint8_t* msg, size_t len);

  // Pull path. `h` describes the whole frame (FIRST|LAST, payload_length =
  // body length); then feed the body in any pieces and finish.
  FrameError begin_frame(const FrameHeader& h);
  FrameError feed_payload(const uint8_t* data, size_t len);
  FrameError finish_frame();

  void reset();
  bool active() const { return active_; }
  const FrameHeader& header() const { return first_; }

 private:
  FrameError start(const FrameHeader& h);
  AssemblyResult fail(FrameError e, uint32_t frame_id);

  PayloadDecoder& decoder_;
  FramebufferView fb_;
  AssemblerLimits limits_;
  RegionWriter writer_;
  FrameHeader first_;
  uint32_t received_ = 0;
  bool active_ = false;
  bool have_failed_id_ = false;
  uint32_t failed_frame_id_ = 0;
};

}  // namespace pixelhub
