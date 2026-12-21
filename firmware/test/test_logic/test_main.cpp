// State machines and orchestration: policies (§3.5, §5.2–5.4, §6.9), wake
// state queues, pairing, the pull wake cycle against a scripted fake server,
// the push session against the push vectors, and local screens.
#include <unity.h>

#include <cstring>
#include <memory>
#include <string>
#include <vector>

#include "../helpers/fakes.h"
#include "../helpers/vectors.h"
#include "miniz.h"
#include "pixelhub/crc32.h"
#include "pixelhub/font5x7.h"
#include "pixelhub/pairing.h"
#include "pixelhub/policy.h"
#include "pixelhub/pull_cycle.h"
#include "pixelhub/push_session.h"
#include "pixelhub/screens.h"
#include "pixelhub/strutil.h"
#include "pixelhub/wake_state.h"

using namespace pixelhub;
using namespace fakes;

void setUp() {}
void tearDown() {}

// ---- Policies ----------------------------------------------------------------

static void test_next_poll_clamp() {
  TEST_ASSERT_EQUAL_UINT32(300, next_poll_sleep_s(false, 0, 300, 5));      // missing -> poll_interval
  TEST_ASSERT_EQUAL_UINT32(60, next_poll_sleep_s(true, 60, 300, 5));
  TEST_ASSERT_EQUAL_UINT32(5, next_poll_sleep_s(true, 0, 300, 5));         // floor min_refresh
  TEST_ASSERT_EQUAL_UINT32(5, next_poll_sleep_s(true, 2, 300, 4.5f));      // ceil(4.5)
  TEST_ASSERT_EQUAL_UINT32(1, next_poll_sleep_s(true, 0, 300, 0));         // floor 1 s
  TEST_ASSERT_EQUAL_UINT32(86400, next_poll_sleep_s(true, 999999, 300, 5));
  TEST_ASSERT_EQUAL_UINT32(86400, next_poll_sleep_s(false, 0, 999999, 5));
}

static void test_failed_wake_backoff() {
  const uint32_t want[] = {60, 120, 240, 480, 960, 1920, 3840, 3840, 3840};
  for (uint32_t k = 0; k < 9; ++k) TEST_ASSERT_EQUAL_UINT32(want[k], failed_wake_sleep_s(k, 86400));
  TEST_ASSERT_EQUAL_UINT32(300, failed_wake_sleep_s(3, 300));  // capped by poll_interval_s
  TEST_ASSERT_EQUAL_UINT32(1, failed_wake_sleep_s(0, 0));
  TEST_ASSERT_EQUAL_UINT32(3840, failed_wake_sleep_s(0xFFFFFFFFu, 86400));
}

static void test_reconnect_backoff_bounds() {
  FakeRandom lo, hi;
  lo.value = 0;
  hi.value = 0xFFFFFFFFu;
  for (uint32_t n = 0; n < 40; ++n) {
    const uint32_t base = n >= 6 ? 60000u : std::min(60000u, 1000u << n);
    TEST_ASSERT_EQUAL_UINT32(base / 2, reconnect_delay_ms(n, lo));
    TEST_ASSERT_EQUAL_UINT32(base, reconnect_delay_ms(n, hi));
  }
  // §6.9 examples: 0.5–1 s, 1–2 s, 2–4 s ... capped at 30–60 s
  TEST_ASSERT_EQUAL_UINT32(500, reconnect_delay_ms(0, lo));
  TEST_ASSERT_EQUAL_UINT32(2000, reconnect_delay_ms(1, hi));
  TEST_ASSERT_EQUAL_UINT32(30000, reconnect_delay_ms(9, lo));
  TEST_ASSERT_EQUAL_UINT32(1000, reconnect_delay_after_restart_ms(lo));
  TEST_ASSERT_EQUAL_UINT32(5000, reconnect_delay_after_restart_ms(hi));
  FakeRandom r;
  r.lcg = true;
  for (int i = 0; i < 1000; ++i) {
    const uint32_t d = wake_retry_delay_ms(0, r);
    TEST_ASSERT_TRUE(d >= 1600 && d <= 2400);
    const uint32_t e = wake_retry_delay_ms(1, r);
    TEST_ASSERT_TRUE(e >= 3200 && e <= 4800);
    const uint32_t p = pairing_poll_delay_ms(5, r);
    TEST_ASSERT_TRUE(p >= 4000 && p <= 6000);
  }
}

static void test_token_guard() {
  TokenGuardState st;
  TEST_ASSERT_EQUAL(TokenVerdict::Erase, token_guard_on_401(st, true, 0));
  // Unparseable 401s: 3 within 5 minutes keep the token...
  TEST_ASSERT_EQUAL(TokenVerdict::Keep, token_guard_on_401(st, false, 1000));
  TEST_ASSERT_EQUAL(TokenVerdict::Keep, token_guard_on_401(st, false, 1100));
  TEST_ASSERT_EQUAL(TokenVerdict::Keep, token_guard_on_401(st, false, 1300));
  // ...a further one 10 minutes after the first erases it.
  TEST_ASSERT_EQUAL(TokenVerdict::Erase, token_guard_on_401(st, false, 1600));
  // Success in between resets the count.
  st = TokenGuardState{};
  token_guard_on_401(st, false, 0);
  token_guard_on_401(st, false, 700);
  token_guard_on_success(st);
  TEST_ASSERT_EQUAL(TokenVerdict::Keep, token_guard_on_401(st, false, 1400));
}

static void test_refresh_policy() {
  RefreshState st;
  TEST_ASSERT_EQUAL(RefreshMode::Full, choose_refresh(RefreshHint::Partial, true, 20, st));  // panel unknown
  record_refresh(st, RefreshMode::Full, 100);
  TEST_ASSERT_EQUAL(RefreshMode::Partial, choose_refresh(RefreshHint::Partial, true, 20, st));
  TEST_ASSERT_EQUAL(RefreshMode::Partial, choose_refresh(RefreshHint::Unspecified, true, 20, st));
  TEST_ASSERT_EQUAL(RefreshMode::Full, choose_refresh(RefreshHint::Full, true, 20, st));
  TEST_ASSERT_EQUAL(RefreshMode::Full, choose_refresh(RefreshHint::Partial, false, 20, st));
  for (int i = 0; i < 3; ++i) record_refresh(st, RefreshMode::Partial, 100);
  TEST_ASSERT_EQUAL(RefreshMode::Full, choose_refresh(RefreshHint::Partial, true, 3, st));
  TEST_ASSERT_EQUAL(RefreshMode::Partial, choose_refresh(RefreshHint::Partial, true, 0, st));  // null -> 20
  TEST_ASSERT_EQUAL_UINT32(5000, refresh_wait_ms(st, 100, 5));
  TEST_ASSERT_EQUAL_UINT32(2000, refresh_wait_ms(st, 103, 5));
  TEST_ASSERT_EQUAL_UINT32(0, refresh_wait_ms(st, 105, 5));
  TEST_ASSERT_EQUAL_UINT32(0, refresh_wait_ms(st, 50, 5));  // clock went backwards
}

