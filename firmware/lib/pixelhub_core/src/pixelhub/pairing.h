// Pairing (§3): register, show the code, poll until approved or a terminal
// answer. Blocking, with every wait through Clock::sleep_ms (watchdog-fed on
// target). The poll secret lives only in this object (RAM, §3.2).
#pragma once

#include <cstdint>

#include "pixelhub/device_api.h"
#include "pixelhub/platform_api.h"

namespace pixelhub {

enum class PairingOutcome : uint8_t {
  Paired,       // token stored (settings saved, paired flag last)
  Expired,      // code expired / bad_secret / 404: register again
  Rejected,     // 403: "Rejected" was shown for 30 s
  Collected,    // 410: someone else collected the token (§13.2); message shown
  RateLimited,  // 429 on register: wait retry_after_s()
  Unreachable,  // register failed after retries
};

const char* pairing_outcome_name(PairingOutcome o);

class PairingFlow {
 public:
  PairingFlow(DeviceApi& api, Clock& clock, Random& rng, LocalUi& ui, SettingsStore& store)
      : api_(api), clock_(clock), rng_(rng), ui_(ui), store_(store) {}

  PairingOutcome run(const Capabilities& caps, Settings& settings);
  uint32_t retry_after_s() const { return retry_after_s_; }
  const char* last_code() const { return reg_.code; }

 private:
  DeviceApi& api_;
  Clock& clock_;
  Random& rng_;
  LocalUi& ui_;
  SettingsStore& store_;
  RegisterResponse reg_;
  uint32_t retry_after_s_ = 0;
};

}  // namespace pixelhub
