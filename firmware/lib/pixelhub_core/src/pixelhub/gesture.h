// Touch gesture recogniser (§9.2): turns sampled single-finger touch state
// into protocol input events in native framebuffer coordinates. Defaults are
// the spec's: tap ≤ 300 ms and ≤ 16 px movement, long press ≥ 600 ms held,
// swipe ≥ 48 px travel; raw `touch` phases optional, `move` ≤ 30/s.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/messages.h"

namespace pixelhub {

struct GestureConfig {
  uint32_t tap_max_ms = 300;
  uint16_t tap_max_move = 16;
  uint32_t long_press_ms = 600;
  uint16_t swipe_min = 48;
  bool raw_touch = false;          // config.input.raw_touch
  uint32_t raw_move_min_ms = 34;   // ≤ 30 move events per second
};

class GestureRecognizer {
 public:
  explicit GestureRecognizer(const GestureConfig& c = GestureConfig{}) : cfg_(c) {}
  void set_config(const GestureConfig& c) { cfg_ = c; }

  // Feed one sample per touch poll: `down` = a finger is present at (x, y)
  // (native coordinates, clamped by the caller to the panel). Writes up to
  // `cap` events and returns how many. Call with down=false when the
  // controller reports no contact.
  size_t update(uint32_t t_ms, bool down, uint16_t x, uint16_t y, InputEvent* out, size_t cap);

  bool touching() const { return down_; }

 private:
  GestureConfig cfg_;
  bool down_ = false;
  bool long_fired_ = false;
  uint32_t t0_ = 0, last_move_ms_ = 0;
  uint16_t x0_ = 0, y0_ = 0, x_ = 0, y_ = 0;
  uint16_t max_move_ = 0;
};

}  // namespace pixelhub
