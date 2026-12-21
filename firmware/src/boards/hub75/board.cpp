// Board profile: HUB75 LED matrix on an ESP32-S3, driven by
// mrcodetastic/ESP32-HUB75-MatrixPanel-DMA (MIT). One profile for the
// Waveshare ESP32-S3-RGB-Matrix, a hand-wired ESP32-S3-DevKitC-1 and the
// Adafruit MatrixPortal S3; pins, geometry and panel options are build flags
// (see platformio.ini and docs/firmware.md).
//
// Decode path: the library keeps the panel image as DMA bitplanes, which are
// not a pixel framebuffer. Frames are therefore decoded into a small scratch
// framebuffer in internal RAM in the negotiated format (RGB888 or RGB565;
// 24,576 / 16,384 bytes for 128×64), and each changed rectangle is then
// copied pixel by pixel into the library with drawPixelRGB888(). For a full
// 128×64 frame that is 8,192 calls; with double buffering every present
// redraws the whole scratch into the back buffer and flips.
#include <Arduino.h>
#include <ESP32-HUB75-MatrixPanel-I2S-DMA.h>

#include <cstring>

#include "board.h"

#ifndef PIXELHUB_BOARD_MODEL
#error "PIXELHUB_BOARD_MODEL (catalogue id) must be set by the env"
#endif

// ---- Build-time options (defaults = PixelHub reference: 2 × 64×64) --------------
#ifndef PIXELHUB_HUB75_PANEL_W
#define PIXELHUB_HUB75_PANEL_W 64
#endif
#ifndef PIXELHUB_HUB75_PANEL_H
#define PIXELHUB_HUB75_PANEL_H 64
#endif
#ifndef PIXELHUB_HUB75_CHAIN
#define PIXELHUB_HUB75_CHAIN 2
#endif
#ifndef PIXELHUB_HUB75_DRIVER  // HUB75_I2S_CFG::shift_driver: 0 SHIFTREG, 1 FM6124, 2 FM6126A, 3 ICN2038S, 4 MBI5124, 5 DP3246
#define PIXELHUB_HUB75_DRIVER 0
#endif
#ifndef PIXELHUB_HUB75_LINE_DRIVER  // HUB75_I2S_CFG::line_driver, 0 = TYPE138
#define PIXELHUB_HUB75_LINE_DRIVER 0
#endif
#ifndef PIXELHUB_HUB75_CLKPHASE
#define PIXELHUB_HUB75_CLKPHASE 1
#endif
#ifndef PIXELHUB_HUB75_I2S_HZ  // passed through; note 3.1.0 defines HZ_10M as 8 MHz
#define PIXELHUB_HUB75_I2S_HZ 8000000
#endif
#ifndef PIXELHUB_HUB75_DOUBLE_BUFFER
#define PIXELHUB_HUB75_DOUBLE_BUFFER 0
#endif
#ifndef PIXELHUB_HUB75_LATCH_BLANKING  // 0 = library auto (4, or 8 above 10 MHz)
#define PIXELHUB_HUB75_LATCH_BLANKING 0
#endif
#ifndef PIXELHUB_HUB75_MIN_REFRESH
#define PIXELHUB_HUB75_MIN_REFRESH 60
#endif
// Pins: the library's ESP32-S3 defaults (esp32s3-default-pins.hpp), E = 9.
#ifndef PIXELHUB_HUB75_R1
#define PIXELHUB_HUB75_R1 4
#endif
#ifndef PIXELHUB_HUB75_G1
#define PIXELHUB_HUB75_G1 5
#endif
#ifndef PIXELHUB_HUB75_B1
#define PIXELHUB_HUB75_B1 6
#endif
#ifndef PIXELHUB_HUB75_R2
#define PIXELHUB_HUB75_R2 7
#endif
#ifndef PIXELHUB_HUB75_G2
#define PIXELHUB_HUB75_G2 15
#endif
#ifndef PIXELHUB_HUB75_B2
#define PIXELHUB_HUB75_B2 16
#endif
#ifndef PIXELHUB_HUB75_A
#define PIXELHUB_HUB75_A 18
#endif
#ifndef PIXELHUB_HUB75_B
#define PIXELHUB_HUB75_B 8
#endif
#ifndef PIXELHUB_HUB75_C
#define PIXELHUB_HUB75_C 3
#endif
#ifndef PIXELHUB_HUB75_D
#define PIXELHUB_HUB75_D 42
#endif
#ifndef PIXELHUB_HUB75_E
#define PIXELHUB_HUB75_E 9
#endif
#ifndef PIXELHUB_HUB75_LAT
#define PIXELHUB_HUB75_LAT 40
#endif
#ifndef PIXELHUB_HUB75_OE
#define PIXELHUB_HUB75_OE 2
#endif
#ifndef PIXELHUB_HUB75_CLK
#define PIXELHUB_HUB75_CLK 41
#endif
#ifndef PIXELHUB_DEFLATE_WINDOW_BITS
#define PIXELHUB_DEFLATE_WINDOW_BITS 15
#endif
#ifndef PIXELHUB_HUB75_BOOT_BUTTON  // BOOT (GPIO0) is readable once the chip runs
#define PIXELHUB_HUB75_BOOT_BUTTON 0
#endif

