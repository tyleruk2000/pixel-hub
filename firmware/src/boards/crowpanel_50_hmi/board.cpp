// Board profile: Elecrow CrowPanel 5.0" HMI (800×480 RGB565 parallel LCD,
// GT911 touch). Display via LovyanGFX (MIT AND BSD-2-Clause) Bus_RGB +
// Panel_RGB, used only to set up the RGB peripheral and its framebuffer: the
// firmware writes pixels itself.
//
// Revisions: V1.0, V2.0 and V3.0 share pins and panel. V3.0 routes the GT911
// reset/interrupt through a PCA9557 at 0x18, which is probed at run time and,
// when present, driven through Elecrow's reset sequence; without it (V1/V2)
// the GT911 is probed directly. If no GT911 answers (for example a unit with
// the resistive layer that the V3.0 schematic also carries), touch is
// reported absent in the capabilities.
#include <Arduino.h>
#include <Wire.h>
#include <esp32s3/rom/cache.h>

#define LGFX_USE_V1
#include <LovyanGFX.hpp>
#include <lgfx/v1/platforms/esp32s3/Bus_RGB.hpp>
#include <lgfx/v1/platforms/esp32s3/Panel_RGB.hpp>

#include <cstring>

#include "board.h"
#include "pins.h"

namespace board {

using namespace pixelhub;

const char* const kModel = "elecrow-crowpanel-50-hmi";

namespace {

constexpr uint16_t kWidth = 800;
constexpr uint16_t kHeight = 480;
constexpr uint32_t kStride = kWidth * 2;  // RGB565: 1600 bytes, = LovyanGFX line pitch

// PWM dimming of the MT9201 EN pin. Its datasheet (Aerosemi) specifies EN as
// enable and brightness input for a 20 kHz–1 MHz PWM signal; not tried on
// this board. Build with -DPIXELHUB_BACKLIGHT_PWM=0 for plain on/off (then
// any brightness > 0 is full).
#ifndef PIXELHUB_BACKLIGHT_PWM
#define PIXELHUB_BACKLIGHT_PWM 1
#endif
constexpr uint32_t kPwmHz = 25000;
constexpr uint8_t kPwmChannel = 0;
constexpr uint8_t kPwmBits = 8;

class Lgfx : public lgfx::LGFX_Device {
 public:
  lgfx::Bus_RGB bus;
  lgfx::Panel_RGB panel;
  Lgfx() {
    auto b = bus.config();
    b.panel = &panel;
    std::memcpy(b.pin_data, pins::kLcdData, sizeof pins::kLcdData);
    b.pin_henable = pins::kLcdDe;
    b.pin_vsync = pins::kLcdVsync;
    b.pin_hsync = pins::kLcdHsync;
    b.pin_pclk = pins::kLcdPclk;
    b.freq_write = pins::kPclkHz;
    b.hsync_polarity = 0;
    b.hsync_front_porch = pins::kHsyncFront;
    b.hsync_pulse_width = pins::kHsyncPulse;
    b.hsync_back_porch = pins::kHsyncBack;
    b.vsync_polarity = 0;
    b.vsync_front_porch = pins::kVsyncFront;
    b.vsync_pulse_width = pins::kVsyncPulse;
    b.vsync_back_porch = pins::kVsyncBack;
    b.pclk_active_neg = 1;
    b.de_idle_high = 0;
    b.pclk_idle_high = 0;
    bus.config(b);
    auto p = panel.config();
    p.memory_width = kWidth;
    p.memory_height = kHeight;
    p.panel_width = kWidth;
    p.panel_height = kHeight;
    panel.config(p);
    panel.setBus(&bus);
    setPanel(&panel);
  }
};

Lgfx g_lcd;

// CPU writes to the PSRAM framebuffer sit in the data cache; the LCD DMA
// reads PSRAM directly, so changed lines are written back explicitly
// (LovyanGFX 1.3.0's Bus_RGB does not do this).
void write_back(const uint8_t* p, size_t n) {
  const uintptr_t a = reinterpret_cast<uintptr_t>(p) & ~static_cast<uintptr_t>(31);
  const size_t len = (reinterpret_cast<uintptr_t>(p) + n - a + 31) & ~static_cast<size_t>(31);
  Cache_WriteBack_Addr(static_cast<uint32_t>(a), static_cast<uint32_t>(len));
}

class CrowPanelLcd : public DisplayDriver {
 public:
  bool begin(bool) override {
    if (started_) return true;
    if (!g_lcd.init()) return false;
    fb_ = g_lcd.bus.getDMABuffer(0);  // 768,000 bytes in PSRAM, allocated once by Bus_RGB
    if (fb_ == nullptr) return false;
    view_.data = fb_;
    view_.size = static_cast<size_t>(kStride) * kHeight;
    view_.width = kWidth;
    view_.height = kHeight;
    view_.format = PixelFormat::RGB565;  // LovyanGFX swap565 = protocol big-endian RGB565
#if PIXELHUB_BACKLIGHT_PWM
    ledcSetup(kPwmChannel, kPwmHz, kPwmBits);
    ledcAttachPin(pins::kBacklight, kPwmChannel);
#else
    pinMode(pins::kBacklight, OUTPUT);
#endif
    set_brightness(100);
    started_ = true;
    return true;
  }
  FramebufferView framebuffer() override { return view_; }
  bool supports_partial() const override { return true; }
  bool present(RefreshMode) override {
    if (fb_ == nullptr) return false;
    write_back(fb_, view_.size);
    return true;
  }
  bool present_rect(const Rect& r, RefreshMode) override {
    if (fb_ == nullptr || r.y >= kHeight) return false;
    const uint32_t rows = (r.y + r.h > kHeight) ? kHeight - r.y : r.h;
    write_back(fb_ + static_cast<size_t>(r.y) * kStride, static_cast<size_t>(rows) * kStride);
    return true;
  }
  bool present_patch(const uint8_t* data, const Rect& r, RefreshMode) override {
    if (fb_ == nullptr || r.x + r.w > kWidth || r.y + r.h > kHeight) return false;
    const size_t row = static_cast<size_t>(r.w) * 2;
    for (uint16_t y = 0; y < r.h; ++y)
      std::memcpy(fb_ + static_cast<size_t>(r.y + y) * kStride + r.x * 2u, data + y * row, row);
    return present_rect(r, RefreshMode::Partial);
  }
  void sleep() override {}  // mains powered: no deep sleep
  bool set_brightness(uint8_t pct) override {
    if (pct > 100) pct = 100;
#if PIXELHUB_BACKLIGHT_PWM
    ledcWrite(kPwmChannel, (static_cast<uint32_t>(pct) * ((1u << kPwmBits) - 1u) + 50u) / 100u);
#else
    digitalWrite(pins::kBacklight, pct > 0 ? HIGH : LOW);
#endif
    return true;
  }

