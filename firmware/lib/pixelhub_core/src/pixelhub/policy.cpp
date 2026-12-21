#include "pixelhub/policy.h"

#include <cmath>

namespace pixelhub {

double uniform(Random& rng, double lo, double hi) {
  const double u = static_cast<double>(rng.next_u32()) / 4294967295.0;
  return lo + (hi - lo) * u;
}

uint32_t next_poll_sleep_s(bool has_hint, uint32_t hint_s, uint32_t poll_interval_s,
                           float min_refresh_interval_s) {
  uint32_t lo = 1;
  if (min_refresh_interval_s > 1.0f) {
    const double c = std::ceil(static_cast<double>(min_refresh_interval_s));
    lo = c > 86400.0 ? 86400u : static_cast<uint32_t>(c);
  }
  uint32_t v = has_hint ? hint_s : poll_interval_s;
  if (v < lo) v = lo;
  if (v > 86400u) v = 86400u;
  return v;
}

uint32_t wake_retry_delay_ms(uint32_t attempt, Random& rng) {
  const double base = 2000.0 * static_cast<double>(1u << (attempt > 4 ? 4 : attempt));
  return static_cast<uint32_t>(base * uniform(rng, 0.8, 1.2));
}

uint32_t failed_wake_sleep_s(uint32_t k, uint32_t poll_interval_s) {
  const uint32_t backoff = 60u << (k > 6 ? 6 : k);
  uint32_t v = poll_interval_s < backoff ? poll_interval_s : backoff;
  return v < 1 ? 1 : v;
}

uint32_t reconnect_delay_ms(uint32_t n, Random& rng) {
  const uint32_t base = n >= 6 ? 60000u : (1000u << n);  // 2^6 s > 60 s
  const uint32_t capped = base > 60000u ? 60000u : base;
  return static_cast<uint32_t>(static_cast<double>(capped) * uniform(rng, 0.5, 1.0));
}

uint32_t reconnect_delay_after_restart_ms(Random& rng) {
  return static_cast<uint32_t>(uniform(rng, 1000.0, 5000.0));
}

uint32_t pairing_poll_delay_ms(uint32_t poll_interval_s, Random& rng) {
  const uint32_t s = poll_interval_s < 1 ? 1 : (poll_interval_s > 60 ? 60 : poll_interval_s);
  return static_cast<uint32_t>(1000.0 * s * uniform(rng, 0.8, 1.2));
}

TokenVerdict token_guard_on_401(TokenGuardState& st, bool revoked_code, int64_t now_s) {
  if (revoked_code) {
    st = TokenGuardState{};
    return TokenVerdict::Erase;
  }
  if (st.count == 0) st.first_s = now_s;
  if (st.count < 255) ++st.count;
  if (st.count >= 3 && now_s - st.first_s >= 600) {
    st = TokenGuardState{};
    return TokenVerdict::Erase;
  }
  return TokenVerdict::Keep;
}

RefreshMode choose_refresh(RefreshHint hint, bool supports_partial, uint16_t full_refresh_every,
                           const RefreshState& st) {
  if (!supports_partial || hint == RefreshHint::Full || !st.panel_known) return RefreshMode::Full;
  const uint16_t every = full_refresh_every == 0 ? kDefaultFullRefreshEvery : full_refresh_every;
  if (st.partials_since_full >= every) return RefreshMode::Full;
  return RefreshMode::Partial;
}

void record_refresh(RefreshState& st, RefreshMode mode, int64_t now_s) {
  if (mode == RefreshMode::Full) st.partials_since_full = 0;
  else if (st.partials_since_full < 0xFFFF) ++st.partials_since_full;
  st.panel_known = true;
  st.last_refresh_s = now_s;
  st.has_last_refresh = true;
}

uint32_t refresh_wait_ms(const RefreshState& st, int64_t now_s, float min_refresh_interval_s) {
  if (!st.has_last_refresh || min_refresh_interval_s <= 0) return 0;
  const int64_t since = now_s - st.last_refresh_s;
  if (since < 0) return 0;  // clock moved backwards (set from server): don't wait
  const double need = static_cast<double>(min_refresh_interval_s) - static_cast<double>(since);
  if (need <= 0) return 0;
  const double ms = need * 1000.0;
  return ms > 60000.0 ? 60000u : static_cast<uint32_t>(ms);
}

}  // namespace pixelhub
