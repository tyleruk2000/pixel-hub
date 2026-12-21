// Adafruit #326 STEMMA QT (128x64, charge pump, hardware auto-reset).
// Register semantics from Solomon Systech SSD1306 Rev 1.1, sections 8–10
// and charge pump application note. No graphics library is required.
#pragma once

#include <Wire.h>

#include "panels.h"
#include "pixelhub/messages.h"

namespace board {

class Panel {
 public:
  static constexpr const char* model = "generic-esp32-s3-devkitc-ssd1306";
  static constexpr auto technology = pixelhub::Technology::Oled;
  static constexpr auto format = pixelhub::PixelFormat::MONO1;
  static constexpr uint16_t width = 128, height = 64;

  bool begin() {
    if (!Wire.begin(8, 9, 400000)) return false;  // SDA, SCL, fast-mode I2C
    delay(100);
    // Two possible jumper settings. An ACK is not a chip ID: dedicate this
    // bus to one verified SSD1306 and reject conflicting addresses.
    const bool high = present(0x3D), low = present(0x3C);
    if (high == low) return false;
    address_ = high ? 0x3D : 0x3C;
    const uint8_t init[] = {
        0xAE,                    // display off until RAM has been cleared
        0xD5, 0x80, 0xA8, 0x3F,  // default oscillator, 64 multiplexed rows
        0xD3, 0,    0x40,        // no offset, start at line 0
        0x8D, 0x14, 0xD9, 0xF1,  // internal charge pump and precharge
        0xA1, 0xC8, 0xDA, 0x12,  // module column and alternating COM wiring
        0x20, 0x00,              // horizontal addressing
        0xA4, 0xA6, 0x2E,        // RAM contents, normal polarity, no scroll
    };
    return send(0, init, sizeof init) && write(image_, {0, 0, width, height}, width / 8) && brightness(128);
  }

  pixelhub::FramebufferView framebuffer() { return {image_, sizeof image_, width, height, format}; }

  bool write(const uint8_t* src, const pixelhub::Rect& r, size_t stride) {
    if (!pages_.update(src, r, stride)) return false;
    const uint8_t first = r.y / 8, last = (r.y + r.h - 1) / 8;
    const uint8_t limits[] = {
        0x21, static_cast<uint8_t>(r.x), static_cast<uint8_t>(r.x + r.w - 1), 0x22, first, last};
    if (!send(0, limits, sizeof limits)) return false;
    for (uint8_t page = first; page <= last; ++page) {
      for (uint16_t x = 0; x < r.w; x += 24) {
        const size_t n = r.w - x > 24 ? 24 : r.w - x;
        if (!send(0x40, pages_.data + page * width + r.x + x, n)) return false;
      }
    }
    return true;
  }

  bool brightness(uint8_t level) {
    const uint8_t cmd[] = {0x81, level, static_cast<uint8_t>(level ? 0xAF : 0xAE)};
    return send(0, cmd, sizeof cmd);
  }

 private:
  static bool present(uint8_t address) {
    Wire.beginTransmission(address);
    return Wire.endTransmission() == 0;
  }
  bool send(uint8_t control, const uint8_t* bytes, size_t n) {
    Wire.beginTransmission(address_);
    const bool ok = Wire.write(control) == 1 && Wire.write(bytes, n) == n;
    return Wire.endTransmission() == 0 && ok;
  }
  uint8_t address_ = 0;
  uint8_t image_[width * height / 8] = {};
  panels::Pages pages_;
};

}  // namespace board
