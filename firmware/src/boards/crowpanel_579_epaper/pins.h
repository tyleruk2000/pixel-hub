// Elecrow CrowPanel ESP32 5.79" E-Paper HMI (DIS08792E), ESP32-S3-WROOM-1-N8R8.
// All pins from hardware/catalogue/elecrow-crowpanel-579-epaper.yaml, whose
// sources are Elecrow's repository at 453aa9e (example spi.h, key and TF
// examples, Eagle schematic net names) and the Elecrow wiki:
//   https://github.com/Elecrow-RD/CrowPanel-ESP32-5.79-E-paper-HMI-Display-with-272-792
//   https://elecrow.com/wiki/CrowPanel_ESP32_E-paper_5.79-inch_HMI_Display.html
// Not verified on hardware by this project.
#pragma once

namespace pins {

// E-paper, 4-wire SPI, write only (no MISO to the panel).
constexpr int kEpdSck = 12;
constexpr int kEpdMosi = 11;
constexpr int kEpdCs = 45;
constexpr int kEpdDc = 46;
constexpr int kEpdRst = 47;
constexpr int kEpdBusy = 48;
// P-MOSFET switch for the panel supply (net IO7_LCD_3.3_CTL): high = on.
constexpr int kEpdPower = 7;

// Buttons, active low (IO1–IO6 are RTC-capable on the ESP32-S3).
constexpr int kButtonMenu = 2;
constexpr int kButtonExit = 1;
constexpr int kDialUp = 6;
constexpr int kDialDown = 4;
constexpr int kDialConfirm = 5;

// Power LED (GPIO41) and TF card (power GPIO42) are not used.

}  // namespace pins