static void test_wake_state_queues() {
  static WakeState ws;
  ws.reset();
  for (uint32_t i = 0; i < 40; ++i) {
    InputEvent e;
    e.t_ms = i;
    ws.inputs.push(e);
  }
  TEST_ASSERT_EQUAL_size_t(32, ws.inputs.size());
  InputEvent out[32];
  TEST_ASSERT_EQUAL_size_t(32, ws.inputs.copy_to(out, 32));
  TEST_ASSERT_EQUAL_UINT32(8, out[0].t_ms);  // oldest dropped (§9.3)
  TEST_ASSERT_EQUAL_UINT32(39, out[31].t_ms);
  ws.commands.add("c1", CommandResult::Ok);
  ws.commands.add("c1", CommandResult::Error);  // idempotent
  TEST_ASSERT_EQUAL_size_t(1, ws.commands.size());
  ws.commands.add("bad id", CommandResult::Ok);
  TEST_ASSERT_EQUAL_size_t(1, ws.commands.size());
  for (int i = 0; i < 10; ++i) {
    char id[16];
    std::snprintf(id, sizeof id, "k%d", i);
    ws.commands.add(id, CommandResult::Ok);
  }
  TEST_ASSERT_EQUAL_size_t(8, ws.commands.size());
  TEST_ASSERT_FALSE(ws.commands.contains("c1"));
  for (int i = 0; i < 12; ++i) ws.errors.add(static_cast<uint32_t>(i), "e", std::string(200, 'x').c_str());
  StatusError errs[8];
  TEST_ASSERT_EQUAL_size_t(8, ws.errors.copy_to(errs, 8));
  TEST_ASSERT_EQUAL_UINT32(4, errs[0].uptime_s);
  TEST_ASSERT_EQUAL_size_t(120, std::strlen(errs[0].message));  // truncated to the schema limit
  // Retained copy with a bad magic is refused; a garbage copy is clamped.
  static WakeState junk;
  std::memset(static_cast<void*>(&junk), 0xAB, sizeof junk);
  TEST_ASSERT_FALSE(junk.adopt());
  junk.magic = WakeState::kMagic;
  TEST_ASSERT_TRUE(junk.adopt());
  TEST_ASSERT_TRUE(junk.inputs.size() <= 32);
  TEST_ASSERT_TRUE(junk.commands.size() <= 8);
  TEST_ASSERT_TRUE(junk.errors.size() <= 8);
  TEST_ASSERT_TRUE(std::strlen(junk.frame_etag) < sizeof junk.frame_etag);
}

// ---- Fake server ---------------------------------------------------------------

static const char* kToken = "phd1_JsvW2HoGsXp5T3XbIV_v6uoHymX-8GEGNFTB4d2hkdo";
static const char* kSecret = "EkxV9eLOKGBmPvmvUxL3AZE6gbcJPXYAnYObzCucR1U";

struct FakeServer {
  std::string server_id = "srv_8f3a2c71d94b4e06";
  // availability
  int down = 0;  // 0 up; <0 transport error; >=500 status
  // pairing
  int pending_polls = 2;
  std::string pairing_end = "approved";  // approved rejected collected expired bad_secret pending
  bool register_429 = false;
  // auth
  bool revoked = false;
  bool unauthorized_no_body = false;
  // config
  uint32_t config_version = 3;
  std::string commands = "[]";
  uint32_t poll_interval = 300;
  // frame
  std::vector<uint8_t> raw, compressed;
  std::string etag = "\"f-0000000000000001\"";
  uint32_t frame_id = 42;
  std::string refresh = "full";
  std::string next_poll = "60";
  bool corrupt_crc = false;
  uint32_t width = 792;
  int frame_429_retry = 0;
  std::string limit_path;  // any other endpoint answering 429
  int limit_retry = 0;
  int frame_calls = 0;
  static bool send_date;  // a fixed Date pins the device clock to 12:00

