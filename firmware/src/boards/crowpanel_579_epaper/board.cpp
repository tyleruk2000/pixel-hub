// Board profile: Elecrow CrowPanel 5.79" e-paper (792×272, two cascaded
// SSD1683). The panel driver is GxEPD2 (GPL-3.0): this file, and therefore
// this board's firmware binary, is distributed under GPL-3.0 (see
// firmware/LICENSING.md). GxEPD2 is used only here, behind DisplayDriver, so
// an MIT SSD1683 driver can replace it without touching the core.
#include <Arduino.h>
#include <SPI.h>
#include <driver/gpio.h>
#include <gdey/GxEPD2_579_GDEY0579T93.h>

#include <cstring>

#include "board.h"
#include "pins.h"

namespace board {

using namespace pixelhub;

const char* const kModel = "elecrow-crowpanel-579-epaper";

namespace {

constexpr uint16_t kWidth = GxEPD2_579_GDEY0579T93::WIDTH;   // 792
constexpr uint16_t kHeight = GxEPD2_579_GDEY0579T93::HEIGHT;  // 272
constexpr size_t kFbSize = (kWidth / 8) * kHeight;            // 99 × 272 = 26,928
static_assert(kWidth % 8 == 0, "GxEPD2 writes whole bytes; native stride must be exact");

// Keep the panel supply on and the controller in deep-sleep mode 1 (RAM kept)
// while the ESP32 deep-sleeps, so the next frame can be a partial refresh
// (GxEPD2: "initial false for re-init after processor deep sleep wake up, if
// display power supply was kept"). Set to 0 to cut panel power instead: lower
// (unmeasured) sleep current, but every refresh after a sleep is then full.
#ifndef PIXELHUB_EPD_KEEP_POWER_IN_SLEEP
#define PIXELHUB_EPD_KEEP_POWER_IN_SLEEP 1
#endif

// One native MONO1 framebuffer: protocol MONO1 (1 = white, MSB = leftmost)
// is exactly GxEPD2's bitmap and the SSD1683 RAM layout, so frames are
// decoded straight into it and written without conversion or a second copy.
uint8_t g_fb[kFbSize];

class CrowPanelEpd : public DisplayDriver {
 public:
  CrowPanelEpd() : epd_(pins::kEpdCs, pins::kEpdDc, pins::kEpdRst, pins::kEpdBusy) {}

  bool begin(bool panel_retained) override {
    retained_ = panel_retained;
    view_.data = g_fb;
    view_.size = sizeof g_fb;
    view_.width = kWidth;
    view_.height = kHeight;
    view_.format = PixelFormat::MONO1;
    return true;  // the panel itself is powered lazily, on the first present
  }

  FramebufferView framebuffer() override { return view_; }
  bool supports_partial() const override { return true; }

  bool present(RefreshMode mode) override {
    if (!power_up()) return false;
    if (mode == RefreshMode::Full || !retained_) {
      // Same sequence as GxEPD2_BW::display(false): both RAMs, full refresh.
      epd_.writeImageForFullRefresh(g_fb, 0, 0, kWidth, kHeight);
      epd_.refresh(false);
    } else {
      epd_.writeImage(g_fb, 0, 0, kWidth, kHeight);
      epd_.refresh(true);
    }
    // Previous-image RAM = what is now shown, for the next partial (fast
    // partial update panels need it: GxEPD2_BW::display does the same).
    epd_.writeImageAgain(g_fb, 0, 0, kWidth, kHeight);
    epd_.powerOff();
    retained_ = true;
    return true;
  }

  bool present_patch(const uint8_t* data, const Rect& r, RefreshMode) override {
    // Only on top of a known image: after a power loss the controller RAM is
    // garbage and any refresh would show it.
    if (!retained_ || r.x % 8 != 0 || (r.w % 8 != 0 && r.x + r.w != kWidth)) return false;
    if (!power_up()) return false;
    epd_.writeImage(data, static_cast<int16_t>(r.x), static_cast<int16_t>(r.y),
                    static_cast<int16_t>(r.w), static_cast<int16_t>(r.h));
    epd_.refresh(static_cast<int16_t>(r.x), static_cast<int16_t>(r.y), static_cast<int16_t>(r.w),
                 static_cast<int16_t>(r.h));
    epd_.writeImageAgain(data, static_cast<int16_t>(r.x), static_cast<int16_t>(r.y),
                         static_cast<int16_t>(r.w), static_cast<int16_t>(r.h));
    epd_.powerOff();
    return true;
  }

  void sleep() override {
    if (powered_) epd_.hibernate();  // powerOff + controller deep sleep (needs RST to wake)
  }

  bool powered() const { return powered_; }

