// Host fakes for the core's injected interfaces.
#pragma once

#include <cstring>
#include <functional>
#include <string>
#include <vector>

#include "pixelhub/device_api.h"
#include "pixelhub/platform_api.h"
#include "pixelhub/push_session.h"

namespace fakes {

using namespace pixelhub;

struct FakeClock : Clock {
  uint32_t ms = 0;
  int64_t base_s = 1000;  // seconds since "power-on" until wall time is set
  bool wall = false;
  std::vector<uint32_t> sleeps;
  uint32_t uptime_ms() override { return ms; }
  void sleep_ms(uint32_t d) override {
    sleeps.push_back(d);
    ms += d;
  }
  int64_t now_s() override { return base_s + ms / 1000; }
  bool has_wall_time() override { return wall; }
  void set_wall_time(int64_t t) override {
    base_s = t - ms / 1000;
    wall = true;
  }
  // Simulate deep sleep: RTC time advances, uptime restarts.
  void deep_sleep(uint32_t s) {
    base_s += ms / 1000 + s;
    ms = 0;
    sleeps.clear();
  }
};

struct FakeRandom : Random {
  uint32_t value = 0x80000000u;  // fixed: U(lo,hi) is the midpoint
  bool lcg = false;
  uint32_t state = 1;
  uint32_t next_u32() override {
    if (!lcg) return value;
    state = state * 1664525u + 1013904223u;
    return state;
  }
};

struct FakeDisplay : DisplayDriver {
  std::vector<uint8_t> fb;
  FramebufferView view;
  bool partial = true;
  bool fail_present = false;
  bool retained = false;
  std::vector<RefreshMode> presents;
  std::vector<Rect> patches;
  std::vector<Rect> rects;  // present_rect calls
  int brightness = -1;
  FakeDisplay(uint16_t w, uint16_t h, PixelFormat f) {
    fb.assign(static_cast<size_t>(payload_size(f, w, h)), 0x00);
    view.data = fb.data();
    view.size = fb.size();
    view.width = w;
    view.height = h;
    view.format = f;
  }
  bool begin(bool r) override {
    retained = r;
    return true;
  }
  FramebufferView framebuffer() override { return view; }
  std::vector<PixelFormat> formats;  // extra formats set_pixel_format accepts
  bool set_pixel_format(PixelFormat f) override {
    if (f == view.format) return true;
    bool ok = false;
    for (PixelFormat a : formats) ok |= a == f;
    if (!ok) return false;
    view.format = f;
    fb.assign(static_cast<size_t>(payload_size(f, view.width, view.height)), 0x00);
    view.data = fb.data();
    view.size = fb.size();
    return true;
  }
  bool supports_partial() const override { return partial; }
  bool present(RefreshMode m) override {
    if (fail_present) return false;
    presents.push_back(m);
    return true;
  }
  bool present_rect(const Rect& r, RefreshMode m) override {
    if (fail_present) return false;
    rects.push_back(r);
    presents.push_back(m);
    return true;
  }
  bool present_patch(const uint8_t*, const Rect& r, RefreshMode) override {
    patches.push_back(r);
    return true;
  }
  void sleep() override {}
  bool set_brightness(uint8_t v) override {
    brightness = v;
    return true;
  }
};

struct FakeStore : SettingsStore {
  Settings saved;
  int saves = 0;
  bool load(Settings& s) override {
    s = saved;
    return true;
  }
  bool save(const Settings& s) override {
    saved = s;
    ++saves;
    return true;
  }
  bool erase_all() override {
    saved = Settings{};
    return true;
  }
};

struct FakeUi : LocalUi {
  std::vector<std::string> calls;
  std::string last_code;
  void show_provisioning(const char* ap, const char*) override { calls.push_back(std::string("provisioning:") + ap); }
  void show_pairing_code(const char* code, const char*) override {
    last_code = code;
    calls.push_back(std::string("code:") + code);
  }
  void show_message(const char* t, const char*) override { calls.push_back(std::string("message:") + t); }
  void show_offline_notice(const char* t) override { calls.push_back(std::string("offline:") + t); }
  void show_identify(const char* n) override { calls.push_back(std::string("identify:") + n); }
  int count(const std::string& prefix) const {
    int n = 0;
    for (const auto& c : calls)
      if (c.rfind(prefix, 0) == 0) ++n;
    return n;
  }
};

struct FakeMetrics : MetricsSource {
  DeviceMetrics read() override {
    DeviceMetrics m;
    m.free_heap = 200000;
    m.min_free_heap = 180000;
    m.has_psram = true;
    m.free_psram = 8000000;
    m.has_rssi = true;
    m.rssi_dbm = -60;
    return m;
  }
};

struct Response {
  int status = 200;
  std::vector<std::pair<std::string, std::string>> headers;
  std::string body;
  bool binary = false;
  std::vector<uint8_t> bytes;
};

struct Recorded {
  std::string method, path, bearer, inm, body;
};

struct FakeHttp : HttpTransport {
  std::function<Response(const HttpRequest&)> handler;
  std::vector<Recorded> log;
  size_t piece = 97;  // body delivered in pieces of this size
  int perform(const HttpRequest& req, HttpResponseSink& sink) override {
    Recorded r;
    r.method = req.method;
    r.path = req.path;
    r.bearer = req.bearer ? req.bearer : "";
    r.inm = req.if_none_match ? req.if_none_match : "";
    r.body = req.body ? std::string(req.body, req.body_len) : "";
    log.push_back(r);
    Response resp = handler(req);
    if (resp.status < 0) return resp.status;
    sink.on_status(resp.status);
    for (auto& h : resp.headers) sink.on_header(h.first.c_str(), h.second.c_str());
    const uint8_t* data = resp.binary ? resp.bytes.data() : reinterpret_cast<const uint8_t*>(resp.body.data());
    const size_t len = resp.binary ? resp.bytes.size() : resp.body.size();
    if (resp.status == 304 || resp.status == 204) return resp.status;
    if (!sink.on_body_start(static_cast<int64_t>(len))) return resp.status;
    for (size_t off = 0; off < len; off += piece) {
      const size_t n = std::min(piece, len - off);
      if (!sink.on_body(data + off, n)) break;
    }
    return resp.status;
  }
  int count(const std::string& path) const {
    int n = 0;
    for (auto& r : log)
      if (r.path == path) ++n;
    return n;
  }
  const Recorded* last(const std::string& path) const {
    for (auto it = log.rbegin(); it != log.rend(); ++it)
      if (it->path == path) return &*it;
    return nullptr;
  }
};

struct FakeWs : WsTransport {
  std::vector<std::string> sent;
  std::vector<uint16_t> closes;
  bool send_text(const char* d, size_t n) override {
    sent.emplace_back(d, n);
    return true;
  }
  void close(uint16_t code) override { closes.push_back(code); }
};

}  // namespace fakes