  FakeServer() { set_frame(1); }
  void set_frame(uint8_t seed) {
    raw.assign(99 * 272, 0xFF);
    for (size_t i = 0; i < raw.size(); i += 7) raw[i] = static_cast<uint8_t>(seed * 31 + i);
    mz_ulong n = mz_compressBound(static_cast<mz_ulong>(raw.size()));
    compressed.assign(n, 0);
    TEST_ASSERT_EQUAL(MZ_OK, mz_compress2(compressed.data(), &n, raw.data(),
                                           static_cast<mz_ulong>(raw.size()), 6));
    compressed.resize(n);
    char e[40];
    std::snprintf(e, sizeof e, "\"f-%016x\"", seed);
    etag = e;
  }
  static Response json(int status, const std::string& body) {
    Response r;
    r.status = status;
    r.body = body;
    r.headers.push_back({"Content-Type", "application/json"});
    if (send_date) r.headers.push_back({"Date", "Sun, 29 Nov 2026 12:00:00 GMT"});
    return r;
  }
  static Response error(int status, const char* code) {
    return json(status, std::string("{\"detail\":\"x\",\"code\":\"") + code + "\"}");
  }
  std::string config_json() {
    std::string base = testutil::example("config.eink.json");
    JsonDocument d;
    deserializeJson(d, base);
    d["config_version"] = config_version;
    d["poll_interval_s"] = poll_interval;
    d["orientation"] = 0;
    JsonDocument c;
    deserializeJson(c, commands);
    d["commands"] = c.as<JsonArray>();
    std::string out;
    serializeJson(d, out);
    return out;
  }
  bool authorised(const HttpRequest& q) const {
    return q.bearer != nullptr && std::strcmp(q.bearer, kToken) == 0;
  }
  Response handle(const HttpRequest& q) {
    if (down < 0) {
      Response r;
      r.status = down;
      return r;
    }
    if (down >= 500) return error(down, "unavailable");
    const std::string path = q.path;
    if (!limit_path.empty() && path == limit_path) {
      Response e = error(429, "rate_limited");
      e.headers.push_back({"Retry-After", std::to_string(limit_retry)});
      return e;
    }
    if (path == "info")
      return json(200, "{\"server_id\":\"" + server_id +
                           "\",\"name\":\"PixelHub\",\"version\":\"0.1.0\",\"protocol_versions\":[1],"
                           "\"time\":\"2026-11-29T12:00:00Z\",\"pairing_open\":true}");
    if (path == "register") {
      if (register_429) {
        Response r = error(429, "rate_limited");
        r.headers.push_back({"Retry-After", "42"});
        return r;
      }
      return json(201, testutil::example("register-response.json"));
    }
    if (path.rfind("pairing/", 0) == 0) {
      if (q.bearer == nullptr || std::strcmp(q.bearer, kSecret) != 0) return error(401, "bad_secret");
      if (pending_polls > 0 || pairing_end == "pending") {
        --pending_polls;
        return json(200, testutil::example("pairing-status.pending.json"));
      }
      if (pairing_end == "approved") {
        pairing_end = "collected";  // the token is delivered exactly once
        return json(200, testutil::example("pairing-status.approved.json"));
      }
      if (pairing_end == "rejected") return error(403, "pairing_rejected");
      if (pairing_end == "collected") return error(410, "already_collected");
      if (pairing_end == "bad_secret") return error(401, "bad_secret");
      return error(404, "pairing_expired");
    }
    if (revoked) return error(401, "token_revoked");
    if (unauthorized_no_body) {
      Response r;
      r.status = 401;
      r.body = "<html>login</html>";
      return r;
    }
    if (!authorised(q)) return error(401, "token_unknown");
    Response r;
    r.headers.push_back({"X-PixelHub-Config-Version", std::to_string(config_version)});
    if (send_date) r.headers.push_back({"Date", "Sun, 29 Nov 2026 12:00:00 GMT"});
    if (path == "config") {
      const std::string tag = "\"c" + std::to_string(config_version) + "\"";
      if (q.if_none_match && tag == q.if_none_match) {
        r.status = 304;
        r.headers.push_back({"ETag", tag});
        return r;
      }
      r.status = 200;
      r.body = config_json();
      r.headers.push_back({"ETag", tag});
      return r;
    }
    if (path == "frame") {
      ++frame_calls;
      if (frame_429_retry > 0) {
        Response e = error(429, "rate_limited");
        e.headers.push_back({"Retry-After", std::to_string(frame_429_retry)});
        return e;
      }
      r.headers.push_back({"ETag", etag});
      r.headers.push_back({"X-PixelHub-Frame-Id", std::to_string(frame_id)});
      if (!next_poll.empty()) r.headers.push_back({"X-PixelHub-Next-Poll", next_poll});
      r.headers.push_back({"X-PixelHub-Rendered-At", "2026-11-29T12:04:00Z"});
      if (q.if_none_match && etag == q.if_none_match) {
        r.status = 304;
        return r;
      }
      char crc[9];
      std::snprintf(crc, sizeof crc, "%08x", Crc32::compute(raw.data(), raw.size()) ^ (corrupt_crc ? 1u : 0u));
      r.status = 200;
      r.binary = true;
      r.bytes = compressed;
      r.headers.push_back({"Content-Type", "application/octet-stream"});
      r.headers.push_back({"X-PixelHub-Format", "MONO1"});
      r.headers.push_back({"X-PixelHub-Width", std::to_string(width)});
      r.headers.push_back({"X-PixelHub-Height", "272"});
      r.headers.push_back({"X-PixelHub-Stride", std::to_string((width + 7) / 8)});
      r.headers.push_back({"X-PixelHub-Compression", "deflate"});
      r.headers.push_back({"X-PixelHub-Uncompressed-Length", std::to_string((width + 7) / 8 * 272)});
      r.headers.push_back({"X-PixelHub-CRC32", crc});
      r.headers.push_back({"X-PixelHub-Refresh", refresh});
      return r;
    }
    if (path == "status" || path == "input" || path == "capabilities") {
      r.status = 204;
      return r;
    }
    if (path == "unpair") {
      r.status = 204;
      return r;
    }
    return error(404, "not_found");
  }
};

bool FakeServer::send_date = true;

static Capabilities eink_caps() {
  Capabilities c;
  copy_str(c.id, sizeof c.id, "esp32s3-001122334455");
  c.model = "elecrow-crowpanel-579-epaper";
  c.firmware_version = "0.1.0";
  c.native_width = 792;
  c.native_height = 272;
  c.orientations_mask = 0x0F;
  c.pixel_formats[0] = PixelFormat::MONO1;
  c.pixel_format_count = 1;
  c.max_frame_rate = 0.5f;
  c.min_refresh_interval_s = 5;
  c.partial_refresh = true;
  c.deep_sleep = true;
  c.compression_rle = c.compression_deflate = true;
  return c;
}

struct Rig {
  FakeServer server;
  FakeHttp http;
  DeviceApi api{http};
  FakeDisplay display{792, 272, PixelFormat::MONO1};
  PayloadDecoder decoder;
  FrameAssembler assembler{decoder};
  FakeClock clock;
  FakeRandom rng;
  FakeStore store;
  FakeUi ui;
  FakeMetrics metrics;
  Capabilities caps = eink_caps();
  Settings settings;
  WakeState state;
  PullCycle cycle{PullDeps{api, display, assembler, clock, rng, store, ui, metrics}, caps};
  Rig() {
    http.handler = [this](const HttpRequest& q) { return server.handle(q); };
    copy_str(settings.server_url, sizeof settings.server_url, "http://192.168.1.20:8080");
    state.reset();
  }
  void pair() {
    copy_str(settings.token, sizeof settings.token, kToken);
    copy_str(settings.server_id, sizeof settings.server_id, "srv_8f3a2c71d94b4e06");
    settings.paired = true;
  }
  CycleResult wake(WakeReason r = WakeReason::Timer) {
    CycleResult res = cycle.run(settings, state, r);
    return res;
  }
  void sleep(uint32_t s) { clock.deep_sleep(s); }
};

// ---- Pairing ----------------------------------------------------------------