 private:
  bool power_up() {
    if (powered_) return true;
    gpio_hold_dis(static_cast<gpio_num_t>(pins::kEpdPower));
    gpio_hold_dis(static_cast<gpio_num_t>(pins::kEpdRst));
    gpio_hold_dis(static_cast<gpio_num_t>(pins::kEpdCs));
    pinMode(pins::kEpdPower, OUTPUT);
    digitalWrite(pins::kEpdPower, HIGH);
    if (!retained_) delay(50);  // settle after switching the supply on (value not from a datasheet)
    SPI.begin(pins::kEpdSck, -1, pins::kEpdMosi, pins::kEpdCs);  // GxEPD2's own begin() is then a no-op
    // initial=false always: GxEPD2's "initial" path clears the screen with an
    // extra full refresh; our policy already makes the first frame full.
    epd_.init(0, false, 10, false);
    powered_ = true;
    return true;
  }

  GxEPD2_579_GDEY0579T93 epd_;
  FramebufferView view_;
  bool retained_ = false;
  bool powered_ = false;
};

CrowPanelEpd g_display;

struct ButtonPin {
  Button button;
  int gpio;
};
constexpr ButtonPin kButtons[] = {
    {Button::Menu, pins::kButtonMenu},  {Button::Back, pins::kButtonExit},
    {Button::Up, pins::kDialUp},        {Button::Down, pins::kDialDown},
    {Button::Confirm, pins::kDialConfirm},
};

}  // namespace

DisplayDriver& display() { return g_display; }

void fill_capabilities(Capabilities& c) {
  c.model = kModel;
  c.technology = Technology::Eink;
  c.native_width = kWidth;   // native = GxEPD2 rotation 0 (catalogue, §7.1)
  c.native_height = kHeight;
  c.orientations_mask = 0x0F;  // own screens drawn for 0/90/180/270
  c.colour = ColourClass::Mono;
  c.pixel_formats[0] = PixelFormat::MONO1;
  c.pixel_format_count = 1;
  // GxEPD2 timings for this panel: full 2200 ms, partial 450 ms. 0.5 frames/s
  // is a conservative ceiling; 5 s between frames is a firmware policy
  // (also the pull floor), not a panel limit.
  c.max_frame_rate = 0.5f;
  c.min_refresh_interval_s = 5;
  c.touch = false;
  c.buttons_mask = button_bit(Button::Menu) | button_bit(Button::Back) | button_bit(Button::Up) |
                   button_bit(Button::Down) | button_bit(Button::Confirm);
  c.brightness_control = false;
  c.partial_refresh = true;
  // A Li-ion connector exists, but no GPIO reaches the BAT net (schematic):
  // the firmware cannot report battery fields, so it does not claim them.
  c.battery = false;
  c.deep_sleep = true;
  c.compression_rle = true;
  c.compression_deflate = true;  // ROM tinfl into the framebuffer: any window
  c.modes[0] = TransportMode::Pull;
  c.mode_count = 1;
  c.max_message_bytes = 15360;   // unused in pull mode; schema minimum is 1024
  c.deflate_window_bits = 15;
  c.range_requests = false;      // bodies are streamed; Range is not used
}

void init_inputs() {
  for (const auto& b : kButtons) pinMode(b.gpio, INPUT_PULLUP);
}

uint64_t wake_gpio_mask() {
  uint64_t m = 0;
  for (const auto& b : kButtons) m |= 1ull << b.gpio;
  return m;
}

size_t buttons_in_mask(uint64_t gpio_mask, Button* out, size_t cap) {
  size_t n = 0;
  for (const auto& b : kButtons)
    if ((gpio_mask & (1ull << b.gpio)) && n < cap) out[n++] = b.button;
  return n;
}

bool is_pressed(Button btn) {
  for (const auto& b : kButtons)
    if (b.button == btn) return digitalRead(b.gpio) == LOW;
  return false;
}

namespace {
bool held(Button b, uint32_t ms) {
  const uint32_t start = millis();
  while (is_pressed(b)) {
    if (millis() - start >= ms) return true;
    delay(20);
  }
  return false;
}
}  // namespace

// Hold MENU 5 s: factory reset. Hold EXIT 5 s: Wi-Fi portal.
BootRequest boot_request() {
  if (is_pressed(Button::Menu) && held(Button::Menu, 5000)) return BootRequest::FactoryReset;
  if (is_pressed(Button::Back) && held(Button::Back, 5000)) return BootRequest::Portal;
  return BootRequest::None;
}

bool read_touch(bool&, uint16_t&, uint16_t&) { return false; }  // no touch layer

void before_deep_sleep() {
#if PIXELHUB_EPD_KEEP_POWER_IN_SLEEP
  if (g_display.powered()) {
    // Hold supply on, RST and CS high (a low RST would reset the controller).
    // IO7 is an RTC pad; IO45/IO47 need the digital-GPIO deep-sleep hold.
    gpio_hold_en(static_cast<gpio_num_t>(pins::kEpdPower));
    gpio_hold_en(static_cast<gpio_num_t>(pins::kEpdRst));
    gpio_hold_en(static_cast<gpio_num_t>(pins::kEpdCs));
    gpio_deep_sleep_hold_en();
  }
#else
  pinMode(pins::kEpdPower, OUTPUT);
  digitalWrite(pins::kEpdPower, LOW);
#endif
}

bool panel_kept_power_in_sleep() { return PIXELHUB_EPD_KEEP_POWER_IN_SLEEP != 0; }

}  // namespace board
