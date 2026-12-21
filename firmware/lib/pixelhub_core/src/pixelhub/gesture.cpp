#include "pixelhub/gesture.h"

namespace pixelhub {

namespace {
uint16_t absdiff(uint16_t a, uint16_t b) { return static_cast<uint16_t>(a > b ? a - b : b - a); }

void emit(InputEvent* out, size_t cap, size_t& n, const InputEvent& e) {
  if (n < cap) out[n++] = e;
}

InputEvent touch_event(TouchPhase p, uint16_t x, uint16_t y, uint32_t t) {
  InputEvent e;
  e.kind = InputKind::Touch;
  e.phase = p;
  e.touch_id = 0;
  e.x = x;
  e.y = y;
  e.t_ms = t;
  return e;
}
}  // namespace

size_t GestureRecognizer::update(uint32_t t, bool down, uint16_t x, uint16_t y, InputEvent* out,
                                 size_t cap) {
  size_t n = 0;
  if (down && !down_) {  // finger down
    down_ = true;
    long_fired_ = false;
    t0_ = last_move_ms_ = t;
    x0_ = x_ = x;
    y0_ = y_ = y;
    max_move_ = 0;
    if (cfg_.raw_touch) emit(out, cap, n, touch_event(TouchPhase::Down, x, y, t));
    return n;
  }
  if (down) {  // still down
    const uint16_t moved = absdiff(x, x0_) > absdiff(y, y0_) ? absdiff(x, x0_) : absdiff(y, y0_);
    if (moved > max_move_) max_move_ = moved;
    if (cfg_.raw_touch && (x != x_ || y != y_) && t - last_move_ms_ >= cfg_.raw_move_min_ms) {
      emit(out, cap, n, touch_event(TouchPhase::Move, x, y, t));
      last_move_ms_ = t;
    }
    x_ = x;
    y_ = y;
    if (!long_fired_ && max_move_ <= cfg_.tap_max_move && t - t0_ >= cfg_.long_press_ms) {
      InputEvent e;
      e.kind = InputKind::LongPress;
      e.x = x0_;
      e.y = y0_;
      e.t_ms = t0_;
      emit(out, cap, n, e);
      long_fired_ = true;
    }
    return n;
  }
  if (!down_) return 0;  // idle
  // Finger up: the last position seen while down is the end point.
  down_ = false;
  if (cfg_.raw_touch) emit(out, cap, n, touch_event(TouchPhase::Up, x_, y_, t));
  if (long_fired_) return n;
  const int dx = static_cast<int>(x_) - x0_, dy = static_cast<int>(y_) - y0_;
  const int adx = dx < 0 ? -dx : dx, ady = dy < 0 ? -dy : dy;
  InputEvent e;
  e.t_ms = t0_;
  e.x = x0_;
  e.y = y0_;
  if ((adx >= ady ? adx : ady) >= cfg_.swipe_min) {
    e.kind = InputKind::Swipe;
    if (adx >= ady) e.direction = dx < 0 ? SwipeDir::Left : SwipeDir::Right;
    else e.direction = dy < 0 ? SwipeDir::Up : SwipeDir::Down;
    e.x_end = x_;
    e.y_end = y_;
    emit(out, cap, n, e);
  } else if (t - t0_ <= cfg_.tap_max_ms && max_move_ <= cfg_.tap_max_move) {
    e.kind = InputKind::Tap;
    emit(out, cap, n, e);
  }
  return n;
}

}  // namespace pixelhub