static void test_pairing_approved() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  PairingFlow flow(rig.api, rig.clock, rig.rng, rig.ui, rig.store);
  TEST_ASSERT_EQUAL(PairingOutcome::Paired, flow.run(rig.caps, rig.settings));
  TEST_ASSERT_EQUAL_STRING(kToken, rig.settings.token);
  TEST_ASSERT_TRUE(rig.settings.paired);
  TEST_ASSERT_TRUE(rig.store.saved.paired);
  TEST_ASSERT_EQUAL_STRING("srv_8f3a2c71d94b4e06", rig.store.saved.server_id);
  TEST_ASSERT_EQUAL(1, rig.ui.count("code:K7Q-M4R"));  // code drawn once, not per poll
  TEST_ASSERT_EQUAL(3, rig.http.count("pairing/pr_4Jx9Qb2LmV7sTz1K"));
  // Register carried no token; polls carried the poll secret, never in the URL.
  TEST_ASSERT_EQUAL_STRING("", rig.http.log[0].bearer.c_str());
  for (auto& r : rig.http.log) {
    TEST_ASSERT_TRUE(r.path.find(kSecret) == std::string::npos);
    TEST_ASSERT_TRUE(r.path.find("phd1_") == std::string::npos);
  }
  TEST_ASSERT_EQUAL_STRING(kSecret, rig.http.last("pairing/pr_4Jx9Qb2LmV7sTz1K")->bearer.c_str());
  // The register body is the capabilities document.
  JsonDocument d;
  TEST_ASSERT_FALSE(deserializeJson(d, rig.http.log[0].body));
  TEST_ASSERT_EQUAL_STRING("elecrow-crowpanel-579-epaper", d["capabilities"]["model"]);
  // Polls are spaced poll_interval ± 20 %.
  for (uint32_t s : rig.clock.sleeps) TEST_ASSERT_TRUE(s >= 4000 && s <= 6000);
}

static void test_pairing_terminal_answers() {
  struct Case {
    const char* end;
    PairingOutcome want;
    const char* ui;
  } cases[] = {
      {"rejected", PairingOutcome::Rejected, "message:Pairing rejected"},
      {"collected", PairingOutcome::Collected, "message:Pairing failed"},
      {"expired", PairingOutcome::Expired, nullptr},
      {"bad_secret", PairingOutcome::Expired, nullptr},
  };
  for (const auto& c : cases) {
    auto rig_owner = std::make_unique<Rig>();
    Rig& rig = *rig_owner;
    rig.server.pending_polls = 1;
    rig.server.pairing_end = c.end;
    PairingFlow flow(rig.api, rig.clock, rig.rng, rig.ui, rig.store);
    TEST_ASSERT_EQUAL_STRING(pairing_outcome_name(c.want), pairing_outcome_name(flow.run(rig.caps, rig.settings)));
    TEST_ASSERT_FALSE(rig.settings.paired);
    if (c.ui) TEST_ASSERT_EQUAL_MESSAGE(1, rig.ui.count(c.ui), c.end);
    if (c.want == PairingOutcome::Rejected) TEST_ASSERT_EQUAL_UINT32(30000, rig.clock.sleeps.back());
  }
}

static void test_pairing_local_expiry_and_errors() {
  {
    auto owner = std::make_unique<Rig>();
    Rig& rig = *owner;
    rig.server.pairing_end = "pending";
    PairingFlow flow(rig.api, rig.clock, rig.rng, rig.ui, rig.store);
    TEST_ASSERT_EQUAL(PairingOutcome::Expired, flow.run(rig.caps, rig.settings));
    // Each pending answer says 540 s remain: polling stops by then.
    TEST_ASSERT_TRUE(rig.clock.ms <= (540u + 10u) * 1000u);
  }
  {
    auto owner = std::make_unique<Rig>();
    Rig& rig = *owner;
    rig.server.register_429 = true;
    PairingFlow flow(rig.api, rig.clock, rig.rng, rig.ui, rig.store);
    TEST_ASSERT_EQUAL(PairingOutcome::RateLimited, flow.run(rig.caps, rig.settings));
    TEST_ASSERT_EQUAL_UINT32(42, flow.retry_after_s());
  }
  {
    auto owner = std::make_unique<Rig>();
    Rig& rig = *owner;
    rig.server.down = transport_error::kConnect;
    PairingFlow flow(rig.api, rig.clock, rig.rng, rig.ui, rig.store);
    TEST_ASSERT_EQUAL(PairingOutcome::Unreachable, flow.run(rig.caps, rig.settings));
    TEST_ASSERT_EQUAL(3, rig.http.count("register"));  // 1 + 2 retries
    TEST_ASSERT_EQUAL(0, rig.ui.count("code:"));
  }
}

// ---- Pull cycle ----------------------------------------------------------------

static void test_boot_capability_update_checks_identity_and_auth() {
  Rig rig;
  rig.pair();
  TEST_ASSERT_FALSE(rig.api.announce_capabilities("different", kToken, rig.caps));
  TEST_ASSERT_EQUAL_INT(0, rig.http.count("capabilities"));
  TEST_ASSERT_TRUE(rig.api.announce_capabilities(rig.settings.server_id, kToken, rig.caps));
  const Recorded* request = rig.http.last("capabilities");
  TEST_ASSERT_NOT_NULL(request);
  TEST_ASSERT_EQUAL_STRING("POST", request->method.c_str());
  TEST_ASSERT_EQUAL_STRING(kToken, request->bearer.c_str());
  TEST_ASSERT_TRUE(request->body.find("\"capabilities\"") != std::string::npos);
  TEST_ASSERT_TRUE(request->body.find(rig.caps.id) != std::string::npos);
  rig.server.revoked = true;
  TEST_ASSERT_FALSE(rig.api.announce_capabilities(rig.settings.server_id, kToken, rig.caps));
}

static void test_pull_first_cycle_and_304() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  CycleResult r = rig.wake(WakeReason::PowerOn);
  TEST_ASSERT_EQUAL_STRING("ok", cycle_outcome_name(r.outcome));
  TEST_ASSERT_TRUE(r.displayed);
  TEST_ASSERT_EQUAL(RefreshMode::Full, r.refresh);
  TEST_ASSERT_EQUAL_UINT32(60, r.sleep_s);
  TEST_ASSERT_TRUE(rig.display.fb == rig.server.raw);  // decoded into the framebuffer
  TEST_ASSERT_EQUAL_STRING(rig.server.etag.c_str(), rig.state.frame_etag);
  TEST_ASSERT_TRUE(rig.settings.has_config);
  TEST_ASSERT_EQUAL_STRING("\"c3\"", rig.settings.config_etag);
  TEST_ASSERT_TRUE(rig.clock.has_wall_time());  // set from the Date header
  // Order: info, config, frame, status; first frame request without If-None-Match.
  TEST_ASSERT_EQUAL_STRING("info", rig.http.log[0].path.c_str());
  TEST_ASSERT_EQUAL_STRING("", rig.http.log[0].bearer.c_str());  // token not sent to info
  TEST_ASSERT_EQUAL_STRING("config", rig.http.log[1].path.c_str());
  TEST_ASSERT_EQUAL_STRING("frame", rig.http.log[2].path.c_str());
  TEST_ASSERT_EQUAL_STRING("", rig.http.log[2].inm.c_str());
  TEST_ASSERT_EQUAL_STRING("status", rig.http.log[3].path.c_str());
  JsonDocument st;
  deserializeJson(st, rig.http.log[3].body);
  TEST_ASSERT_EQUAL_UINT32(42, st["frame_id_shown"].as<uint32_t>());
  TEST_ASSERT_EQUAL_STRING(rig.server.etag.c_str(), st["etag_shown"]);
  TEST_ASSERT_EQUAL_STRING("power_on", st["wake_reason"]);
  TEST_ASSERT_TRUE(st["battery_mv"].isNull());
  for (auto& q : rig.http.log) TEST_ASSERT_TRUE(q.path.find("phd1_") == std::string::npos);

  // Next wake: unchanged -> 304, no refresh, no config fetch, default poll.
  rig.sleep(r.sleep_s);
  rig.http.log.clear();
  rig.server.next_poll = "";
  r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::Ok, r.outcome);
  TEST_ASSERT_FALSE(r.displayed);
  TEST_ASSERT_EQUAL_size_t(1, rig.display.presents.size());
  TEST_ASSERT_EQUAL(0, rig.http.count("config"));
  TEST_ASSERT_EQUAL_STRING(rig.server.etag.c_str(), rig.http.last("frame")->inm.c_str());
  TEST_ASSERT_EQUAL_UINT32(300, r.sleep_s);  // header missing -> poll_interval_s
}

