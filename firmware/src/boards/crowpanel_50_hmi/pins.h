// Elecrow CrowPanel ESP32 HMI 5.0" (DIS07050H, the non-"Advance" model),
// ESP32-S3-WROOM-1-N4R8. Pins and timings from
// hardware/catalogue/elecrow-crowpanel-50-hmi.yaml, whose sources are
// Elecrow's repository at fd959ac (example/V3.0/PlatformIO50/src/main.cpp,
// touch.cpp, V3.0 schematic) and the Elecrow wiki:
//   https://github.com/Elecrow-RD/CrowPanel-5.0-HMI-ESP32-Display-800x480
// Not verified on hardware by this project.
#pragma once

#include <cstdint>

namespace pins {

// 16-bit RGB565 parallel, in LovyanGFX pin_data order B0..B4, G0..G5, R0..R4.
constexpr int8_t kLcdData[16] = {8, 3, 46, 9, 1, 5, 6, 7, 15, 16, 4, 45, 48, 47, 21, 14};
constexpr int kLcdDe = 40;
constexpr int kLcdVsync = 41;
constexpr int kLcdHsync = 39;
constexpr int kLcdPclk = 0;  // also the BOOT strap: BOOT is not an input at run time

// Timings of Elecrow's V3.0 PlatformIO example (the wiki snippet uses 15 MHz).
constexpr uint32_t kPclkHz = 12000000;
constexpr int kHsyncFront = 8, kHsyncPulse = 4, kHsyncBack = 43;
constexpr int kVsyncFront = 8, kVsyncPulse = 4, kVsyncBack = 12;

// Backlight: GPIO2 drives EN of the MT9201 boost LED driver (schematic U4).
constexpr int kBacklight = 2;

// GT911 capacitive touch on I2C (shared with the external connector).
constexpr int kI2cSda = 19;
constexpr int kI2cScl = 20;
constexpr uint8_t kPca9557 = 0x18;  // V3.0 only: IO0 = touch reset, IO1 = INT
constexpr uint8_t kGt911A = 0x5D;
constexpr uint8_t kGt911B = 0x14;

}  // namespace pins
