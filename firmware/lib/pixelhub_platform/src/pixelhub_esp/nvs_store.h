// Settings in NVS (namespace "pixelhub"). The token is stored in plain flash
// unless flash encryption is enabled (docs/firmware.md, Security).
#pragma once

#include "pixelhub/platform_api.h"

namespace pixelhub_esp {

class NvsSettingsStore : public pixelhub::SettingsStore {
 public:
  bool load(pixelhub::Settings& s) override;
  // Every field first, then the `paired` flag (§3.4 "write all, then a paired flag").
  bool save(const pixelhub::Settings& s) override;
  bool erase_all() override;
};

}  // namespace pixelhub_esp