static void test_pull_partial_then_forced_full() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  rig.server.refresh = "partial";
  for (int i = 0; i < 20; ++i) {
    rig.sleep(60);
    rig.server.set_frame(static_cast<uint8_t>(i + 2));
    CycleResult r = rig.wake();
    TEST_ASSERT_TRUE(r.displayed);
    TEST_ASSERT_EQUAL(RefreshMode::Partial, r.refresh);
  }
  rig.sleep(60);
  rig.server.set_frame(99);
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(RefreshMode::Full, r.refresh);  // full_refresh_every = 20 partials reached
}

static void test_pull_min_refresh_interval() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  rig.server.set_frame(5);
  rig.server.refresh = "partial";
  rig.clock.sleeps.clear();
  rig.wake();  // immediately again (e.g. a button wake): must wait ≥ 5 s between refreshes
  bool waited = false;
  for (uint32_t s : rig.clock.sleeps) waited |= (s >= 4000 && s <= 5000);
  TEST_ASSERT_TRUE(waited);
}

static void test_pull_token_revoked() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  rig.server.revoked = true;
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::Unpaired, r.outcome);
  TEST_ASSERT_FALSE(rig.settings.paired);
  TEST_ASSERT_EQUAL_STRING("", rig.settings.token);
  TEST_ASSERT_FALSE(rig.store.saved.paired);
}

static void test_pull_unparseable_401_needs_three_over_ten_minutes() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  FakeServer::send_date = false;
  rig.pair();
  rig.wake();
  rig.server.unauthorized_no_body = true;
  CycleResult r = rig.wake();
  TEST_ASSERT_TRUE(rig.settings.paired);
  rig.sleep(60);
  r = rig.wake();
  TEST_ASSERT_TRUE(rig.settings.paired);
  rig.sleep(60);
  r = rig.wake();
  TEST_ASSERT_TRUE(rig.settings.paired);  // 3 occurrences, but only ~2 minutes
  rig.sleep(600);
  r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::Unpaired, r.outcome);
  TEST_ASSERT_FALSE(rig.settings.paired);
  FakeServer::send_date = true;
}

static void test_pull_server_down_backoff_and_notice() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  rig.server.down = transport_error::kTimeout;
  const size_t presents = rig.display.presents.size();
  const uint32_t want[] = {60, 120, 240, 300, 300};
  for (int i = 0; i < 5; ++i) {
    rig.http.log.clear();
    rig.clock.sleeps.clear();
    rig.sleep(1800);  // long enough apart for the notice rule
    CycleResult r = rig.wake();
    TEST_ASSERT_EQUAL(CycleResult::Outcome::Failed, r.outcome);
    TEST_ASSERT_EQUAL_UINT32(want[i], r.sleep_s);
    TEST_ASSERT_EQUAL(3, rig.http.count("info"));  // 1 + 2 retries, then sleep
    TEST_ASSERT_EQUAL_size_t(2, rig.clock.sleeps.size());
    TEST_ASSERT_TRUE(rig.clock.sleeps[0] >= 1600 && rig.clock.sleeps[0] <= 2400);
    TEST_ASSERT_TRUE(rig.clock.sleeps[1] >= 3200 && rig.clock.sleeps[1] <= 4800);
    TEST_ASSERT_TRUE(rig.settings.paired);  // network errors never clear the token
  }
  TEST_ASSERT_EQUAL_size_t(presents, rig.display.presents.size());  // no full refreshes
  TEST_ASSERT_EQUAL(1, rig.ui.count("offline:"));                    // the notice once
  TEST_ASSERT_EQUAL_STRING("offline:Server unreachable - last update 12:04", rig.ui.calls.back().c_str());
  // Recovery: the frame is fetched again (no If-None-Match) and shown.
  rig.server.down = 0;
  rig.http.log.clear();
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::Ok, r.outcome);
  TEST_ASSERT_TRUE(r.displayed);
  TEST_ASSERT_EQUAL_STRING("", rig.http.last("frame")->inm.c_str());
  TEST_ASSERT_EQUAL_UINT32(0, rig.state.consecutive_failures);
  // 5xx is also "unreachable" and keeps the token.
  rig.server.down = 503;
  r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::Failed, r.outcome);
  TEST_ASSERT_TRUE(rig.settings.paired);
}

static void test_pull_server_changed() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.server.server_id = "srv_0000000000000000";
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::ServerChanged, r.outcome);
  TEST_ASSERT_EQUAL_size_t(1, rig.http.log.size());  // only GET info, no token sent
  TEST_ASSERT_EQUAL(1, rig.ui.count("message:Server changed"));
  rig.wake();
  TEST_ASSERT_EQUAL(1, rig.ui.count("message:Server changed"));  // shown once
}

static void test_pull_config_version_change() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  rig.server.config_version = 4;
  rig.server.poll_interval = 600;
  rig.server.next_poll = "";
  rig.http.log.clear();
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(1, rig.http.count("config"));  // fetched in the same wake
  TEST_ASSERT_EQUAL_UINT32(4, rig.settings.config.config_version);
  TEST_ASSERT_EQUAL_STRING("\"c3\"", rig.http.last("config")->inm.c_str());
  TEST_ASSERT_EQUAL_UINT32(600, r.sleep_s);
}

