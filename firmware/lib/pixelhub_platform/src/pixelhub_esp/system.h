// ESP32 implementations of Clock, Random and MetricsSource, plus boot/sleep
// helpers: wake reason, RTC-retained WakeState, watchdog, deep sleep.
#pragma once

#include <cstdint>

#include "pixelhub/platform_api.h"
#include "pixelhub/wake_state.h"

namespace pixelhub_esp {

using namespace pixelhub;

class EspClock : public Clock {
 public:
  uint32_t uptime_ms() override;
  void sleep_ms(uint32_t ms) override;  // feeds the task watchdog
  int64_t now_s() override;             // gettimeofday: kept by the RTC through deep sleep
  bool has_wall_time() override;
  void set_wall_time(int64_t unix_s) override;
};

class EspRandom : public Random {
 public:
  uint32_t next_u32() override;  // esp_random(): hardware RNG (true random with RF on)
};

class EspMetrics : public MetricsSource {
 public:
  DeviceMetrics read() override;
};

// Why this boot happened, and which button woke us (bit mask of GPIOs).
WakeReason boot_wake_reason();
uint64_t wake_button_mask();
// True when the chip woke from deep sleep (RTC memory and held pins valid).
bool woke_from_deep_sleep();

// RTC_NOINIT copy of WakeState: survives deep sleep and software restarts,
// garbage after power-on (adopt() rejects it then).
void load_wake_state(WakeState& s);
void save_wake_state(const WakeState& s);

// "esp32s3-" + factory MAC in hex (capabilities.id).
void device_id(char* out, size_t cap);
// "PixelHub-XXXX" from the last two MAC bytes.
void ap_name(char* out, size_t cap);

void watchdog_begin(uint32_t timeout_s);
void watchdog_feed();
void watchdog_pause();   // around a blocking library loop (provisioning portal)
void watchdog_resume();

// Deep sleep for `seconds` (0 = no timer), waking also on any of the
// active-low buttons in `button_mask` (ext1, ESP_EXT1_WAKEUP_ANY_LOW).
[[noreturn]] void deep_sleep(uint32_t seconds, uint64_t button_mask);

}  // namespace pixelhub_esp
