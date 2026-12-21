// Experimental, always-awake displays. See docs/additional-displays.md.
#include <Arduino.h>

#include "board.h"
#include "panels.h"

#if defined(PIXELHUB_BOARD_RM67162)
#include "rm67162.h"
#elif defined(PIXELHUB_BOARD_SSD1306)
#include "ssd1306.h"
#else
#error Select an OLED board target
#endif

namespace board {
using namespace pixelhub;

const char* const kModel = Panel::model;

namespace {

constexpr uint8_t kBoot = 0;

class OledDisplay final : public DisplayDriver {
 public:
  bool begin(bool) override {
    if (ready_) return true;
    if (!panel_.begin()) return false;
    ready_ = true;
    return true;
  }
  FramebufferView framebuffer() override { return panel_.framebuffer(); }
  bool supports_partial() const override { return true; }
  bool present(RefreshMode mode) override { return present_rect({0, 0, Panel::width, Panel::height}, mode); }
  bool present_rect(const Rect& r, RefreshMode) override {
    if (!ready_ || !panels::within(r, Panel::width, Panel::height)) return false;
    const FramebufferView fb = framebuffer();
    const size_t x = fb.format == PixelFormat::MONO1 ? r.x / 8 : r.x * 2;
    return panel_.write(fb.data + r.y * fb.stride() + x, r, fb.stride());
  }
  bool present_patch(const uint8_t* data, const Rect& r, RefreshMode) override {
    return ready_ && panel_.write(data, r, row_stride(Panel::format, r.w));
  }
  bool set_brightness(uint8_t pct) override {
    const uint8_t level = pct >= 100 ? 255 : static_cast<uint8_t>((pct * 255u + 50u) / 100u);
    return ready_ && panel_.brightness(level);
  }
  void sleep() override {
    if (ready_) panel_.brightness(0);
  }

 private:
  Panel panel_;
  bool ready_ = false;
};

OledDisplay g_display;
}  // namespace

DisplayDriver& display() { return g_display; }

void fill_capabilities(Capabilities& c) {
  c.model = kModel;
  c.technology = Panel::technology;
  c.native_width = Panel::width;
  c.native_height = Panel::height;
  c.orientations_mask = 0x0F;
  c.colour = Panel::format == PixelFormat::MONO1 ? ColourClass::Mono : ColourClass::Rgb;
  c.pixel_formats[0] = Panel::format;
  c.pixel_format_count = 1;
  c.max_frame_rate = 10;  // Firmware ceiling, not a measurement.
  c.min_refresh_interval_s = 0;
  c.touch = false;
  c.buttons_mask = 0;
  c.brightness_control = true;
  c.partial_refresh = true;
  c.battery = false;
  c.deep_sleep = false;
  c.compression_rle = true;
  c.compression_deflate = true;
  c.modes[0] = TransportMode::Push;
  c.modes[1] = TransportMode::Pull;
  c.mode_count = 2;
  c.max_message_bytes = 15360;
  c.deflate_window_bits = 15;
  c.range_requests = false;
}

void init_inputs() { pinMode(kBoot, INPUT_PULLUP); }
uint64_t wake_gpio_mask() { return 0; }
size_t buttons_in_mask(uint64_t, Button*, size_t) { return 0; }
bool is_pressed(Button) { return false; }
bool read_touch(bool&, uint16_t&, uint16_t&) { return false; }

// BOOT must be released at reset so the ESP32 does not enter download mode.
// Give the operator a short opportunity to press it after the boot strap.
BootRequest boot_request() {
  const uint32_t start = millis();
  while (digitalRead(kBoot) == HIGH) {
    if (millis() - start >= 1000) return BootRequest::None;
    delay(20);
  }
  const uint32_t pressed = millis();
  while (digitalRead(kBoot) == LOW) {
    if (millis() - pressed >= 15000) return BootRequest::FactoryReset;
    delay(20);
  }
  return millis() - pressed >= 5000 ? BootRequest::Portal : BootRequest::None;
}

void before_deep_sleep() {}
bool panel_kept_power_in_sleep() { return false; }

}  // namespace board