 private:
  uint8_t* fb_ = nullptr;
  FramebufferView view_;
  bool started_ = false;
};

CrowPanelLcd g_display;

// ---- GT911 (own minimal reader; protocol from Elecrow's touch.cpp) --------------

uint8_t g_gt911 = 0;  // I2C address, 0 = no touch controller found
bool g_has_pca9557 = false;

bool i2c_present(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

uint8_t pca_read(uint8_t reg) {
  Wire.beginTransmission(pins::kPca9557);
  Wire.write(reg);
  Wire.endTransmission();
  Wire.requestFrom(pins::kPca9557, static_cast<uint8_t>(1));
  return Wire.available() ? static_cast<uint8_t>(Wire.read()) : 0xFF;
}

void pca_write(uint8_t reg, uint8_t v) {
  Wire.beginTransmission(pins::kPca9557);
  Wire.write(reg);
  Wire.write(v);
  Wire.endTransmission();
}

bool gt_read(uint16_t reg, uint8_t* out, size_t n) {
  Wire.beginTransmission(g_gt911);
  Wire.write(static_cast<uint8_t>(reg >> 8));
  Wire.write(static_cast<uint8_t>(reg & 0xFF));
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(g_gt911, static_cast<uint8_t>(n)) != n) return false;
  for (size_t i = 0; i < n; ++i) out[i] = static_cast<uint8_t>(Wire.read());
  return true;
}

void gt_clear_status() {
  Wire.beginTransmission(g_gt911);
  Wire.write(0x81);
  Wire.write(0x4E);
  Wire.write(0);
  Wire.endTransmission();
}

void touch_init() {
  Wire.begin(pins::kI2cSda, pins::kI2cScl);
  g_has_pca9557 = i2c_present(pins::kPca9557);
  if (g_has_pca9557) {
    // V3.0 sequence (Elecrow readme / touch.cpp): IO0 (reset) and IO1 (INT)
    // low, 20 ms, IO0 high, 100 ms, IO1 back to input.
    pca_write(0x03, 0xFC);
    pca_write(0x01, pca_read(0x01) & 0xFC);
    delay(20);
    pca_write(0x01, pca_read(0x01) | 0x01);
    delay(100);
    pca_write(0x03, pca_read(0x03) | 0x02);
  }
  for (uint8_t addr : {pins::kGt911A, pins::kGt911B}) {
    g_gt911 = addr;
    uint8_t id[4];
    if (gt_read(0x8140, id, sizeof id) && id[0] == '9') return;  // product id "911"
  }
  g_gt911 = 0;
}

}  // namespace

DisplayDriver& display() { return g_display; }

void fill_capabilities(Capabilities& c) {
  c.model = kModel;
  c.technology = Technology::Lcd;
  c.native_width = kWidth;
  c.native_height = kHeight;
  c.orientations_mask = 0x0F;  // own screens can be drawn for any mounting
  c.colour = ColourClass::Rgb;
  c.pixel_formats[0] = PixelFormat::RGB565;
  c.pixel_format_count = 1;
  // The panel scans at about 12 MHz / (855 × 504) ≈ 27.8 Hz; frames are
  // bounded by Wi-Fi long before that. 10 is the firmware's ceiling.
  c.max_frame_rate = 10;
  c.min_refresh_interval_s = 0;
  c.touch = g_gt911 != 0;
  c.touch_max_points = 1;  // only the first contact is reported
  c.gesture_tap = c.gesture_long_press = c.gesture_swipe = true;
  c.buttons_mask = 0;      // BOOT is the pixel clock; RESET is not an input
  c.brightness_control = true;
  c.partial_refresh = true;  // region blits
  c.battery = false;         // no battery ADC net in the V3.0 schematic
  c.deep_sleep = false;
  c.compression_rle = true;
  c.compression_deflate = true;
  c.modes[0] = TransportMode::Push;
  c.modes[1] = TransportMode::Pull;
  c.mode_count = 2;
  c.max_message_bytes = 15360;
  c.deflate_window_bits = 15;  // 32 KiB window buffer for regions that are not whole rows
  c.range_requests = false;
}

void init_inputs() { touch_init(); }
uint64_t wake_gpio_mask() { return 0; }
size_t buttons_in_mask(uint64_t, Button*, size_t) { return 0; }
bool is_pressed(Button) { return false; }

bool read_touch(bool& down, uint16_t& x, uint16_t& y) {
  if (g_gt911 == 0) return false;
  uint8_t status;
  if (!gt_read(0x814E, &status, 1) || !(status & 0x80)) return false;  // no new frame
  const uint8_t n = status & 0x0F;
  uint8_t p[7];
  const bool ok = n > 0 && n <= 5 && gt_read(0x814F, p, sizeof p);
  gt_clear_status();
  if (n == 0) {
    down = false;
    return true;
  }
  if (!ok) return false;
  const uint16_t rx = static_cast<uint16_t>(p[1] | (p[2] << 8));
  const uint16_t ry = static_cast<uint16_t>(p[3] | (p[4] << 8));
  down = true;
  x = rx < kWidth ? rx : kWidth - 1;
  y = ry < kHeight ? ry : kHeight - 1;
  return true;
}

// Touch and hold the screen right after power-on: 5 s opens the Wi-Fi portal,
// 15 s does a factory reset (there are no usable buttons on this board).
BootRequest boot_request() {
  bool down = false;
  uint16_t x, y;
  const uint32_t start = millis();
  uint32_t last_seen = start;
  bool touched = false;
  while (millis() - start < 15000) {
    if (read_touch(down, x, y)) {
      if (!down) break;
      touched = true;
      last_seen = millis();
    } else if (!touched && millis() - start > 300) {
      return BootRequest::None;  // nobody is touching
    } else if (touched && millis() - last_seen > 500) {
      break;  // no fresh data for a while: treat as released
    }
    delay(20);
  }
  const uint32_t held = millis() - start;
  if (!touched) return BootRequest::None;
  if (held >= 15000) return BootRequest::FactoryReset;
  if (held >= 5000) return BootRequest::Portal;
  return BootRequest::None;
}

void before_deep_sleep() {}
bool panel_kept_power_in_sleep() { return false; }

}  // namespace board
