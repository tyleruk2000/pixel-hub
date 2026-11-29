// Timing and decision rules from the spec as pure functions:
//  §5.3 next-poll clamp, §5.4 in-wake retry and failed-wake sleep, §6.9
//  reconnect backoff, §3.5 token-erase rule, §5.2 e-paper refresh choice.
#pragma once

#include <cstdint>

#include "pixelhub/http_meta.h"
#include "pixelhub/platform_api.h"

namespace pixelhub {

// §5.3: clamp the server's X-PixelHub-Next-Poll to
// [max(1, min_refresh_interval_s), 86400]; poll_interval_s if missing.
uint32_t next_poll_sleep_s(bool has_hint, uint32_t hint_s, uint32_t poll_interval_s,
                           float min_refresh_interval_s);

// §5.4: delay before in-wake retry `attempt` (0 → 2 s, 1 → 4 s), ±20 %.
uint32_t wake_retry_delay_ms(uint32_t attempt, Random& rng);
constexpr uint32_t kWakeRetries = 2;

// §5.4: after `k` consecutive failed wakes (0 for the first), sleep
// min(poll_interval_s, 60 s × 2^min(k, 6)), never below 1 s.
uint32_t failed_wake_sleep_s(uint32_t k, uint32_t poll_interval_s);

// §6.9: delay before reconnect attempt n (n = consecutive failures from 0):
// min(60 s, 1 s × 2^n) × U(0.5, 1.0).
uint32_t reconnect_delay_ms(uint32_t n, Random& rng);
// §6.7 1001: first delay U(1 s, 5 s).
uint32_t reconnect_delay_after_restart_ms(Random& rng);
// §3.4: pairing poll interval ± 20 %.
uint32_t pairing_poll_delay_ms(uint32_t poll_interval_s, Random& rng);

// §3.5 token guard: a 401 with code token_revoked/token_unknown erases the
// token at once; a 401 without a parseable body only after 3 consecutive
// occurrences spanning at least 10 minutes. Everything else keeps it.
struct TokenGuardState {
  uint8_t count = 0;
  int64_t first_s = 0;
};
enum class TokenVerdict : uint8_t { Keep, Erase };
TokenVerdict token_guard_on_401(TokenGuardState& st, bool revoked_code, int64_t now_s);
inline void token_guard_on_success(TokenGuardState& st) { st = TokenGuardState{}; }

// §5.2 e-paper refresh choice. The server's `full` is obeyed; otherwise the
// device forces full on its own ghosting counter and when panel state is
// unknown (first frame after power-on or panel power loss).
struct RefreshState {
  uint16_t partials_since_full = 0;
  bool panel_known = false;
  int64_t last_refresh_s = 0;
  bool has_last_refresh = false;
};
constexpr uint16_t kDefaultFullRefreshEvery = 20;  // catalogue: to be tuned on hardware
RefreshMode choose_refresh(RefreshHint hint, bool supports_partial, uint16_t full_refresh_every,
                           const RefreshState& st);
void record_refresh(RefreshState& st, RefreshMode mode, int64_t now_s);
// Milliseconds to wait so two refreshes are at least min_refresh_interval_s
// apart (capped at 60 s; 0 when no wait is needed).
uint32_t refresh_wait_ms(const RefreshState& st, int64_t now_s, float min_refresh_interval_s);

}  // namespace pixelhub
