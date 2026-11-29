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

// Local actions on a 5 s hold right after boot or wake.
constexpr pixelhub::Button kFactoryResetButton = pixelhub::Button::Menu;
constexpr pixelhub::Button kPortalButton = pixelhub::Button::Back;

// Called after display().sleep(), just before esp_deep_sleep_start().
void before_deep_sleep();
// True if the panel keeps power and controller RAM through MCU deep sleep
// (partial refresh possible after a timer or button wake).
bool panel_kept_power_in_sleep();

}  // namespace board
