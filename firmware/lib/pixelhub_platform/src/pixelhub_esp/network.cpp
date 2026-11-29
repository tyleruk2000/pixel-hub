#include "pixelhub_esp/network.h"

#include <Arduino.h>
#include <ESPmDNS.h>
#include <WiFi.h>
#include <WiFiManager.h>
#include <esp_attr.h>
#include <esp_wifi.h>

#include <cstring>

#include "pixelhub/strutil.h"
#include "pixelhub_esp/system.h"

namespace pixelhub_esp {

namespace {
RTC_DATA_ATTR FastJoin g_fast = {{0, 0, 0, 0, 0, 0}, 0, false};

bool stored_config(wifi_config_t& conf) {
  WiFi.mode(WIFI_STA);
  return esp_wifi_get_config(WIFI_IF_STA, &conf) == ESP_OK && conf.sta.ssid[0] != 0;
}

bool wait_connected(uint32_t timeout_ms) {
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED) {
    if (millis() - start > timeout_ms) return false;
    delay(50);
    watchdog_feed();
  }
  return true;
}
}  // namespace

bool wifi_has_credentials() {
  wifi_config_t conf;
  return stored_config(conf);
}

bool wifi_connect(uint32_t timeout_ms) {
  wifi_config_t conf;
  if (!stored_config(conf)) return false;
  WiFi.setAutoReconnect(true);
  char ssid[33] = {0};
  char pass[65] = {0};
  std::memcpy(ssid, conf.sta.ssid, 32);
  std::memcpy(pass, conf.sta.password, 64);
  if (g_fast.valid) {
    // Fast path: skip the scan (§5.4 step 1).
    WiFi.begin(ssid, pass, g_fast.channel, g_fast.bssid);
    if (wait_connected(timeout_ms / 2)) return true;
    g_fast.valid = false;
    WiFi.disconnect();
  }
  WiFi.begin(ssid, pass);
  if (!wait_connected(timeout_ms)) return false;
  const uint8_t* b = WiFi.BSSID();
  if (b != nullptr) {
    std::memcpy(g_fast.bssid, b, 6);
    g_fast.channel = WiFi.channel();
    g_fast.valid = true;
  }
  return true;
}

void wifi_forget() {
  g_fast.valid = false;
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true, true);  // erase stored credentials
}

bool run_portal(const char* ap_name, uint32_t timeout_s, char* server_url, size_t url_cap) {
  WiFiManager wm;
  WiFiManagerParameter url_param("pixelhub_url", "PixelHub server URL (optional, e.g. http://192.168.1.20:8080)",
                                 server_url, 128);
  wm.addParameter(&url_param);
  wm.setConfigPortalTimeout(static_cast<int>(timeout_s));  // battery: never wait forever
  wm.setConnectTimeout(20);
  wm.setBreakAfterConfig(true);
  wm.setTitle("PixelHub");
  watchdog_pause();
  const bool ok = wm.startConfigPortal(ap_name);
  watchdog_resume();
  pixelhub::copy_str(server_url, url_cap, url_param.getValue());
  g_fast.valid = false;
  return ok && WiFi.status() == WL_CONNECTED;
}

size_t discover_servers(DiscoveredServer* out, size_t cap) {
  if (WiFi.status() != WL_CONNECTED || cap == 0) return 0;
  if (!MDNS.begin("pixelhub-display")) return 0;
  const int n = MDNS.queryService("pixelhub", "tcp");
  size_t found = 0;
  for (int i = 0; i < n && found < cap; ++i) {
    DiscoveredServer& d = out[found];
    const IPAddress ip = MDNS.IP(i);
    const uint16_t port = MDNS.port(i);
    if (port == 0 || ip == IPAddress(0, 0, 0, 0)) continue;
    // tls=1 would need https, which this firmware does not speak yet.
    if (MDNS.txt(i, "tls") == "1") continue;
    snprintf(d.url, sizeof d.url, "http://%u.%u.%u.%u:%u", ip[0], ip[1], ip[2], ip[3], port);
    pixelhub::copy_str(d.server_id, sizeof d.server_id, MDNS.txt(i, "id").c_str());
    const String pv = MDNS.txt(i, "pv");
    d.v1 = pv.length() == 0 || pv == "1" || pv.startsWith("1,") || pv.endsWith(",1") || pv.indexOf(",1,") >= 0;
    ++found;
  }
  MDNS.end();
  return found;
}

}  // namespace pixelhub_esp