namespace board {

using namespace pixelhub;

const char* const kModel = PIXELHUB_BOARD_MODEL;

namespace {

constexpr uint16_t kWidth = PIXELHUB_HUB75_PANEL_W * PIXELHUB_HUB75_CHAIN;
constexpr uint16_t kHeight = PIXELHUB_HUB75_PANEL_H;
static_assert(kWidth <= 4096 && kHeight <= 4096, "protocol limit");
uint8_t g_scratch[static_cast<size_t>(kWidth) * kHeight * 3];  // sized for RGB888

class Hub75Display : public DisplayDriver {
 public:
  bool begin(bool) override {
    if (dma_ != nullptr) return true;
    HUB75_I2S_CFG::i2s_pins pins = {PIXELHUB_HUB75_R1, PIXELHUB_HUB75_G1, PIXELHUB_HUB75_B1,
                                    PIXELHUB_HUB75_R2, PIXELHUB_HUB75_G2, PIXELHUB_HUB75_B2,
                                    PIXELHUB_HUB75_A,  PIXELHUB_HUB75_B,  PIXELHUB_HUB75_C,
                                    PIXELHUB_HUB75_D,  PIXELHUB_HUB75_E,  PIXELHUB_HUB75_LAT,
                                    PIXELHUB_HUB75_OE, PIXELHUB_HUB75_CLK};
    for (int dbuf = PIXELHUB_HUB75_DOUBLE_BUFFER; dbuf >= 0 && dma_ == nullptr; --dbuf) {
      HUB75_I2S_CFG cfg(PIXELHUB_HUB75_PANEL_W, PIXELHUB_HUB75_PANEL_H, PIXELHUB_HUB75_CHAIN, pins,
                        static_cast<HUB75_I2S_CFG::shift_driver>(PIXELHUB_HUB75_DRIVER),
                        static_cast<HUB75_I2S_CFG::line_driver>(PIXELHUB_HUB75_LINE_DRIVER),
                        dbuf != 0, static_cast<HUB75_I2S_CFG::clk_speed>(PIXELHUB_HUB75_I2S_HZ),
                        PIXELHUB_HUB75_LATCH_BLANKING, PIXELHUB_HUB75_CLKPHASE != 0,
                        PIXELHUB_HUB75_MIN_REFRESH);
      auto* d = new MatrixPanel_I2S_DMA(cfg);  // once, at boot; DMA buffers in internal RAM
      if (d->begin()) {
        dma_ = d;
        double_ = dbuf != 0;
      } else {
        delete d;  // not enough DMA memory for double buffering: retry single
      }
    }
    if (dma_ == nullptr) return false;
    set_pixel_format(PixelFormat::RGB888);
    set_brightness(50);
    dma_->clearScreen();
    return true;
  }
  FramebufferView framebuffer() override { return view_; }
  bool set_pixel_format(PixelFormat f) override {
    if (f != PixelFormat::RGB888 && f != PixelFormat::RGB565) return false;
    if (f == view_.format) return true;
    view_.data = g_scratch;
    view_.width = kWidth;
    view_.height = kHeight;
    view_.format = f;
    view_.size = static_cast<size_t>(payload_size(f, kWidth, kHeight));
    std::memset(g_scratch, 0, sizeof g_scratch);
    return true;
  }
  bool supports_partial() const override { return true; }
  bool present(RefreshMode) override { return blit(Rect{0, 0, kWidth, kHeight}); }
  bool present_rect(const Rect& r, RefreshMode) override {
    return blit(double_ ? Rect{0, 0, kWidth, kHeight} : r);
  }
  bool present_patch(const uint8_t* data, const Rect& r, RefreshMode) override {
    if (r.x + r.w > kWidth || r.y + r.h > kHeight) return false;
    const uint8_t bpp = view_.format == PixelFormat::RGB888 ? 3 : 2;
    const size_t row = static_cast<size_t>(r.w) * bpp;
    for (uint16_t y = 0; y < r.h; ++y)
      std::memcpy(g_scratch + (static_cast<size_t>(r.y + y) * kWidth + r.x) * bpp, data + y * row, row);
    return present_rect(r, RefreshMode::Partial);
  }
  void sleep() override {}
  bool set_brightness(uint8_t pct) override {
    if (dma_ == nullptr) return false;
    if (pct > 100) pct = 100;
    dma_->setBrightness8(static_cast<uint8_t>((pct * 255u + 50u) / 100u));
    return true;
  }

