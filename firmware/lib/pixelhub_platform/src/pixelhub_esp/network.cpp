#include "pixelhub_esp/network.h"

#include <Arduino.h>
#include <ESPmDNS.h>
#include <WiFi.h>
#include <WiFiManager.h>
#include <esp_attr.h>
#include <esp_wifi.h>

#include <cstring>

#include "pixelhub/improv.h"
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

namespace {

void improv_send(const uint8_t* p, size_t n) {
  if (n > 0) {
    Serial.write(p, n);
    Serial.flush();
  }
}

const char* chip_name() {
#if defined(CONFIG_IDF_TARGET_ESP32S3)
  return "ESP32-S3";
#elif defined(CONFIG_IDF_TARGET_ESP32)
  return "ESP32";
#else
  return "ESP32-unknown";
#endif
}

// One Improv request while the portal runs. Returns true once Wi-Fi works.
bool handle_improv(const pixelhub::ImprovRequest& r, const char* ap_name) {
  using namespace pixelhub;
  static uint8_t buf[improv::kMaxPacket];
  switch (r.kind) {
    case ImprovRequest::Kind::Invalid:
      improv_send(buf, improv_error(improv::kInvalidRpc, buf, sizeof buf));
      return false;
    case ImprovRequest::Kind::Unknown:
      improv_send(buf, improv_error(improv::kUnknownRpc, buf, sizeof buf));
      return false;
    case ImprovRequest::Kind::RequestState:
      improv_send(buf, improv_state(WiFi.status() == WL_CONNECTED ? improv::kProvisioned : improv::kReady,
                                    buf, sizeof buf));
      return false;
    case ImprovRequest::Kind::RequestInfo: {
      const char* info[] = {"PixelHub", PIXELHUB_FIRMWARE_VERSION, chip_name(), ap_name};
      improv_send(buf, improv_result(improv::kRequestInfo, info, 4, buf, sizeof buf));
      return false;
    }
    case ImprovRequest::Kind::RequestScan: {
      const int n = WiFi.scanNetworks();  // blocks a few seconds; AP keeps running
      for (int i = 0; i < n && i < 20; ++i) {
        const String ssid = WiFi.SSID(i);
        char rssi[8];
        snprintf(rssi, sizeof rssi, "%d", WiFi.RSSI(i));
        const char* fields[] = {ssid.c_str(), rssi, WiFi.encryptionType(i) == WIFI_AUTH_OPEN ? "NO" : "YES"};
        improv_send(buf, improv_result(improv::kRequestScan, fields, 3, buf, sizeof buf));
        watchdog_feed();
      }
      improv_send(buf, improv_result(improv::kRequestScan, nullptr, 0, buf, sizeof buf));
      WiFi.scanDelete();
      return false;
    }
    case ImprovRequest::Kind::WifiSettings: {
      improv_send(buf, improv_error(improv::kNoError, buf, sizeof buf));
      improv_send(buf, improv_state(improv::kProvisioning, buf, sizeof buf));
      WiFi.persistent(true);  // keep the credentials in the Wi-Fi NVS
      WiFi.begin(r.ssid, r.password);
      const uint32_t start = millis();
      while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
        delay(100);
        watchdog_feed();
      }
      if (WiFi.status() != WL_CONNECTED) {
        improv_send(buf, improv_error(improv::kUnableToConnect, buf, sizeof buf));
        improv_send(buf, improv_state(improv::kReady, buf, sizeof buf));
        return false;
      }
      improv_send(buf, improv_state(improv::kProvisioned, buf, sizeof buf));
      const char* redirect[] = {""};  // no device web page; pairing happens on the screen
      improv_send(buf, improv_result(improv::kWifiSettings, redirect, 1, buf, sizeof buf));
      return true;
    }
  }
  return false;
}

}  // namespace

bool run_portal(const char* ap_name, uint32_t timeout_s, char* server_url, size_t url_cap) {
  WiFiManager wm;
  WiFiManagerParameter url_param("pixelhub_url", "PixelHub server URL (optional, e.g. http://192.168.1.20:8080)",
                                 server_url, 128);
  wm.addParameter(&url_param);
  wm.setDebugOutput(false);  // keep Serial clean for Improv
  wm.setConnectTimeout(20);
  wm.setBreakAfterConfig(true);
  wm.setTitle("PixelHub");
  wm.setConfigPortalBlocking(false);
  wm.startConfigPortal(ap_name);
  pixelhub::ImprovParser improv;
  uint8_t state_pkt[16];
  improv_send(state_pkt, pixelhub::improv_state(pixelhub::improv::kReady, state_pkt, sizeof state_pkt));
  bool ok = false;
  const uint32_t start = millis();
  while (millis() - start < timeout_s * 1000u) {
    watchdog_feed();
    if (wm.process()) {  // credentials entered in the captive portal and joined
      ok = true;
      break;
    }
    pixelhub::ImprovRequest r;
    while (Serial.available() > 0) {
      if (improv.feed(static_cast<uint8_t>(Serial.read()), r) && handle_improv(r, ap_name)) {
        ok = true;
        break;
      }
    }
    if (ok) break;
    delay(5);
  }
  if (wm.getConfigPortalActive()) wm.stopConfigPortal();
  pixelhub::copy_str(server_url, url_cap, url_param.getValue());
  WiFi.mode(WIFI_STA);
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
