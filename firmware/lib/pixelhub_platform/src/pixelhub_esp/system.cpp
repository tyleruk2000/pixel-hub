#include "pixelhub_esp/system.h"

#include <Arduino.h>
#include <WiFi.h>
#include <driver/rtc_io.h>
#include <esp_attr.h>
#include <sdkconfig.h>
#include <esp_random.h>
#include <esp_sleep.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <sys/time.h>

#include <cstdio>
#include <cstring>

namespace pixelhub_esp {

namespace {
// Raw bytes, so no constructor runs on boot and clobbers the retained copy.
RTC_NOINIT_ATTR uint8_t g_rtc_state[sizeof(WakeState)] __attribute__((aligned(8)));
// Wall time is "known" once set from the server; survives deep sleep.
RTC_DATA_ATTR bool g_wall_time_set = false;
bool g_wdt_on = false;
}  // namespace

uint32_t EspClock::uptime_ms() { return static_cast<uint32_t>(millis()); }

void EspClock::sleep_ms(uint32_t ms) {
  while (ms > 0) {
    const uint32_t step = ms > 1000 ? 1000 : ms;
    delay(step);
    ms -= step;
    watchdog_feed();
  }
}

int64_t EspClock::now_s() {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return static_cast<int64_t>(tv.tv_sec);
}

bool EspClock::has_wall_time() { return g_wall_time_set; }

void EspClock::set_wall_time(int64_t unix_s) {
  struct timeval tv;
  tv.tv_sec = static_cast<time_t>(unix_s);
  tv.tv_usec = 0;
  settimeofday(&tv, nullptr);
  g_wall_time_set = true;
}

uint32_t EspRandom::next_u32() { return esp_random(); }

DeviceMetrics EspMetrics::read() {
  DeviceMetrics m;
  m.free_heap = ESP.getFreeHeap();
  m.min_free_heap = ESP.getMinFreeHeap();
  m.largest_block = ESP.getMaxAllocHeap();
  m.has_psram = ESP.getPsramSize() > 0;
  m.free_psram = m.has_psram ? ESP.getFreePsram() : 0;
  if (WiFi.status() == WL_CONNECTED) {
    const int r = WiFi.RSSI();
    m.has_rssi = r < 0 && r >= -127;
    m.rssi_dbm = static_cast<int16_t>(r);
  }
  return m;
}

bool woke_from_deep_sleep() {
  return esp_reset_reason() == ESP_RST_DEEPSLEEP;
}

WakeReason boot_wake_reason() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return WakeReason::PowerOn;
    case ESP_RST_SW: return WakeReason::Reset;
    case ESP_RST_EXT: return WakeReason::Reset;
    case ESP_RST_PANIC: return WakeReason::Panic;
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return WakeReason::Watchdog;
    case ESP_RST_BROWNOUT: return WakeReason::Brownout;
    case ESP_RST_DEEPSLEEP:
      switch (esp_sleep_get_wakeup_cause()) {
        case ESP_SLEEP_WAKEUP_TIMER: return WakeReason::Timer;
        case ESP_SLEEP_WAKEUP_EXT0:
        case ESP_SLEEP_WAKEUP_EXT1: return WakeReason::Button;
        default: return WakeReason::Other;
      }
    default: return WakeReason::Other;
  }
}

uint64_t wake_button_mask() {
  if (esp_sleep_get_wakeup_cause() != ESP_SLEEP_WAKEUP_EXT1) return 0;
  return esp_sleep_get_ext1_wakeup_status();
}

void load_wake_state(WakeState& s) {
  std::memcpy(static_cast<void*>(&s), g_rtc_state, sizeof s);
  if (!s.adopt()) s.reset();
}

void save_wake_state(const WakeState& s) {
  std::memcpy(g_rtc_state, static_cast<const void*>(&s), sizeof s);
}

void device_id(char* out, size_t cap) {
  const uint64_t mac = ESP.getEfuseMac();  // byte 0 of the MAC in the low byte
  std::snprintf(out, cap, "esp32s3-%02x%02x%02x%02x%02x%02x", static_cast<unsigned>(mac & 0xFF),
                static_cast<unsigned>((mac >> 8) & 0xFF), static_cast<unsigned>((mac >> 16) & 0xFF),
                static_cast<unsigned>((mac >> 24) & 0xFF), static_cast<unsigned>((mac >> 32) & 0xFF),
                static_cast<unsigned>((mac >> 40) & 0xFF));
}

void ap_name(char* out, size_t cap) {
  const uint64_t mac = ESP.getEfuseMac();
  std::snprintf(out, cap, "PixelHub-%02X%02X", static_cast<unsigned>((mac >> 32) & 0xFF),
                static_cast<unsigned>((mac >> 40) & 0xFF));
}

void watchdog_begin(uint32_t timeout_s) {
  esp_task_wdt_init(timeout_s, true);  // panic -> reboot, reported as wake_reason "watchdog"
  esp_task_wdt_add(nullptr);
  g_wdt_on = true;
}

void watchdog_feed() {
  if (g_wdt_on) esp_task_wdt_reset();
}

void watchdog_pause() {
  if (g_wdt_on) esp_task_wdt_delete(nullptr);
  g_wdt_on = false;
}

void watchdog_resume() {
  if (!g_wdt_on) esp_task_wdt_add(nullptr);
  g_wdt_on = true;
}

void deep_sleep(uint32_t seconds, uint64_t button_mask) {
  WiFi.disconnect(true, false);
  WiFi.mode(WIFI_OFF);
  if (seconds > 0) esp_sleep_enable_timer_wakeup(static_cast<uint64_t>(seconds) * 1000000ull);
  if (button_mask != 0) {
    // Buttons are active low; keep RTC pull-ups on in sleep (whether the board
    // also has external pull-ups is not documented).
    for (int pin = 0; pin < 22; ++pin) {
      if (button_mask & (1ull << pin)) {
        rtc_gpio_pullup_en(static_cast<gpio_num_t>(pin));
        rtc_gpio_pulldown_dis(static_cast<gpio_num_t>(pin));
      }
    }
#if defined(CONFIG_IDF_TARGET_ESP32)
    // The original ESP32 has only ALL_LOW: exact for a single button.
    esp_sleep_enable_ext1_wakeup(button_mask, ESP_EXT1_WAKEUP_ALL_LOW);
#else
    esp_sleep_enable_ext1_wakeup(button_mask, ESP_EXT1_WAKEUP_ANY_LOW);
#endif
  }
  esp_deep_sleep_start();
}

}  // namespace pixelhub_esp
