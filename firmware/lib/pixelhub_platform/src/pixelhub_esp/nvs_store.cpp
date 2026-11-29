#include "pixelhub_esp/nvs_store.h"

#include <Preferences.h>

#include <type_traits>

#include "pixelhub/strutil.h"

namespace pixelhub_esp {

using namespace pixelhub;

namespace {
constexpr const char* kNs = "pixelhub";
constexpr uint32_t kConfigBlobVersion = 1;  // bump when DeviceConfig changes layout
static_assert(std::is_trivially_copyable<DeviceConfig>::value, "DeviceConfig is stored as a blob");

void get_str(Preferences& p, const char* key, char* out, size_t cap) {
  out[0] = '\0';
  if (p.isKey(key)) p.getString(key, out, cap);
  out[cap - 1] = '\0';
}
}  // namespace

bool NvsSettingsStore::load(Settings& s) {
  s = Settings{};
  Preferences p;
  if (!p.begin(kNs, true)) return false;  // namespace absent: first boot
  get_str(p, "url", s.server_url, sizeof s.server_url);
  get_str(p, "token", s.token, sizeof s.token);
  get_str(p, "srv_id", s.server_id, sizeof s.server_id);
  get_str(p, "srv_name", s.server_name, sizeof s.server_name);
  get_str(p, "cfg_etag", s.config_etag, sizeof s.config_etag);
  if (p.getUInt("cfg_ver", 0) == kConfigBlobVersion &&
      p.getBytesLength("cfg") == sizeof(DeviceConfig)) {
    p.getBytes("cfg", &s.config, sizeof(DeviceConfig));
    s.config.name[sizeof s.config.name - 1] = '\0';
    s.has_config = s.config.config_version != 0;
  }
  s.paired = p.getBool("paired", false);
  p.end();
  // Never trust stored values blindly (flash can be read and written).
  if (!is_device_token(s.token) || !is_server_id(s.server_id)) s.paired = false;
  if (!is_printable_ascii(s.server_url, 0, 128)) s.server_url[0] = '\0';
  return true;
}

bool NvsSettingsStore::save(const Settings& s) {
  Preferences p;
  if (!p.begin(kNs, false)) return false;
  bool ok = true;
  if (!s.paired) ok &= p.putBool("paired", false);  // unpairing: drop the flag first
  ok &= p.putString("url", s.server_url) > 0 || s.server_url[0] == '\0';
  ok &= p.putString("token", s.token) > 0 || s.token[0] == '\0';
  ok &= p.putString("srv_id", s.server_id) > 0 || s.server_id[0] == '\0';
  ok &= p.putString("srv_name", s.server_name) > 0 || s.server_name[0] == '\0';
  ok &= p.putString("cfg_etag", s.config_etag) > 0 || s.config_etag[0] == '\0';
  if (s.has_config) {
    ok &= p.putBytes("cfg", &s.config, sizeof(DeviceConfig)) == sizeof(DeviceConfig);
    ok &= p.putUInt("cfg_ver", kConfigBlobVersion) > 0;
  } else {
    p.remove("cfg");
  }
  if (s.paired && ok) ok &= p.putBool("paired", true);  // last
  p.end();
  return ok;
}

bool NvsSettingsStore::erase_all() {
  Preferences p;
  if (!p.begin(kNs, false)) return false;
  const bool ok = p.clear();
  p.end();
  return ok;
}

}  // namespace pixelhub_esp
