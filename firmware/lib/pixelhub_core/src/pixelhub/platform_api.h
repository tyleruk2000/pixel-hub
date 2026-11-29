// Interfaces the core needs from the outside world. The ESP32 implementations
// live in lib/pixelhub_platform and src/boards/; host tests use fakes.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/framebuffer.h"
#include "pixelhub/messages.h"

namespace pixelhub {

class Clock {
 public:
  virtual ~Clock() = default;
  // Milliseconds since this boot/wake (wraps after 49 days).
  virtual uint32_t uptime_ms() = 0;
  // Blocking wait while awake (feeds the watchdog on target).
  virtual void sleep_ms(uint32_t ms) = 0;
  // Seconds on a clock that keeps running through deep sleep (the RTC). It
  // is wall time (Unix) once set_wall_time() was called, else seconds since
  // power-on.
  virtual int64_t now_s() = 0;
  virtual bool has_wall_time() = 0;
  virtual void set_wall_time(int64_t unix_s) = 0;
};

class Random {
 public:
  virtual ~Random() = default;
  virtual uint32_t next_u32() = 0;
};

// Uniform in [lo, hi].
double uniform(Random& rng, double lo, double hi);

enum class RefreshMode : uint8_t { Full, Partial };

// One per board. The framebuffer is in native orientation and format (§7.1);
// the driver owns it (it may be the panel's own memory, e.g. an RGB LCD).
class DisplayDriver {
 public:
  virtual ~DisplayDriver() = default;
  // `panel_retained`: the panel kept power and controller RAM since the last
  // present() (wake from deep sleep), so a partial refresh is possible.
  virtual bool begin(bool panel_retained) = 0;
  virtual FramebufferView framebuffer() = 0;
  // Switch the framebuffer to another advertised format (config.pixel_format).
  // Drivers with one format accept only that one.
  virtual bool set_pixel_format(PixelFormat f) { return f == framebuffer().format; }
  virtual bool supports_partial() const = 0;
  // Show the whole framebuffer.
  virtual bool present(RefreshMode mode) = 0;
  // Show a changed rectangle of the framebuffer (after a region update).
  // Drivers that cannot do better present the whole framebuffer.
  virtual bool present_rect(const Rect& r, RefreshMode mode) {
    (void)r;
    return present(mode);
  }
  // Show a small patch (native coordinates, rows of row_stride(format, r.w)
  // bytes) without touching the rest of the screen or the framebuffer. For
  // sub-byte formats r.x and r.w must be byte-aligned.
  virtual bool present_patch(const uint8_t* data, const Rect& r, RefreshMode mode) = 0;
  // Before MCU deep sleep: hibernate the panel controller.
  virtual void sleep() = 0;
  virtual bool set_brightness(uint8_t) { return false; }
};

// Persistent settings (NVS on target). Small and rarely written.
struct Settings {
  char server_url[129] = {0};  // "http://host:port", no trailing slash
  char token[49] = {0};
  char server_id[21] = {0};
  char server_name[65] = {0};
  bool paired = false;
  char config_etag[24] = {0};
  bool has_config = false;
  DeviceConfig config;
};

class SettingsStore {
 public:
  virtual ~SettingsStore() = default;
  virtual bool load(Settings& s) = 0;
  // Writes everything else first and the `paired` flag last (§3.4).
  virtual bool save(const Settings& s) = 0;
  virtual bool erase_all() = 0;
};

// Runtime numbers for status reports.
struct DeviceMetrics {
  uint32_t free_heap = 0;
  uint32_t min_free_heap = 0;
  uint32_t largest_block = 0;
  bool has_psram = false;
  uint32_t free_psram = 0;
  bool has_rssi = false;
  int16_t rssi_dbm = 0;
};

class MetricsSource {
 public:
  virtual ~MetricsSource() = default;
  virtual DeviceMetrics read() = 0;
};

// The device's own screens (provisioning, pairing, status), drawn locally.
class LocalUi {
 public:
  virtual ~LocalUi() = default;
  virtual void show_provisioning(const char* ap_name, const char* ap_ip) = 0;
  virtual void show_pairing_code(const char* code, const char* server) = 0;
  virtual void show_message(const char* title, const char* detail) = 0;
  // Small unobtrusive notice over the current image.
  virtual void show_offline_notice(const char* text) = 0;
  virtual void show_identify(const char* name) = 0;
};

}  // namespace pixelhub
