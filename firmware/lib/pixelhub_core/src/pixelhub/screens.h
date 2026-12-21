// Local drawing: a canvas over a native framebuffer that draws upright for
// the configured mounting (§7.1: frames arrive native; the firmware draws its
// own screens rotated), and the three local screens.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/framebuffer.h"
#include "pixelhub/platform_api.h"

namespace pixelhub {

class Canvas {
 public:
  // `orientation`: clockwise mounting in degrees (0/90/180/270).
  Canvas(const FramebufferView& fb, uint16_t orientation);
  int width() const { return uw_; }   // upright size
  int height() const { return uh_; }
  // LED style: light ink on a dark background (an all-white LED matrix is
  // glaring and draws the most current). Swaps what clear()/pixel() paint.
  void set_inverted(bool inv) { inv_ = inv; }
  void clear(bool white = true);
  void pixel(int x, int y, bool black);
  void fill_rect(int x, int y, int w, int h, bool black);
  void frame_rect(int x, int y, int w, int h, int thickness);
  // Returns the x after the last glyph. `scale` ≥ 1.
  int text(int x, int y, const char* s, int scale);
  static int text_width(const char* s, int scale);
  // Largest scale ≤ max_scale at which `s` fits in `w` pixels (≥ 1).
  static int fit_scale(const char* s, int w, int max_scale);

  // Map an upright point to native coordinates.
  void to_native(int xu, int yu, int& xn, int& yn) const;

 private:
  FramebufferView fb_;
  uint16_t orient_;
  int uw_, uh_;
  bool inv_ = false;
};

// Upright rectangle -> native rectangle for a W×H native panel.
Rect upright_rect_to_native(const Rect& r, uint16_t orientation, uint16_t native_w, uint16_t native_h);

// LocalUi on any DisplayDriver. Full refresh for whole screens; the offline
// notice is a small patch with a partial refresh where the panel has one.
class Screens : public LocalUi {
 public:
  Screens(DisplayDriver& d, uint8_t* patch_buf, size_t patch_size)
      : display_(d), patch_(patch_buf), patch_size_(patch_size) {}
  void set_orientation(uint16_t o) { orientation_ = (o % 90 == 0 && o < 360) ? o : 0; }
  // Light on dark (LED matrices). Small screens (< 120 px high upright) get
  // compact layouts automatically, and the offline notice becomes a corner
  // marker so the last frame stays visible.
  void set_led_style(bool on) { led_ = on; }

  void show_provisioning(const char* ap_name, const char* ap_ip) override;
  void show_pairing_code(const char* code, const char* server) override;
  void show_message(const char* title, const char* detail) override;
  void show_offline_notice(const char* text) override;
  void show_identify(const char* name) override;

  // Number of whole-screen refreshes requested (for tests).
  uint32_t screens_shown() const { return shown_; }

 private:
  void finish();
  Canvas canvas();
  bool compact() const;
  void show_offline_marker();
  DisplayDriver& display_;
  uint8_t* patch_;
  size_t patch_size_;
  uint16_t orientation_ = 0;
  uint32_t shown_ = 0;
  bool led_ = false;
};

// Word-wraps `text` into lines of at most `max_chars`; calls back per line.
// Returns the number of lines.
int wrap_text(const char* text, int max_chars, void (*emit)(const char* line, void* ctx), void* ctx);

}  // namespace pixelhub
