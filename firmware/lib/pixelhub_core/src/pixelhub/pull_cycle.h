// One pull-mode wake cycle (§5.4) for a paired device:
//   GET info (server_id check, §11) → GET config if needed → commands →
//   POST input (pending presses) → GET frame (If-None-Match) → display →
//   POST status → sleep duration.
// Never stays awake retrying: at most two in-wake retries per request, then
// the failed-wake backoff. Keeps the current image on every failure.
#pragma once

#include <cstdint>

#include "pixelhub/device_api.h"
#include "pixelhub/frame_assembler.h"
#include "pixelhub/platform_api.h"
#include "pixelhub/wake_state.h"

namespace pixelhub {

struct PullDeps {
  DeviceApi& api;
  DisplayDriver& display;
  FrameAssembler& assembler;
  Clock& clock;
  Random& rng;
  SettingsStore& store;
  LocalUi& ui;
  MetricsSource& metrics;
};

struct CycleResult {
  enum class Outcome : uint8_t {
    Ok,             // server reached (frame shown, unchanged, or refused and reported)
    Failed,         // server unreachable after retries: backoff sleep
    Unpaired,       // token erased (§3.5); go back to pairing
    ServerChanged,  // GET info reports another server_id: token not sent
  };
  Outcome outcome = Outcome::Failed;
  uint32_t sleep_s = 60;
  bool displayed = false;  // a new frame was put on the panel
  RefreshMode refresh = RefreshMode::Full;
  bool restart = false;    // a `restart` command ran; restart after this cycle
};

const char* cycle_outcome_name(CycleResult::Outcome o);

// Fill a status report (§5.5) from the wake state; `errors` needs 8 slots.
void make_status_report(StatusReport& s, const Capabilities& caps, const WakeState& state,
                        uint32_t uptime_s, const DeviceMetrics& m, WakeReason reason,
                        StatusError* errors);

class PullCycle {
 public:
  PullCycle(const PullDeps& deps, const Capabilities& caps) : d_(deps), caps_(caps) {}
  CycleResult run(Settings& settings, WakeState& state, WakeReason reason);

 private:
  template <typename F>
  ApiResult with_retry(F&& call);
  // `authenticated`: the request carried the device token (only those reset
  // the §3.5 401 counter).
  void note_response(const ApiResult& r, Settings& settings, WakeState& state,
                     bool authenticated = true);
  // Handles a 401; true if the token was erased.
  bool handle_unauthorized(const ApiResult& r, Settings& settings, WakeState& state);
  bool fetch_config(Settings& settings, WakeState& state, ApiResult& r);
  void run_commands(Settings& settings, WakeState& state, CycleResult& out, bool& skip_frame,
                    uint32_t& hold_s);
  void post_input(Settings& settings, WakeState& state);
  void post_status(Settings& settings, WakeState& state, WakeReason reason);
  CycleResult fail(Settings& settings, WakeState& state, const char* code);
  // §5.1 (N12): a 429 not resolved within the wake ends it with a sleep of
  // Retry-After (clamped); not a failed wake.
  CycleResult rate_limited(const Settings& settings);
  uint32_t rate_limit_s_ = 0;  // set by note_response on a final 429

  PullDeps d_;
  const Capabilities& caps_;
};

}  // namespace pixelhub
