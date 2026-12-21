// What the shared app needs from a board profile. Exactly one profile under
// src/boards/<board>/ is compiled per PlatformIO env (build_src_filter).
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/messages.h"
#include "pixelhub/platform_api.h"

namespace board {

// Catalogue id (hardware/catalogue/<id>.yaml) and display name.
extern const char* const kModel;

pixelhub::DisplayDriver& display();

// Static facts; the app fills id, firmware_version and free_memory.
void fill_capabilities(pixelhub::Capabilities& c);

void init_inputs();
// GPIOs that may wake the chip from deep sleep (ext1, any low).
uint64_t wake_gpio_mask();
// Buttons whose GPIO bit is set in `gpio_mask` (from the ext1 wake status).
size_t buttons_in_mask(uint64_t gpio_mask, pixelhub::Button* out, size_t cap);
bool is_pressed(pixelhub::Button b);

// Local action requested by holding something right after boot or wake
// (board-specific: buttons on the e-paper, the touch screen on the LCD).
enum class BootRequest : uint8_t { None, Portal, FactoryReset };
BootRequest boot_request();

// One touch sample: returns false when the controller has no new data
// (keep the previous state); else `down` and native (x, y).
bool read_touch(bool& down, uint16_t& x, uint16_t& y);

// Called after display().sleep(), just before esp_deep_sleep_start().
void before_deep_sleep();
// True if the panel keeps power and controller RAM through MCU deep sleep
// (partial refresh possible after a timer or button wake).
bool panel_kept_power_in_sleep();

}  // namespace board