static void test_pull_commands() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.server.commands =
      R"([{"id":"c1","command":"identify","duration_s":30,"pattern":"flash"},)"
      R"({"id":"c2","command":"set_brightness","value":40},{"id":"c3","command":"ota"},)"
      R"({"id":"c4","command":"teleport"},{"id":"c5","command":"restart"}])";
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(1, rig.ui.count("identify:"));
  TEST_ASSERT_EQUAL(0, rig.http.count("frame"));  // identify holds the screen
  TEST_ASSERT_EQUAL_UINT32(30, r.sleep_s);
  TEST_ASSERT_TRUE(r.restart);
  TEST_ASSERT_EQUAL(-1, rig.display.brightness);  // no brightness control on e-paper
  JsonDocument st;
  deserializeJson(st, rig.http.last("status")->body);
  JsonArray done = st["commands_done"];
  TEST_ASSERT_EQUAL_size_t(5, done.size());
  TEST_ASSERT_EQUAL_STRING("ok", done[0]["result"]);
  TEST_ASSERT_EQUAL_STRING("unsupported", done[1]["result"]);
  TEST_ASSERT_EQUAL_STRING("unsupported", done[2]["result"]);
  TEST_ASSERT_EQUAL_STRING("unsupported", done[3]["result"]);
  TEST_ASSERT_EQUAL_STRING("ok", done[4]["result"]);
  // Next wake: same config still lists them; they are not run again, and
  // the identify screen is replaced by the frame.
  rig.sleep(30);
  rig.http.log.clear();
  r = rig.wake();
  TEST_ASSERT_EQUAL(1, rig.ui.count("identify:"));
  TEST_ASSERT_FALSE(r.restart);
  TEST_ASSERT_TRUE(r.displayed);
  deserializeJson(st, rig.http.last("status")->body);
  TEST_ASSERT_TRUE(st["commands_done"].isNull());
}

static void test_pull_input_before_frame() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  InputEvent e;
  e.kind = InputKind::Button;
  e.button = Button::Down;
  e.t_ms = 5;
  rig.state.inputs.push(e);
  rig.http.log.clear();
  rig.wake(WakeReason::Button);
  TEST_ASSERT_EQUAL_STRING("input", rig.http.log[1].path.c_str());
  TEST_ASSERT_EQUAL_STRING("frame", rig.http.log[2].path.c_str());
  TEST_ASSERT_EQUAL_size_t(0, rig.state.inputs.size());
  JsonDocument d;
  deserializeJson(d, rig.http.log[1].body);
  TEST_ASSERT_EQUAL_STRING("down", d["events"][0]["button"]);
}

static void test_pull_rejects_bad_frames() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  const std::string good_etag = rig.state.frame_etag;
  rig.server.set_frame(7);
  rig.server.corrupt_crc = true;
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::Ok, r.outcome);  // server reachable
  TEST_ASSERT_FALSE(r.displayed);
  TEST_ASSERT_EQUAL_STRING(good_etag.c_str(), rig.state.frame_etag);  // old image kept
  JsonDocument st;
  deserializeJson(st, rig.http.last("status")->body);
  TEST_ASSERT_EQUAL_STRING("frame_rejected", st["errors"][0]["code"]);
  TEST_ASSERT_EQUAL_STRING("crc_mismatch", st["errors"][0]["message"]);
  // Wrong native size (§5.1 MUST reject).
  rig.server.corrupt_crc = false;
  rig.server.width = 800;
  r = rig.wake();
  TEST_ASSERT_FALSE(r.displayed);
  TEST_ASSERT_EQUAL_size_t(1, rig.display.presents.size());
}

static void test_pull_rate_limited_frame() {
  auto rig_owner = std::make_unique<Rig>();
  Rig& rig = *rig_owner;
  rig.pair();
  rig.wake();
  rig.server.frame_429_retry = 120;
  CycleResult r = rig.wake();
  TEST_ASSERT_EQUAL(CycleResult::Outcome::Ok, r.outcome);
  TEST_ASSERT_EQUAL_UINT32(120, r.sleep_s);
  TEST_ASSERT_EQUAL(1, rig.server.frame_calls - 1);  // not retried in the wake (Retry-After > 10 s)
}

static void test_pull_rate_limited_other_endpoints() {
  // N12: a long 429 on config/input/status ends the wake with Retry-After,
  // not a failed wake; a short one is waited out once.
  for (const char* path : {"config", "input", "status", "info"}) {
    auto owner = std::make_unique<Rig>();
    Rig& rig = *owner;
    rig.pair();
    InputEvent e;
    rig.state.inputs.push(e);
    rig.server.limit_path = path;
    rig.server.limit_retry = 120;
    CycleResult r = rig.wake();
    TEST_ASSERT_EQUAL_MESSAGE(CycleResult::Outcome::Ok, r.outcome, path);
    TEST_ASSERT_EQUAL_UINT32_MESSAGE(120, r.sleep_s, path);
    TEST_ASSERT_EQUAL_UINT32(0, rig.state.consecutive_failures);
    TEST_ASSERT_EQUAL(1, rig.http.count(path));  // not retried within the wake
    if (std::string(path) == "input") {
      TEST_ASSERT_EQUAL_size_t(1, rig.state.inputs.size());  // kept for next wake
      TEST_ASSERT_EQUAL(0, rig.http.count("frame"));
    }
    rig.server.limit_retry = 3;  // short: waited once, then retried
    rig.http.log.clear();
    r = rig.wake();
    TEST_ASSERT_TRUE(rig.http.count(path) >= 2);
  }
}

// ---- Push session --------------------------------------------------------------

struct PushRig {
  FakeWs ws;
  FakeDisplay display{128, 64, PixelFormat::RGB565};
  PayloadDecoder decoder;
  FrameAssembler assembler{decoder};
  FakeUi ui;
  FakeClock clock;
  FakeRandom rng;
  FakeMetrics metrics;
  Capabilities caps;
  Settings settings;
  WakeState state;
  PushSession s{ws, assembler, display, ui, clock, rng, metrics, caps, settings, state};
  PushRig() {
    copy_str(caps.id, sizeof caps.id, "esp32s3-aabbccddeeff");
    caps.model = "elecrow-crowpanel-50-hmi";
    caps.firmware_version = "0.1.0";
    caps.native_width = 128;
    caps.native_height = 64;
    caps.partial_refresh = true;
    caps.max_message_bytes = 15360;
    state.reset();
  }
  void feed(const std::string& name, uint32_t t) {
    const auto m = testutil::vec(name);
    s.on_binary(m.data(), m.size(), t);
  }
  JsonDocument last() {
    JsonDocument d;
    deserializeJson(d, ws.sent.back());
    return d;
  }
};

