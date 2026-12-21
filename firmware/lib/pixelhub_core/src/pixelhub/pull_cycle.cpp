#include "pixelhub/pull_cycle.h"

#include <cstdio>
#include <cstring>

#include "pixelhub/policy.h"
#include "pixelhub/strutil.h"

namespace pixelhub {

const char* cycle_outcome_name(CycleResult::Outcome o) {
  switch (o) {
    case CycleResult::Outcome::Ok: return "ok";
    case CycleResult::Outcome::Failed: return "failed";
    case CycleResult::Outcome::Unpaired: return "unpaired";
    case CycleResult::Outcome::ServerChanged: return "server_changed";
  }
  return "unknown";
}

namespace {
uint32_t poll_interval(const Settings& s) {
  return s.has_config ? s.config.poll_interval_s : 300u;
}
uint32_t uptime_s(Clock& c) { return c.uptime_ms() / 1000u; }
}  // namespace

template <typename F>
ApiResult PullCycle::with_retry(F&& call) {
  ApiResult r;
  for (uint32_t attempt = 0;; ++attempt) {
    r = call();
    if (!r.transient() || attempt >= kWakeRetries) return r;
    if (r.outcome == ApiOutcome::RateLimited) {
      // Honour short Retry-After within the wake; longer ones end the wake.
      const uint32_t ra = r.retry_after_s();
      if (ra > 10) return r;
      d_.clock.sleep_ms(ra * 1000u + wake_retry_delay_ms(attempt, d_.rng));
    } else {
      d_.clock.sleep_ms(wake_retry_delay_ms(attempt, d_.rng));
    }
  }
}

void PullCycle::note_response(const ApiResult& r, Settings& settings, WakeState& state,
                              bool authenticated) {
  if (r.http <= 0) return;
  if (r.outcome == ApiOutcome::RateLimited && rate_limit_s_ == 0)
    rate_limit_s_ = r.retry_after_s() ? r.retry_after_s() : poll_interval(settings);
  // Set the clock from the HTTP Date header (1 s resolution is enough, §4).
  if (r.meta.has_date) {
    const int64_t now = d_.clock.now_s();
    if (!d_.clock.has_wall_time() || now - r.meta.date_s > 2 || r.meta.date_s - now > 2)
      d_.clock.set_wall_time(r.meta.date_s);
  }
  if (r.meta.has_config_version &&
      (!settings.has_config || r.meta.config_version != settings.config.config_version))
    state.config_dirty = true;
  if (authenticated && r.http >= 200 && r.http < 400) token_guard_on_success(state.token_guard);
}

bool PullCycle::handle_unauthorized(const ApiResult& r, Settings& settings, WakeState& state) {
  if (r.outcome != ApiOutcome::TokenRevoked && r.outcome != ApiOutcome::Unauthorized) return false;
  const TokenVerdict v = token_guard_on_401(state.token_guard, r.outcome == ApiOutcome::TokenRevoked,
                                            d_.clock.now_s());
  if (v == TokenVerdict::Keep) return false;
  settings.token[0] = '\0';
  settings.paired = false;
  settings.has_config = false;
  settings.config_etag[0] = '\0';
  d_.store.save(settings);
  state.config_dirty = true;
  state.commands.clear();
  return true;
}

CycleResult PullCycle::rate_limited(const Settings& settings) {
  CycleResult out;
  out.outcome = CycleResult::Outcome::Ok;
  out.sleep_s = next_poll_sleep_s(true, rate_limit_s_, poll_interval(settings), caps_.min_refresh_interval_s);
  return out;
}

CycleResult PullCycle::fail(Settings& settings, WakeState& state, const char* code) {
  CycleResult out;
  out.outcome = CycleResult::Outcome::Failed;
  out.sleep_s = failed_wake_sleep_s(state.consecutive_failures, poll_interval(settings));
  if (state.consecutive_failures < 0xFFFFFFFFu) ++state.consecutive_failures;
  state.errors.add(uptime_s(d_.clock), code, "server unreachable");
  // After prolonged failure, one small notice over the last image.
  const int64_t now = d_.clock.now_s();
  const bool long_enough = !state.has_last_success || now - state.last_success_s >= 1800;
  if (!state.offline_notice_shown && state.consecutive_failures >= 3 && long_enough &&
      state.frame_etag[0] != '\0') {
    char text[64];
    if (state.has_rendered_at) {
      char hhmm[6];
      format_hhmm(state.rendered_at_s, settings.has_config ? settings.config.utc_offset_s : 0, hhmm);
      std::snprintf(text, sizeof text, "Server unreachable - last update %s", hhmm);
    } else {
      std::snprintf(text, sizeof text, "Server unreachable");
    }
    d_.ui.show_offline_notice(text);
    state.offline_notice_shown = true;
    // The notice is on the panel now: fetch the frame again on recovery.
    state.frame_etag[0] = '\0';
  }
  return out;
}

bool PullCycle::fetch_config(Settings& settings, WakeState& state, ApiResult& r) {
  static DeviceConfig fresh;
  char etag[sizeof settings.config_etag];
  copy_str(etag, sizeof etag, settings.has_config ? settings.config_etag : "");
  r = with_retry([&] { return d_.api.get_config(settings.token, etag, sizeof etag, fresh); });
  note_response(r, settings, state);
  if (r.outcome == ApiOutcome::Ok) {
    settings.config = fresh;
    settings.has_config = true;
    copy_str(settings.config_etag, sizeof settings.config_etag, etag);
    d_.store.save(settings);
    state.config_dirty = false;
    return true;
  }
  if (r.outcome == ApiOutcome::NotModified) {
    state.config_dirty = false;
    return true;
  }
  if (r.outcome == ApiOutcome::BadResponse) state.errors.add(uptime_s(d_.clock), "bad_config", "config rejected");
  return false;
}

void PullCycle::run_commands(Settings& settings, WakeState& state, CycleResult& out,
                             bool& skip_frame, uint32_t& hold_s) {
  if (!settings.has_config) return;
  for (uint8_t i = 0; i < settings.config.command_count; ++i) {
    const DeviceCommand& c = settings.config.commands[i];
    if (state.recent_commands.contains(c.id)) continue;  // idempotent per id
    CommandResult res = CommandResult::Unsupported;
    switch (c.kind) {
      case CommandKind::SetBrightness:
        if (!caps_.brightness_control) res = CommandResult::Unsupported;
        else if (c.value < 0) res = CommandResult::Error;
        else res = d_.display.set_brightness(static_cast<uint8_t>(c.value)) ? CommandResult::Ok
                                                                           : CommandResult::Error;
        break;
      case CommandKind::Restart:
        res = CommandResult::Ok;
        out.restart = true;
        break;
      case CommandKind::Identify:
        // E-paper: draw once, keep it for duration_s, then refetch the frame.
        d_.ui.show_identify(settings.config.name);
        state.frame_etag[0] = '\0';
        skip_frame = true;
        hold_s = c.duration_s ? c.duration_s : 10;
        res = CommandResult::Ok;
        break;
      case CommandKind::RefetchConfig: {
        ApiResult r;
        res = fetch_config(settings, state, r) ? CommandResult::Ok : CommandResult::Error;
        break;
      }
      case CommandKind::Ota:
      case CommandKind::Unknown: res = CommandResult::Unsupported; break;
    }
    state.recent_commands.add(c.id, res);
    state.commands.add(c.id, res);
  }
}

void PullCycle::post_input(Settings& settings, WakeState& state) {
  if (state.inputs.size() == 0) return;
  static InputEvent events[InputQueue::kCapacity];
  static char body[4097];
  const size_t n = state.inputs.copy_to(events, InputQueue::kCapacity);
  const size_t len = build_input(events, n, body, sizeof body);
  if (len == 0) {
    state.inputs.clear();  // cannot be encoded: drop rather than retry forever
    return;
  }
  ApiResult r = with_retry([&] { return d_.api.post_input(settings.token, body, len); });
  note_response(r, settings, state);
  if (r.outcome == ApiOutcome::Ok || r.outcome == ApiOutcome::ClientError) state.inputs.clear();
}

void make_status_report(StatusReport& s, const Capabilities& caps, const WakeState& state,
                        uint32_t up_s, const DeviceMetrics& m, WakeReason reason,
                        StatusError* errors) {
  s = StatusReport{};
  s.frame_id_shown = state.frame_etag[0] ? state.frame_id : 0;
  copy_str(s.etag_shown, sizeof s.etag_shown, state.frame_etag);
  s.firmware_version = caps.firmware_version;
  s.uptime_s = up_s;
  s.wake_reason = reason;
  s.has_boot_count = true;
  s.boot_count = state.boot_count;
  s.has_rssi = m.has_rssi;
  s.rssi_dbm = m.rssi_dbm;
  s.has_battery = false;  // no board so far can measure it; fields are sent as null
  s.free_heap_bytes = m.free_heap;
  s.has_min_free_heap = m.min_free_heap > 0;
  s.min_free_heap_bytes = m.min_free_heap;
  s.has_psram = m.has_psram;
  s.free_psram_bytes = m.free_psram;
  s.done = state.commands.items();
  s.done_count = static_cast<uint8_t>(state.commands.size());
  s.error_count = static_cast<uint8_t>(state.errors.copy_to(errors, 8));
  s.errors = errors;
}

void PullCycle::post_status(Settings& settings, WakeState& state, WakeReason reason) {
  static StatusError errors[8];
  static char body[4097];
  StatusReport s;
  make_status_report(s, caps_, state, uptime_s(d_.clock), d_.metrics.read(), reason, errors);
  const size_t len = build_status(s, body, sizeof body);
  if (len == 0) return;
  ApiResult r = with_retry([&] { return d_.api.post_status(settings.token, body, len); });
  note_response(r, settings, state);
  if (r.outcome == ApiOutcome::Ok) {
    state.commands.clear();
    state.errors.clear();
  } else {
    handle_unauthorized(r, settings, state);  // caller sees settings.paired
  }
}

CycleResult PullCycle::run(Settings& settings, WakeState& state, WakeReason reason) {
  CycleResult out;
  if (!settings.paired || !is_device_token(settings.token)) {
    out.outcome = CycleResult::Outcome::Unpaired;
    return out;
  }

  rate_limit_s_ = 0;
  // 0. Same server as at pairing? (§11) — before the token is sent anywhere.
  ServerInfo info;
  ApiResult r = with_retry([&] { return d_.api.get_info(info); });
  note_response(r, settings, state, false);
  if (rate_limit_s_) return rate_limited(settings);
  if (r.outcome != ApiOutcome::Ok) return fail(settings, state, "info_failed");
  if (std::strcmp(info.server_id, settings.server_id) != 0) {
    if (!state.server_changed_shown) {
      d_.ui.show_message("Server changed",
                         "The PixelHub server at this address is not the one this display was "
                         "paired with. Pair again: hold MENU for 5 s at power-on.");
      state.server_changed_shown = true;
      state.frame_etag[0] = '\0';
    }
    out.outcome = CycleResult::Outcome::ServerChanged;
    out.sleep_s = failed_wake_sleep_s(6, poll_interval(settings));
    return out;
  }
  state.server_changed_shown = false;

  // 1. Config when unknown or changed.
  if (!settings.has_config || state.config_dirty) {
    if (!fetch_config(settings, state, r)) {
      if (rate_limit_s_) return rate_limited(settings);
      if (handle_unauthorized(r, settings, state)) {
        out.outcome = CycleResult::Outcome::Unpaired;
        return out;
      }
      if (!settings.has_config) return fail(settings, state, "config_failed");
      // Keep the stored config and carry on.
    }
  }

  // 2. Commands.
  bool skip_frame = false;
  uint32_t hold_s = 0;
  run_commands(settings, state, out, skip_frame, hold_s);

  // 3. Input before the frame, so a press can change what is fetched next.
  post_input(settings, state);
  if (rate_limit_s_) return rate_limited(settings);

  // 4. Frame.
  uint32_t next_poll = poll_interval(settings);
  bool has_next_poll = false;
  if (!skip_frame) {
    d_.display.set_pixel_format(settings.config.pixel_format);
    const FramebufferView fb = d_.display.framebuffer();
    d_.assembler.set_target(fb, AssemblerLimits{settings.config.deflate_window_bits, false});
    const char* inm = state.frame_etag[0] ? state.frame_etag : nullptr;
    r = with_retry([&] { return d_.api.get_frame(settings.token, inm, d_.assembler, fb.width, fb.height); });
    note_response(r, settings, state);
    if (r.outcome == ApiOutcome::Ok) {
      const RefreshMode mode = choose_refresh(r.meta.refresh, d_.display.supports_partial(),
                                              settings.config.full_refresh_every, state.refresh);
      const uint32_t wait = refresh_wait_ms(state.refresh, d_.clock.now_s(), caps_.min_refresh_interval_s);
      if (wait > 0) d_.clock.sleep_ms(wait);
      if (d_.display.present(mode)) {
        record_refresh(state.refresh, mode, d_.clock.now_s());
        out.displayed = true;
        out.refresh = mode;
        if (r.meta.has_etag && is_frame_etag(r.meta.etag))
          copy_str(state.frame_etag, sizeof state.frame_etag, r.meta.etag);
        else
          state.frame_etag[0] = '\0';
        state.frame_id = r.meta.frame_id;
        state.has_rendered_at = r.meta.has_rendered_at;
        state.rendered_at_s = r.meta.rendered_at_s;
      } else {
        state.errors.add(uptime_s(d_.clock), "display_failed", "panel refresh failed");
        state.frame_etag[0] = '\0';
      }
    } else if (r.outcome == ApiOutcome::NotModified) {
      // Nothing to do: the panel keeps the image.
    } else if (r.outcome == ApiOutcome::BadResponse) {
      // The server answered but the frame failed our checks: keep the old
      // image (the framebuffer may be partly overwritten; the panel is not).
      state.errors.add(uptime_s(d_.clock), "frame_rejected", frame_error_name(r.frame_error));
    } else if (handle_unauthorized(r, settings, state)) {
      out.outcome = CycleResult::Outcome::Unpaired;
      return out;
    } else if (r.outcome == ApiOutcome::RateLimited) {
      return rate_limited(settings);
    } else {
      return fail(settings, state, "frame_failed");
    }
    if (r.meta.has_next_poll && !has_next_poll) {
      next_poll = r.meta.next_poll_s;
      has_next_poll = true;
    }
  }

  // Config changed under us (X-PixelHub-Config-Version): fetch it now.
  if (state.config_dirty) fetch_config(settings, state, r);

  // 5. Status (also reports commands_done and errors).
  post_status(settings, state, reason);
  if (!settings.paired) {
    out.outcome = CycleResult::Outcome::Unpaired;
    return out;
  }
  if (rate_limit_s_) {
    // The wake ends here anyway; sleep at least Retry-After.
    hold_s = 0;
    has_next_poll = true;
    if (next_poll < rate_limit_s_) next_poll = rate_limit_s_;
  }

  state.consecutive_failures = 0;
  state.offline_notice_shown = false;
  state.has_last_success = true;
  state.last_success_s = d_.clock.now_s();
  out.outcome = CycleResult::Outcome::Ok;
  if (hold_s > 0) {
    out.sleep_s = next_poll_sleep_s(true, hold_s, poll_interval(settings), caps_.min_refresh_interval_s);
  } else {
    out.sleep_s = next_poll_sleep_s(has_next_poll, next_poll, poll_interval(settings),
                                    caps_.min_refresh_interval_s);
  }
  return out;
}

}  // namespace pixelhub
