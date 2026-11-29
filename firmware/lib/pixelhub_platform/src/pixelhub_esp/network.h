// Wi-Fi join (fast reconnect with the last BSSID/channel), provisioning
// portal (WiFiManager, MIT) and mDNS discovery of _pixelhub._tcp (§11).
#pragma once

#include <cstddef>
#include <cstdint>

namespace pixelhub_esp {

// Last good AP, kept in RTC memory for a fast join after deep sleep.
struct FastJoin {
  uint8_t bssid[6];
  int32_t channel;
  bool valid;
};

bool wifi_has_credentials();
// Join with stored credentials; true once connected within timeout_ms.
bool wifi_connect(uint32_t timeout_ms);
void wifi_forget();

// Soft-AP captive portal named `ap_name` (open network, 192.168.4.1) with a
// Wi-Fi form and an optional "PixelHub server URL" field, and at the same
// time Improv Wi-Fi on Serial (115200 baud), so the web flasher can send
// credentials right after flashing. Blocks up to timeout_s. True when Wi-Fi credentials were saved and joined; `server_url`
// receives the field's value (possibly empty).
bool run_portal(const char* ap_name, uint32_t timeout_s, char* server_url, size_t url_cap);

struct DiscoveredServer {
  char url[64];        // http://a.b.c.d:port
  char server_id[21];  // TXT id
  bool v1;             // TXT pv lists 1
};
// Browse for up to `cap` servers (blocks ~3 s). Returns how many were found.
size_t discover_servers(DiscoveredServer* out, size_t cap);

}  // namespace pixelhub_esp
