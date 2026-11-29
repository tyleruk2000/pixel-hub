#include "pixelhub/pairing.h"

#include <cstring>

#include "pixelhub/policy.h"
#include "pixelhub/strutil.h"

namespace pixelhub {

const char* pairing_outcome_name(PairingOutcome o) {
  switch (o) {
    case PairingOutcome::Paired: return "paired";
    case PairingOutcome::Expired: return "expired";
    case PairingOutcome::Rejected: return "rejected";
    case PairingOutcome::Collected: return "collected";
    case PairingOutcome::RateLimited: return "rate_limited";
    case PairingOutcome::Unreachable: return "unreachable";
  }
  return "unknown";
}

PairingOutcome PairingFlow::run(const Capabilities& caps, Settings& settings) {
  retry_after_s_ = 0;
  reg_ = RegisterResponse{};
  ApiResult r;
  for (uint32_t attempt = 0;; ++attempt) {
    r = api_.register_device(caps, reg_);
    if (r.outcome == ApiOutcome::Ok) break;
    if (r.outcome == ApiOutcome::RateLimited) {
      const uint32_t ra = r.retry_after_s();
      retry_after_s_ = ra == 0 ? 60 : (ra > 3600 ? 3600 : ra);
      return PairingOutcome::RateLimited;
    }
    if (!r.transient() || attempt >= kWakeRetries) return PairingOutcome::Unreachable;
    clock_.sleep_ms(wake_retry_delay_ms(attempt, rng_));
  }

  ui_.show_pairing_code(reg_.code, settings.server_name[0] ? settings.server_name : settings.server_url);

  uint32_t interval_s = reg_.poll_interval_s;
  const uint32_t start_ms = clock_.uptime_ms();
  // Deadline in seconds after start. Pending answers may shorten it but never
  // extend it, so a misbehaving server cannot keep the device awake forever.
  uint32_t deadline_s = reg_.expires_in_s;
  for (;;) {
    clock_.sleep_ms(pairing_poll_delay_ms(interval_s, rng_));
    const uint32_t elapsed_s = (clock_.uptime_ms() - start_ms) / 1000u;
    if (elapsed_s >= deadline_s) return PairingOutcome::Expired;
    PairingStatus ps;
    r = api_.poll_pairing(reg_.pairing_id, reg_.poll_secret, ps);
    switch (r.outcome) {
      case ApiOutcome::Ok:
        if (ps.kind == PairingStatus::Kind::Pending) {
          interval_s = ps.poll_interval_s;
          if (ps.expires_in_s == 0) return PairingOutcome::Expired;
          if (elapsed_s + ps.expires_in_s < deadline_s) deadline_s = elapsed_s + ps.expires_in_s;
          break;
        }
        // Approved: store token, server_id, base URL; `paired` written last.
        copy_str(settings.token, sizeof settings.token, ps.token);
        copy_str(settings.server_id, sizeof settings.server_id, ps.server_id);
        settings.has_config = false;
        settings.config_etag[0] = '\0';
        settings.paired = true;
        store_.save(settings);  // a failed save keeps the token in RAM for this boot
        return PairingOutcome::Paired;
      case ApiOutcome::Unauthorized:  // bad_secret: treat as expired
      case ApiOutcome::NotFound:      // pairing_expired
        return PairingOutcome::Expired;
      case ApiOutcome::Forbidden:
        ui_.show_message("Pairing rejected", "This display was rejected in PixelHub.");
        clock_.sleep_ms(30000);
        return PairingOutcome::Rejected;
      case ApiOutcome::Gone:
        ui_.show_message("Pairing failed",
                         "Pairing was collected by another client: remove this device in "
                         "PixelHub and pair again.");
        return PairingOutcome::Collected;
      case ApiOutcome::RateLimited: {
        const uint32_t ra = r.retry_after_s();
        clock_.sleep_ms(1000u * (ra > 60 ? 60 : ra));
        break;
      }
      default:
        break;  // network or server error: keep polling until expiry
    }
  }
}

}  // namespace pixelhub