 private:
  bool blit(const Rect& r) {
    if (dma_ == nullptr || view_.data == nullptr) return false;
    const bool rgb888 = view_.format == PixelFormat::RGB888;
    for (uint16_t y = r.y; y < r.y + r.h && y < kHeight; ++y) {
      const uint8_t* p = g_scratch + (static_cast<size_t>(y) * kWidth + r.x) * (rgb888 ? 3 : 2);
      for (uint16_t x = r.x; x < r.x + r.w && x < kWidth; ++x) {
        uint8_t cr, cg, cb;
        if (rgb888) {
          cr = p[0];
          cg = p[1];
          cb = p[2];
          p += 3;
        } else {
          rgb565_unpack(rgb565_read_be(p), cr, cg, cb);
          p += 2;
        }
        dma_->drawPixelRGB888(static_cast<int16_t>(x), static_cast<int16_t>(y), cr, cg, cb);
      }
    }
    if (double_) dma_->flipDMABuffer();
    return true;
  }

  MatrixPanel_I2S_DMA* dma_ = nullptr;
  bool double_ = false;
  FramebufferView view_;
};

Hub75Display g_display;

}  // namespace

DisplayDriver& display() { return g_display; }

void fill_capabilities(Capabilities& c) {
  c.model = kModel;
  c.technology = Technology::LedMatrix;
  c.native_width = kWidth;
  c.native_height = kHeight;
  c.orientations_mask = 0x0F;
  c.colour = ColourClass::Rgb;
  c.pixel_formats[0] = PixelFormat::RGB888;  // library default colour depth: 8 bits per channel
  c.pixel_formats[1] = PixelFormat::RGB565;
  c.pixel_format_count = 2;
  // The panel refresh (min_refresh_rate 60 Hz) is independent of frames; frame
  // rate is bounded by Wi-Fi and the blit. 30 is the firmware's ceiling, not a
  // measurement.
  c.max_frame_rate = 30;
  c.min_refresh_interval_s = 0;
  c.touch = false;
  c.buttons_mask = 0;
  c.brightness_control = true;  // setBrightness8 (OE duty)
  c.partial_refresh = true;     // region blits
  c.battery = false;
  c.deep_sleep = false;
  c.compression_rle = true;
  c.compression_deflate = true;
  c.modes[0] = TransportMode::Push;
  c.modes[1] = TransportMode::Pull;
  c.mode_count = 2;
  c.max_message_bytes = 15360;
  c.deflate_window_bits = PIXELHUB_DEFLATE_WINDOW_BITS;  // 4 KiB window buffer for regions
  c.range_requests = false;
}

void init_inputs() { pinMode(PIXELHUB_HUB75_BOOT_BUTTON, INPUT_PULLUP); }
uint64_t wake_gpio_mask() { return 0; }
size_t buttons_in_mask(uint64_t, Button*, size_t) { return 0; }
bool is_pressed(Button) { return false; }
bool read_touch(bool&, uint16_t&, uint16_t&) { return false; }

// Hold BOOT right after power-on: 5 s opens the Wi-Fi portal, 15 s factory reset.
BootRequest boot_request() {
  const uint32_t start = millis();
  while (digitalRead(PIXELHUB_HUB75_BOOT_BUTTON) == LOW) {
    if (millis() - start >= 15000) return BootRequest::FactoryReset;
    delay(20);
  }
  const uint32_t held = millis() - start;
  return held >= 5000 ? BootRequest::Portal : BootRequest::None;
}

void before_deep_sleep() {}
bool panel_kept_power_in_sleep() { return false; }

}  // namespace board
