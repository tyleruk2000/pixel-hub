#include "app.h"

#include <Arduino.h>

#include <cstdio>
#include <cstring>

#include "board.h"
#include "pixelhub/device_api.h"
#include "pixelhub/frame_assembler.h"
#include "pixelhub/gesture.h"
#include "pixelhub/pairing.h"
#include "pixelhub/policy.h"
#include "pixelhub/pull_cycle.h"
#include "pixelhub/push_session.h"
#include "pixelhub/screens.h"
#include "pixelhub/strutil.h"
#include "pixelhub/wake_state.h"
#include "pixelhub_esp/http_transport.h"
#include "pixelhub_esp/network.h"
#include "pixelhub_esp/nvs_store.h"
#include "pixelhub_esp/system.h"
#if PIXELHUB_HAS_PUSH
#include "pixelhub_esp/ws_transport.h"
#endif

#ifndef PIXELHUB_FIRMWARE_VERSION
#error "PIXELHUB_FIRMWARE_VERSION must be set in platformio.ini"
#endif

namespace app {

using namespace pixelhub;
using namespace pixelhub_esp;

namespace {

constexpr uint32_t kWatchdogS = 120;
constexpr uint32_t kWifiTimeoutMs = 15000;
constexpr uint32_t kPortalTimeoutS = 300;   // then sleep: never drain a battery in AP mode
constexpr uint32_t kIdleSleepS = 6 * 3600;  // waiting for a button (portal timed out, pairing paused)
constexpr uint8_t kMaxPairingExpiries = 3;
constexpr uint8_t kWifiFailuresForPortal = 5;

// Everything static: no allocation after boot apart from library internals
// (and, on the LCD board, LovyanGFX's one PSRAM framebuffer).
EspClock g_clock;
EspRandom g_rng;
EspMetrics g_metrics;
NvsSettingsStore g_store;
ArduinoHttpTransport g_http;
DeviceApi g_api(g_http);
PayloadDecoder g_decoder;
FrameAssembler g_assembler(g_decoder);
// Patch buffer for the offline notice (board-sized: ~500 × 24 px in its format).
#ifndef PIXELHUB_PATCH_BYTES
#define PIXELHUB_PATCH_BYTES 4096
#endif
uint8_t g_patch[PIXELHUB_PATCH_BYTES];
Settings g_settings;
WakeState g_state;
Capabilities g_caps;
char g_ap_name[24];
GestureRecognizer g_gestures;

Screens& screens() {
  static Screens s(board::display(), g_patch, sizeof g_patch);
  return s;
}

uint32_t poll_interval() { return g_settings.has_config ? g_settings.config.poll_interval_s : 300u; }
bool has_push() {
#if !PIXELHUB_HAS_PUSH
  return false;
#endif
  for (uint8_t i = 0; i < g_caps.mode_count; ++i)
    if (g_caps.modes[i] == TransportMode::Push) return true;
  return false;
}

[[noreturn]] void restart() {
  g_http.end();
  board::display().sleep();
  save_wake_state(g_state);
  ESP.restart();
  for (;;) {
  }
}

[[noreturn]] void sleep_for(uint32_t seconds) {
  Serial.printf("[pixelhub] sleep %u s\n", static_cast<unsigned>(seconds));
  Serial.flush();
  g_http.end();
  if (!g_caps.deep_sleep) {
    // Always-powered boards: wait awake (screen stays as it is), then start over.
    save_wake_state(g_state);
    g_clock.sleep_ms(seconds * 1000u);
    restart();
  }
  board::display().sleep();
  save_wake_state(g_state);
  board::before_deep_sleep();
  deep_sleep(seconds, board::wake_gpio_mask());
}

// Full-screen local screen: the frame is no longer on the panel.
void local_screen_shown() { g_state.frame_etag[0] = '\0'; }

uint8_t configured_brightness() {
  return (g_settings.has_config && g_settings.config.brightness >= 0)
             ? static_cast<uint8_t>(g_settings.config.brightness)
             : 100;
}

void apply_brightness() {
  if (g_caps.brightness_control) board::display().set_brightness(configured_brightness());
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

// Touch -> gestures. Returns the number of events written.
size_t poll_gestures(InputEvent* out, size_t cap) {
  bool down;
  uint16_t x, y;
  if (!board::read_touch(down, x, y)) return 0;
  GestureConfig gc;
  gc.raw_touch = g_settings.has_config && g_settings.config.raw_touch;
  g_gestures.set_config(gc);
  return g_gestures.update(millis(), down, x, y, out, cap);
}

[[noreturn]] void factory_reset() {
  screens().show_message("Factory reset", "Erasing Wi-Fi, server and pairing.");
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
                           g_caps.deep_sleep
                               ? "Press MENU to wake the display and open the setup network again."
                               : "The setup network opens again in a few minutes.");
    sleep_for(g_caps.deep_sleep ? kIdleSleepS : 120);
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

void show_searching() {
  if (g_state.searching_shown) return;
  screens().show_message("Searching for PixelHub",
                         "No PixelHub server answered. Check that it runs on this network, or open "
                         "the setup network to enter its address (see the PixelHub docs).");
  local_screen_shown();
  g_state.searching_shown = true;
}

// Not paired: register and show the code until approved (§3).
void pair_until_done() {
  PairingFlow flow(g_api, g_clock, g_rng, screens(), g_store);
  for (;;) {
    ServerInfo info;
    const ApiResult r = g_api.get_info(info);
    if (r.outcome != ApiOutcome::Ok || !info.speaks_v1) {
      show_searching();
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
        // §3.4: battery devices SHOULD pause after 3 expired codes.
        if (g_caps.deep_sleep && ++g_state.pairing_expiries >= kMaxPairingExpiries) {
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

// Awake wait (always-powered boards in pull mode, or sleep.policy awake):
// keeps polling touch; ends early when there is input to send.
void awake_wait(uint32_t seconds) {
  const uint32_t start = millis();
  InputEvent ev[8];
  while (millis() - start < seconds * 1000u) {
    const size_t n = poll_gestures(ev, 8);
    for (size_t i = 0; i < n; ++i) g_state.inputs.push(ev[i]);
    if (g_state.inputs.size() > 0) return;
    g_clock.sleep_ms(20);
  }
}

// ---- Push (§6) ----------------------------------------------------------------------
#if PIXELHUB_HAS_PUSH

enum class PushExit : uint8_t { Unpaired, SwitchToPull };

#ifndef PIXELHUB_DEFLATE_WINDOW_BITS
#define PIXELHUB_DEFLATE_WINDOW_BITS 15
#endif
// Deflate dictionary for region updates that are not whole rows; must match
// capabilities.transport.deflate_window_bits.
uint8_t g_window[1u << PIXELHUB_DEFLATE_WINDOW_BITS];
EspWsClient g_ws;

void erase_token() {
  g_settings.token[0] = '\0';
  g_settings.paired = false;
  g_settings.has_config = false;
  g_settings.config_etag[0] = '\0';
  g_store.save(g_settings);
}

void maybe_set_clock(const ApiResult& r) {
  if (r.meta.has_date) g_clock.set_wall_time(r.meta.date_s);
}

// GET config: learn the mode, and the real reason for a refused handshake
// (§6.1: a failed upgrade must be followed by one GET config).
enum class ConfigCheck : uint8_t { Ok, Revoked, Pull, Unreachable };
ConfigCheck check_config() {
  static DeviceConfig fresh;
  char etag[sizeof g_settings.config_etag];
  copy_str(etag, sizeof etag, g_settings.has_config ? g_settings.config_etag : "");
  const ApiResult r = g_api.get_config(g_settings.token, etag, sizeof etag, fresh);
  maybe_set_clock(r);
  if (r.outcome == ApiOutcome::TokenRevoked) return ConfigCheck::Revoked;
  if (r.outcome == ApiOutcome::Ok) {
    g_settings.config = fresh;
    g_settings.has_config = true;
    copy_str(g_settings.config_etag, sizeof g_settings.config_etag, etag);
    g_store.save(g_settings);
  } else if (r.outcome != ApiOutcome::NotModified) {
    return ConfigCheck::Unreachable;
  }
  return g_settings.config.mode == TransportMode::Pull ? ConfigCheck::Pull : ConfigCheck::Ok;
}

PushExit run_push() {
  static PushSession session(g_ws, g_assembler, board::display(), screens(), g_clock, g_rng,
                             g_metrics, g_caps, g_settings, g_state);
  g_ws.attach(&session);
  g_decoder.set_window_buffer(g_window, sizeof g_window);
  uint32_t next_attempt = 0;
  bool need_config = !g_settings.has_config;
  bool dimmed = false;
  uint32_t frames_at_dim = 0;
  InputEvent ev[8];
  for (;;) {
    watchdog_feed();
    const uint32_t now = millis();

    if (!g_ws.active() && static_cast<int32_t>(now - next_attempt) >= 0) {
      // Before every connection: same server? (§11, N9 resolution)
      ServerInfo info;
      const ApiResult ir = g_api.get_info(info);
      maybe_set_clock(ir);
      bool ok = ir.outcome == ApiOutcome::Ok;
      if (ok && std::strcmp(info.server_id, g_settings.server_id) != 0) {
        if (!g_state.server_changed_shown) {
          screens().show_message("Server changed",
                                 "The PixelHub server at this address is not the one this display "
                                 "was paired with. Factory reset and pair again.");
          g_state.server_changed_shown = true;
        }
        ok = false;
      }
      if (ok && need_config) {
        const ConfigCheck c = check_config();
        if (c == ConfigCheck::Revoked) {
          erase_token();
          return PushExit::Unpaired;
        }
        if (c == ConfigCheck::Pull) return PushExit::SwitchToPull;
        ok = c == ConfigCheck::Ok;
        if (ok) {
          need_config = false;
          apply_brightness();
        }
      }
      g_ws.lock();
      if (ok && g_ws.start(g_http.base_url(), g_settings.token)) {
        Serial.println("[pixelhub] ws connecting");
      } else {
        session.on_handshake_failed(0, now);  // schedules the backoff
        next_attempt = now + session.reconnect_delay_ms();
      }
      g_ws.unlock();
    }

    const EspWsClient::Event e = g_ws.poll();
    if (e.kind == EspWsClient::Event::Kind::Closed) {
      g_ws.lock();
      PushAction a = e.was_open ? session.on_close(e.close_code, now)
                                : session.on_handshake_failed(400, now);  // status unknown (N14)
      g_ws.unlock();
      Serial.printf("[pixelhub] ws closed %u (open %d)\n", e.close_code, e.was_open ? 1 : 0);
      if (a == PushAction::CheckConfig) {
        const ConfigCheck c = check_config();
        if (c == ConfigCheck::Revoked) a = PushAction::EraseToken;
        else if (c == ConfigCheck::Pull) a = PushAction::SwitchToPull;
        else a = PushAction::Reconnect;
      }
      switch (a) {
        case PushAction::EraseToken:
          erase_token();
          return PushExit::Unpaired;
        case PushAction::SwitchToPull:
          g_settings.config.mode = TransportMode::Pull;
          return PushExit::SwitchToPull;
        case PushAction::Restart: restart();
        default: next_attempt = now + session.reconnect_delay_ms(); break;
      }
    }

    // Touch -> input events (sent now, or queued until the next welcome).
    const size_t n = poll_gestures(ev, 8);
    g_ws.lock();
    if (n > 0) session.send_input(ev, n);
    const PushAction t = session.tick(now);
    // Never show a stale image as live: mark it after 15 s offline.
    if (session.take_stale_notice(now)) {
      char text[64];
      if (session.has_last_frame_time()) {
        char hhmm[6];
        format_hhmm(session.last_frame_time_s(), g_settings.has_config ? g_settings.config.utc_offset_s : 0,
                    hhmm);
        std::snprintf(text, sizeof text, "Offline - last update %s", hhmm);
      } else {
        std::snprintf(text, sizeof text, "Offline");
      }
      screens().show_offline_notice(text);
      if (g_caps.brightness_control) {
        const uint8_t b = configured_brightness();
        board::display().set_brightness(b > 30 ? b / 3 : b);
      }
      dimmed = true;
      frames_at_dim = session.frames_shown();
    }
    if (dimmed && session.frames_shown() != frames_at_dim) {  // live again
      apply_brightness();
      dimmed = false;
    }
    g_ws.unlock();
    if (t == PushAction::Reconnect) {
      g_ws.stop();
      next_attempt = now + session.reconnect_delay_ms();
    }
    delay(10);
  }
}
#endif  // PIXELHUB_HAS_PUSH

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
  if (!board::display().begin(g_state.refresh.panel_known)) {
    // The bus or framebuffer may not exist. Even display().sleep() is unsafe.
    g_state.refresh.panel_known = false;
    g_state.frame_etag[0] = '\0';
    if (g_state.consecutive_failures < 0xFFFFFFFFu) ++g_state.consecutive_failures;
    const uint32_t wait_s = failed_wake_sleep_s(g_state.consecutive_failures - 1, 300);
    Serial.printf("[pixelhub] display initialization failed, retry in %u s\n",
                  static_cast<unsigned>(wait_s));
    save_wake_state(g_state);
    g_clock.sleep_ms(wait_s * 1000u);
    ESP.restart();
    for (;;) {
      delay(1000);
    }
  }
  screens().set_orientation(g_settings.has_config ? g_settings.config.orientation : 0);
  ap_name(g_ap_name, sizeof g_ap_name);
  fill_caps();
  screens().set_led_style(g_caps.technology == Technology::LedMatrix ||
                          g_caps.technology == Technology::Oled ||
                          g_caps.technology == Technology::Amoled);
  apply_brightness();
  queue_wake_buttons(reason);

  const board::BootRequest req = board::boot_request();
  if (req == board::BootRequest::FactoryReset) factory_reset();
  join_wifi(req == board::BootRequest::Portal);
  if (!resolve_server(false)) {
    show_searching();
    if (g_state.consecutive_failures < 0xFFFFFFFFu) ++g_state.consecutive_failures;
    sleep_for(failed_wake_sleep_s(g_state.consecutive_failures - 1, 3600));
  }

  // Optional v1 extension. No traffic on periodic e-paper wakes. The normal
  // config/stream path remains responsible for auth errors and older servers.
  if (g_settings.paired && reason != WakeReason::Timer && reason != WakeReason::Button &&
      reason != WakeReason::Touch &&
      g_api.announce_capabilities(g_settings.server_id, g_settings.token, g_caps)) {
    g_state.config_dirty = true;
    g_settings.has_config = false;
    g_settings.config_etag[0] = '\0';
  }

  PullCycle cycle(PullDeps{g_api, board::display(), g_assembler, g_clock, g_rng, g_store, screens(),
                           g_metrics},
                  g_caps);
  for (;;) {
    if (!g_settings.paired) pair_until_done();
    screens().set_orientation(g_settings.has_config ? g_settings.config.orientation : 0);
#if PIXELHUB_HAS_PUSH
    if (has_push() && (!g_settings.has_config || g_settings.config.mode == TransportMode::Push)) {
      const PushExit x = run_push();
      Serial.printf("[pixelhub] push ended: %s\n", x == PushExit::Unpaired ? "unpaired" : "pull");
      continue;
    }
#endif
    const CycleResult r = cycle.run(g_settings, g_state, reason);
    Serial.printf("[pixelhub] cycle %s displayed %d sleep %u s\n", cycle_outcome_name(r.outcome),
                  r.displayed ? 1 : 0, static_cast<unsigned>(r.sleep_s));
    if (r.outcome == CycleResult::Outcome::Unpaired) continue;  // pair again now
    if (r.outcome == CycleResult::Outcome::Failed && g_state.consecutive_failures >= 2) {
      // The server may have a new address (DHCP): look for our server_id.
      resolve_server(true);
    }
    if (r.restart) restart();
    apply_brightness();
    if (!g_caps.deep_sleep || (g_settings.has_config && g_settings.config.sleep_policy != SleepPolicy::DeepSleep)) {
      // Stay connected and poll (always-powered boards; `awake`; for now also `light_sleep`).
      save_wake_state(g_state);
      awake_wait(r.sleep_s);
      reason = g_state.inputs.size() > 0 ? WakeReason::Touch : WakeReason::Timer;
      continue;
    }
    sleep_for(r.sleep_s);
  }
}

}  // namespace app