static void test_push_session_frames_and_acks() {
  auto p_owner = std::make_unique<PushRig>();
  PushRig& p = *p_owner;
  p.s.on_open(0);
  JsonDocument hello = p.last();
  TEST_ASSERT_EQUAL_STRING("hello", hello["type"]);
  TEST_ASSERT_EQUAL(1, hello["credits"].as<int>());
  TEST_ASSERT_TRUE(hello["last_frame_id"].isNull());
  const std::string w = testutil::example("ws.welcome.json");
  p.s.on_text(w.data(), w.size(), 10);
  TEST_ASSERT_TRUE(p.s.ready());
  for (int i = 0; i < 5; ++i) {
    char name[64];
    std::snprintf(name, sizeof name, "push.keyframe.rgb565.none.%02d.bin", i);
    p.feed(name, 20);
  }
  JsonDocument ack = p.last();
  TEST_ASSERT_EQUAL_STRING("ack", ack["type"]);
  TEST_ASSERT_EQUAL_UINT32(1, ack["frame_id"].as<uint32_t>());
  TEST_ASSERT_EQUAL_STRING("shown", ack["result"]);
  TEST_ASSERT_TRUE(p.display.fb == testutil::vec("128x64.rgb565.bin"));
  p.feed("push.region.rgb565.rle.00.bin", 30);
  ack = p.last();
  TEST_ASSERT_EQUAL_UINT32(2, ack["frame_id"].as<uint32_t>());
  TEST_ASSERT_EQUAL_STRING("shown", ack["result"]);
  TEST_ASSERT_EQUAL(RefreshMode::Partial, p.display.presents.back());
  // Deflate keyframe split across messages.
  for (int i = 0; i < 4; ++i) {
    char name[64];
    std::snprintf(name, sizeof name, "push.keyframe.rgb565.deflate.%02d.bin", i);
    p.feed(name, 40);
  }
  ack = p.last();
  TEST_ASSERT_EQUAL_UINT32(7, ack["frame_id"].as<uint32_t>());
  TEST_ASSERT_EQUAL_STRING("shown", ack["result"]);
  TEST_ASSERT_EQUAL_UINT32(3, p.s.frames_shown());
  // A corrupted frame: error ack, previous image kept on screen count.
  auto bad = testutil::vec("push.region.rgb565.rle.00.bin");
  bad[32] ^= 0xFF;  // CRC
  p.s.on_binary(bad.data(), bad.size(), 50);
  ack = p.last();
  TEST_ASSERT_EQUAL_STRING("error", ack["result"]);
  TEST_ASSERT_EQUAL_STRING("crc_mismatch", ack["error"]);
  TEST_ASSERT_EQUAL_UINT32(3, p.s.frames_shown());
}

static void test_push_session_commands_and_config() {
  auto p_owner = std::make_unique<PushRig>();
  PushRig& p = *p_owner;
  p.caps.brightness_control = true;
  p.s.on_open(0);
  const std::string cmd = testutil::example("ws.command.json");
  p.s.on_text(cmd.data(), cmd.size(), 5);
  JsonDocument res = p.last();
  TEST_ASSERT_EQUAL_STRING("command_result", res["type"]);
  TEST_ASSERT_EQUAL_STRING("c13", res["id"]);
  TEST_ASSERT_EQUAL_STRING("ok", res["result"]);
  TEST_ASSERT_EQUAL(40, p.display.brightness);
  const std::string cfg = testutil::example("ws.config.json");
  p.s.on_text(cfg.data(), cfg.size(), 6);
  TEST_ASSERT_TRUE(p.settings.has_config);
  TEST_ASSERT_EQUAL_UINT32(3, p.settings.config.config_version);
  const char* restart = R"({"type":"command","id":"c14","command":"restart"})";
  p.s.on_text(restart, std::strlen(restart), 7);
  TEST_ASSERT_EQUAL_STRING("ok", p.last()["result"]);
  TEST_ASSERT_EQUAL_UINT16(1000, p.ws.closes.back());
  TEST_ASSERT_EQUAL(PushAction::Restart, p.s.on_close(1000, 8));
}

static void test_push_session_close_codes_and_heartbeat() {
  auto p_owner = std::make_unique<PushRig>();
  PushRig& p = *p_owner;
  p.rng.value = 0xFFFFFFFFu;
  p.s.on_open(0);
  TEST_ASSERT_EQUAL(PushAction::EraseToken, p.s.on_close(4001, 1000));
  p.s.on_open(0);
  TEST_ASSERT_EQUAL(PushAction::SwitchToPull, p.s.on_close(4004, 1000));
  p.s.on_open(0);
  TEST_ASSERT_EQUAL(PushAction::Reconnect, p.s.on_close(4003, 1000));
  TEST_ASSERT_TRUE(p.s.reconnect_delay_ms() >= 60000);
  p.s.on_open(0);
  TEST_ASSERT_EQUAL(PushAction::Reconnect, p.s.on_close(1001, 1000));
  TEST_ASSERT_TRUE(p.s.reconnect_delay_ms() >= 1000 && p.s.reconnect_delay_ms() <= 5000);
  TEST_ASSERT_EQUAL(PushAction::CheckConfig, p.s.on_handshake_failed(403, 2000));
  // Backoff grows with consecutive failures...
  uint32_t prev = 0;
  for (int i = 0; i < 4; ++i) {
    p.s.on_open(3000);
    p.s.on_close(1006, 3000);
    TEST_ASSERT_TRUE(p.s.reconnect_delay_ms() >= prev);
    prev = p.s.reconnect_delay_ms();
  }
  // ...and resets after 60 s of a healthy connection.
  p.s.on_open(10000);
  p.s.on_close(1000, 80000);
  TEST_ASSERT_TRUE(p.s.reconnect_delay_ms() <= 1000);
  // 3 × heartbeat_s of silence is a dead connection.
  p.s.on_open(100000);
  const std::string w = testutil::example("ws.welcome.json");
  p.s.on_text(w.data(), w.size(), 100000);
  TEST_ASSERT_EQUAL(PushAction::None, p.s.tick(150000));
  p.s.on_ping(150000);
  TEST_ASSERT_EQUAL(PushAction::None, p.s.tick(205000));
  TEST_ASSERT_EQUAL(PushAction::Reconnect, p.s.tick(211000));
  TEST_ASSERT_EQUAL_UINT16(1000, p.ws.closes.back());
}

// ---- Screens ----------------------------------------------------------------------

