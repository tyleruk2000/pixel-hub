#include "app.h"

#include <Arduino.h>

#include <cstring>

#include "board.h"
#include "pixelhub/device_api.h"
#include "pixelhub/frame_assembler.h"
#include "pixelhub/pairing.h"
#include "pixelhub/policy.h"
#include "pixelhub/pull_cycle.h"
#include "pixelhub/screens.h"
#include "pixelhub/strutil.h"
#include "pixelhub/wake_state.h"
#include "pixelhub_esp/http_transport.h"
#include "pixelhub_esp/network.h"
#include "pixelhub_esp/nvs_store.h"
#include "pixelhub_esp/system.h"

#ifndef PIXELHUB_FIRMWARE_VERSION
#error "PIXELHUB_FIRMWARE_VERSION must be set in platformio.ini"
#endif

namespace app {

using namespace pixelhub;
using namespace pixelhub_esp;

namespace {

constexpr uint32_t kWatchdogS = 120;
constexpr uint32_t kWifiTimeoutMs = 15000;
constexpr uint32_t kPortalTimeoutS = 300;     // then sleep: never drain a battery in AP mode
constexpr uint32_t kHoldMs = 5000;            // factory reset / portal hold
constexpr uint32_t kIdleSleepS = 6 * 3600;    // when waiting for a button (portal timed out, pairing paused)
constexpr uint8_t kMaxPairingExpiries = 3;
constexpr uint8_t kWifiFailuresForPortal = 5;

// Everything static: no allocation after boot apart from library internals.
EspClock g_clock;
EspRandom g_rng;
EspMetrics g_metrics;
NvsSettingsStore g_store;
ArduinoHttpTransport g_http;
DeviceApi g_api(g_http);
PayloadDecoder g_decoder;
FrameAssembler g_assembler(g_decoder);
uint8_t g_patch[4096];
Settings g_settings;
WakeState g_state;
Capabilities g_caps;
char g_ap_name[24];

Screens& screens() {
  static Screens s(board::display(), g_patch, sizeof g_patch);
  return s;
}

uint32_t poll_interval() { return g_settings.has_config ? g_settings.config.poll_interval_s : 300u; }

[[noreturn]] void sleep_for(uint32_t seconds) {
  Serial.printf("[pixelhub] deep sleep %u s\n", static_cast<unsigned>(seconds));
  Serial.flush();
  g_http.end();
  board::display().sleep();
  save_wake_state(g_state);
  board::before_deep_sleep();
  deep_sleep(seconds, board::wake_gpio_mask());
}

[[noreturn]] void restart() {
  g_http.end();
  board::display().sleep();
  save_wake_state(g_state);
  ESP.restart();
  for (;;) {
  }
}

// Full-screen local screen: the frame is no longer on the panel.
void local_screen_shown() { g_state.frame_etag[0] = '\0'; }

bool held_for(Button b, uint32_t ms) {
  const uint32_t start = millis();
  while (board::is_pressed(b)) {
    if (millis() - start >= ms) return true;
    delay(20);
    watchdog_feed();
  }
  return false;
}

void fill_caps() {
  g_caps = Capabilities{};
  device_id(g_caps.id, sizeof g_caps.id);
  g_caps.firmware_version = PIXELHUB_FIRMWARE_VERSION;
  board::fill_capabilities(g_caps);
  const DeviceMetrics m = g_metrics.read();
  g_caps.heap_bytes = m.free_heap;
  g_caps.psram_bytes = m.free_psram;
  g_caps.largest_block_bytes = m.largest_block;
}

void queue_wake_buttons(WakeReason reason) {
  if (reason != WakeReason::Button) return;
  Button pressed[8];
  const size_t n = board::buttons_in_mask(wake_button_mask(), pressed, 8);
  for (size_t i = 0; i < n; ++i) {
    InputEvent e;
    e.kind = InputKind::Button;
    e.button = pressed[i];
    e.action = ButtonAction::Press;
    e.t_ms = millis();
    g_state.inputs.push(e);
  }
}

[[noreturn]] void factory_reset() {
  screens().show_message("Factory reset", "Erasing Wi-Fi, server and pairing. Release the button.");
  if (g_settings.paired && g_settings.server_url[0] && wifi_connect(kWifiTimeoutMs) &&
      g_http.set_base_url(g_settings.server_url)) {
    g_api.post_unpair(g_settings.token);  // best effort; the token is erased whatever the result
  }
  g_store.erase_all();
  wifi_forget();
  g_state.reset();
  g_state.refresh.panel_known = true;  // the message is on the panel
  restart();
}

// Soft-AP portal. Returns once Wi-Fi works; otherwise sleeps.
void provision() {
  screens().show_provisioning(g_ap_name, "192.168.4.1");
  local_screen_shown();
  char url[129];
  copy_str(url, sizeof url, g_settings.server_url);
  if (!run_portal(g_ap_name, kPortalTimeoutS, url, sizeof url)) {
    screens().show_message("Wi-Fi not set up",
                           "Press MENU to wake the display and open the setup network again.");
    sleep_for(kIdleSleepS);
  }
  g_state.wifi_failures = 0;
  char norm[129];
  if (url[0] != '\0' && normalise_base_url(url, norm, sizeof norm) &&
      std::strcmp(norm, g_settings.server_url) != 0) {
    copy_str(g_settings.server_url, sizeof g_settings.server_url, norm);
    g_store.save(g_settings);
  }
}

void join_wifi(bool force_portal) {
  if (force_portal || !wifi_has_credentials()) {
    provision();
    return;
  }
  if (wifi_connect(kWifiTimeoutMs)) {
    g_state.wifi_failures = 0;
    return;
  }
  if (g_state.wifi_failures < 255) ++g_state.wifi_failures;
  if (g_state.wifi_failures >= kWifiFailuresForPortal) {
    provision();
    return;
  }
  // Keep the image, retry later (§5.4 backoff, no panel refresh).
  sleep_for(failed_wake_sleep_s(g_state.wifi_failures - 1u, poll_interval()));
}

// Pick a server: the stored URL, else mDNS (§11). Paired devices only accept
// a discovered server with their own server_id.
bool resolve_server(bool rediscover) {
  if (g_settings.server_url[0] != '\0' && !rediscover) return g_http.set_base_url(g_settings.server_url);
  DiscoveredServer found[4];
  const size_t n = discover_servers(found, 4);
  for (size_t i = 0; i < n; ++i) {
    if (!found[i].v1) continue;
    if (g_settings.paired && std::strcmp(found[i].server_id, g_settings.server_id) != 0) continue;
    if (!g_http.set_base_url(found[i].url)) continue;
    copy_str(g_settings.server_url, sizeof g_settings.server_url, g_http.base_url());
    g_store.save(g_settings);
    g_state.searching_shown = false;
    return true;
  }
  return g_settings.server_url[0] != '\0' && g_http.set_base_url(g_settings.server_url);
}

// Not paired: register and show the code until approved (§3).
void pair_until_done() {
  PairingFlow flow(g_api, g_clock, g_rng, screens(), g_store);
  for (;;) {
    ServerInfo info;
    const ApiResult r = g_api.get_info(info);
    if (r.outcome != ApiOutcome::Ok || !info.speaks_v1) {
      if (!g_state.searching_shown) {
        screens().show_message("Searching for PixelHub",
                               "No PixelHub server answered. Check that it runs on this network, or "
                               "hold EXIT for 5 s at power-on to enter its address.");
        local_screen_shown();
        g_state.searching_shown = true;
      }
      if (g_state.consecutive_failures < 0xFFFFFFFFu) ++g_state.consecutive_failures;
      sleep_for(failed_wake_sleep_s(g_state.consecutive_failures - 1, 3600));
    }
    g_state.consecutive_failures = 0;
    g_state.searching_shown = false;
    copy_str(g_settings.server_name, sizeof g_settings.server_name, info.name);
    if (!info.pairing_open) {
      screens().show_message("Pairing is closed", "Open pairing in PixelHub > Devices.");
      local_screen_shown();
      sleep_for(failed_wake_sleep_s(3, 3600));
    }
    const PairingOutcome o = flow.run(g_caps, g_settings);
    local_screen_shown();
    Serial.printf("[pixelhub] pairing: %s\n", pairing_outcome_name(o));
    switch (o) {
      case PairingOutcome::Paired:
        g_state.pairing_expiries = 0;
        g_state.config_dirty = true;
        return;
      case PairingOutcome::Expired:
        if (++g_state.pairing_expiries >= kMaxPairingExpiries) {
          g_state.pairing_expiries = 0;
          screens().show_message("Pairing paused", "Press MENU to show a new pairing code.");
          sleep_for(kIdleSleepS);
        }
        break;  // register again with a new code
      case PairingOutcome::Rejected:
        g_clock.sleep_ms(reconnect_delay_ms(3, g_rng));
        break;
      case PairingOutcome::Collected:
        g_clock.sleep_ms(60000);  // leave the message readable, then a new code
        break;
      case PairingOutcome::RateLimited:
        sleep_for(flow.retry_after_s());
      case PairingOutcome::Unreachable:
        sleep_for(failed_wake_sleep_s(0, 3600));
    }
  }
}

}  // namespace

void run() {
  Serial.begin(115200);
  watchdog_begin(kWatchdogS);
  WakeReason reason = boot_wake_reason();
  const bool from_deep_sleep = woke_from_deep_sleep();
  load_wake_state(g_state);
  ++g_state.boot_count;
  // Panel RAM is only trustworthy after a deep-sleep wake with power kept.
  if (!from_deep_sleep || !board::panel_kept_power_in_sleep()) g_state.refresh.panel_known = false;
  Serial.printf("[pixelhub] %s %s boot %u wake %s\n", board::kModel, PIXELHUB_FIRMWARE_VERSION,
                static_cast<unsigned>(g_state.boot_count), wake_reason_name(reason));

  board::init_inputs();
  g_store.load(g_settings);
  board::display().begin(g_state.refresh.panel_known);
  screens().set_orientation(g_settings.has_config ? g_settings.config.orientation : 0);
  ap_name(g_ap_name, sizeof g_ap_name);
  fill_caps();
  queue_wake_buttons(reason);

  if (board::is_pressed(board::kFactoryResetButton) && held_for(board::kFactoryResetButton, kHoldMs))
    factory_reset();
  const bool force_portal =
      board::is_pressed(board::kPortalButton) && held_for(board::kPortalButton, kHoldMs);

  join_wifi(force_portal);
  if (!resolve_server(false)) {
    if (!g_state.searching_shown) {
      screens().show_message("Searching for PixelHub",
                             "No server found with mDNS. Hold EXIT for 5 s at power-on to enter "
                             "its address (http://host:port).");
      local_screen_shown();
      g_state.searching_shown = true;
    }
    if (g_state.consecutive_failures < 0xFFFFFFFFu) ++g_state.consecutive_failures;
    sleep_for(failed_wake_sleep_s(g_state.consecutive_failures - 1, 3600));
  }

  PullCycle cycle(PullDeps{g_api, board::display(), g_assembler, g_clock, g_rng, g_store, screens(),
                           g_metrics},
                  g_caps);
  for (;;) {
    if (!g_settings.paired) pair_until_done();
    screens().set_orientation(g_settings.has_config ? g_settings.config.orientation : 0);
    const CycleResult r = cycle.run(g_settings, g_state, reason);
    Serial.printf("[pixelhub] cycle %s displayed %d sleep %u s\n", cycle_outcome_name(r.outcome),
                  r.displayed ? 1 : 0, static_cast<unsigned>(r.sleep_s));
    if (r.outcome == CycleResult::Outcome::Unpaired) continue;  // pair again now
    if (r.outcome == CycleResult::Outcome::Failed && g_state.consecutive_failures >= 2) {
      // The server may have a new address (DHCP): look for our server_id.
      resolve_server(true);
    }
    if (r.restart) restart();
    if (g_settings.has_config && g_settings.config.sleep_policy != SleepPolicy::DeepSleep) {
      // `awake` (and, for now, `light_sleep`): stay connected and poll.
      save_wake_state(g_state);
      g_clock.sleep_ms(r.sleep_s * 1000u);
      reason = WakeReason::Timer;
      continue;
    }
    sleep_for(r.sleep_s);
  }
}

}  // namespace app