static int black_pixels(const FakeDisplay& d, int x0, int y0, int x1, int y1) {
  int n = 0;
  for (int y = y0; y < y1; ++y)
    for (int x = x0; x < x1; ++x)
      if (!mono1_is_white(d.fb.data(), d.view.stride(), static_cast<uint32_t>(x), static_cast<uint32_t>(y))) ++n;
  return n;
}

static void test_canvas_orientation_mapping() {
  FakeDisplay d(792, 272, PixelFormat::MONO1);
  // Upright (0,0) maps per the inverse of §7.1's touch mapping.
  const struct {
    uint16_t o;
    int xn, yn, uw;
  } cases[] = {{0, 0, 0, 792}, {90, 0, 271, 272}, {180, 791, 271, 792}, {270, 791, 0, 272}};
  for (const auto& c : cases) {
    Canvas cv(d.view, c.o);
    TEST_ASSERT_EQUAL(c.uw, cv.width());
    int xn, yn;
    cv.to_native(0, 0, xn, yn);
    TEST_ASSERT_EQUAL(c.xn, xn);
    TEST_ASSERT_EQUAL(c.yn, yn);
    // Round trip with the server's native->upright formulas (§7.1).
    const int W = 792, H = 272;
    for (int xu = 0; xu < cv.width(); xu += 37)
      for (int yu = 0; yu < cv.height(); yu += 29) {
        cv.to_native(xu, yu, xn, yn);
        int bx = 0, by = 0;
        switch (c.o) {
          case 0: bx = xn; by = yn; break;
          case 90: bx = H - 1 - yn; by = xn; break;
          case 180: bx = W - 1 - xn; by = H - 1 - yn; break;
          case 270: bx = yn; by = W - 1 - xn; break;
        }
        TEST_ASSERT_EQUAL(xu, bx);
        TEST_ASSERT_EQUAL(yu, by);
      }
  }
}

static void test_screens_render() {
  FakeDisplay d(792, 272, PixelFormat::MONO1);
  static uint8_t patch[4096];
  Screens s(d, patch, sizeof patch);
  s.show_pairing_code("K7Q-M4R", "http://192.168.1.20:8080");
  TEST_ASSERT_EQUAL_size_t(1, d.presents.size());
  TEST_ASSERT_EQUAL(RefreshMode::Full, d.presents[0]);
  // The code is large and centred: plenty of black in the middle band.
  TEST_ASSERT_TRUE(black_pixels(d, 100, 60, 700, 150) > 5000);
  // Nothing drawn outside the panel margins on the right edge.
  TEST_ASSERT_EQUAL(0, black_pixels(d, 784, 0, 792, 272));
  s.show_provisioning("PixelHub-1A2B", "192.168.4.1");
  TEST_ASSERT_TRUE(black_pixels(d, 0, 0, 792, 272) > 1000);
  s.set_orientation(90);
  s.show_message("Server changed", "The PixelHub server at this address is not the one this display was paired with.");
  TEST_ASSERT_TRUE(black_pixels(d, 0, 0, 792, 272) > 500);
  // Offline notice: a byte-aligned patch at the upright bottom-right.
  s.set_orientation(0);
  s.show_offline_notice("Server unreachable - last update 12:04");
  TEST_ASSERT_EQUAL_size_t(1, d.patches.size());
  const Rect r = d.patches[0];
  TEST_ASSERT_EQUAL(0, r.x % 8);
  TEST_ASSERT_TRUE(r.w % 8 == 0 || r.x + r.w == 792);
  TEST_ASSERT_TRUE(r.x + r.w <= 792 && r.y + r.h <= 272);
  TEST_ASSERT_TRUE(r.y > 200);
  s.set_orientation(270);
  s.show_offline_notice("Server unreachable");
  const Rect q = d.patches[1];
  TEST_ASSERT_EQUAL(0, q.x % 8);
  TEST_ASSERT_TRUE(q.x + q.w <= 792 && q.y + q.h <= 272);
}

static void test_font_dump() {
  // Prints the glyphs as ASCII art so a human can check the font by eye
  // (pio test -v). Also asserts every glyph fits 5x7 and '?' is the fallback.
  for (char c = 0x20; c < 0x7F; ++c) {
    const uint8_t* g = glyph5x7(c);
    for (int col = 0; col < kGlyphW; ++col) TEST_ASSERT_EQUAL(0, g[col] & 0x80);
  }
  TEST_ASSERT_EQUAL_PTR(glyph5x7('?'), glyph5x7('\x01'));
  TEST_ASSERT_EQUAL_PTR(glyph5x7('?'), glyph5x7(static_cast<char>(0xC3)));
  const char* sample = "PixelHub K7Q-M4R 0123456789 abcdefghijklmnopqrstuvwxyz";
  for (int row = 0; row < kGlyphH; ++row) {
    std::string line;
    for (const char* p = sample; *p; ++p) {
      const uint8_t* g = glyph5x7(*p);
      for (int col = 0; col < kGlyphW; ++col) line += (g[col] >> row) & 1 ? '#' : '.';
      line += ' ';
    }
    std::printf("%s\n", line.c_str());
  }
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_next_poll_clamp);
  RUN_TEST(test_failed_wake_backoff);
  RUN_TEST(test_reconnect_backoff_bounds);
  RUN_TEST(test_token_guard);
  RUN_TEST(test_refresh_policy);
  RUN_TEST(test_wake_state_queues);
  RUN_TEST(test_pairing_approved);
  RUN_TEST(test_pairing_terminal_answers);
  RUN_TEST(test_pairing_local_expiry_and_errors);
  RUN_TEST(test_boot_capability_update_checks_identity_and_auth);
  RUN_TEST(test_pull_first_cycle_and_304);
  RUN_TEST(test_pull_partial_then_forced_full);
  RUN_TEST(test_pull_min_refresh_interval);
  RUN_TEST(test_pull_token_revoked);
  RUN_TEST(test_pull_unparseable_401_needs_three_over_ten_minutes);
  RUN_TEST(test_pull_server_down_backoff_and_notice);
  RUN_TEST(test_pull_server_changed);
  RUN_TEST(test_pull_config_version_change);
  RUN_TEST(test_pull_commands);
  RUN_TEST(test_pull_input_before_frame);
  RUN_TEST(test_pull_rejects_bad_frames);
  RUN_TEST(test_pull_rate_limited_frame);
  RUN_TEST(test_pull_rate_limited_other_endpoints);
  RUN_TEST(test_push_session_frames_and_acks);
  RUN_TEST(test_push_session_commands_and_config);
  RUN_TEST(test_push_session_close_codes_and_heartbeat);
  RUN_TEST(test_canvas_orientation_mapping);
  RUN_TEST(test_screens_render);
  RUN_TEST(test_font_dump);
  return UNITY_END();
}
