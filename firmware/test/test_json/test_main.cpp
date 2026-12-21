// JSON message tests: every relevant example in protocol/v1/examples parses
// with the device's strict parsers, and what the device builds equals the
// examples (deep JSON comparison). Built documents are also written to
// .pio/json-out/ so CI can validate them against the JSON Schemas.
#include <unity.h>

#include <cstring>
#include <string>
#include <sys/stat.h>

#include "../helpers/vectors.h"
#include "pixelhub/json.h"
#include "pixelhub/messages.h"
#include "pixelhub/strutil.h"

using namespace pixelhub;
using testutil::example;

void setUp() {}
void tearDown() {}

static char out[16384];

static void dump(const char* name, const char* json, size_t len) {
  ::mkdir(".pio", 0755);
  ::mkdir(".pio/json-out", 0755);
  const std::string path = std::string(".pio/json-out/") + name;
  FILE* f = std::fopen(path.c_str(), "wb");
  if (f) {
    std::fwrite(json, 1, len, f);
    std::fclose(f);
  }
}

// Deep-compare two JSON texts (numbers compared as values).
static void assert_json_equal(const std::string& want, const char* got, size_t got_len) {
  JsonDocument a, b;
  TEST_ASSERT_FALSE(deserializeJson(a, want));
  TEST_ASSERT_FALSE(deserializeJson(b, got, got_len));
  if (a != b) {
    std::string sa, sb;
    serializeJson(a, sa);
    serializeJson(b, sb);
    std::fprintf(stderr, "want: %s\n got: %s\n", sa.c_str(), sb.c_str());
    TEST_FAIL_MESSAGE("JSON documents differ");
  }
}

static Capabilities eink_caps_like_example() {
  Capabilities c;
  copy_str(c.id, sizeof c.id, "esp32s3-7cdfa1b2c3d4");
  c.model = "elecrow-crowpanel-579-epaper";
  c.firmware_version = "0.1.0";
  c.technology = Technology::Eink;
  c.native_width = 792;
  c.native_height = 272;
  c.orientations_mask = 0x0F;
  c.colour = ColourClass::Mono;
  c.pixel_formats[0] = PixelFormat::MONO1;
  c.pixel_format_count = 1;
  c.max_frame_rate = 0.5f;
  c.min_refresh_interval_s = 5;
  c.buttons_mask = button_bit(Button::Menu) | button_bit(Button::Back) | button_bit(Button::Up) |
                   button_bit(Button::Down) | button_bit(Button::Confirm);
  c.partial_refresh = true;
  c.battery = false;  // N1 resolution: the CrowPanel cannot report battery fields
  c.deep_sleep = true;
  c.compression_rle = c.compression_deflate = true;
  c.heap_bytes = 251904;
  c.psram_bytes = 8257536;
  c.largest_block_bytes = 110592;
  c.modes[0] = TransportMode::Pull;
  c.mode_count = 1;
  c.max_message_bytes = 15360;
  c.deflate_window_bits = 15;
  c.range_requests = true;
  return c;
}

static void test_capabilities_matches_example() {
  const Capabilities c = eink_caps_like_example();
  const size_t n = build_capabilities(c, out, sizeof out);
  TEST_ASSERT_TRUE(n > 0);
  assert_json_equal(example("capabilities.eink.json"), out, n);
  const size_t m = build_register_request(c, out, sizeof out);
  TEST_ASSERT_TRUE(m > 0 && m <= 8192);
  assert_json_equal(example("register-request.json"), out, m);
  dump("register-request.json", out, m);
}

static void test_capabilities_lcd_example() {
  Capabilities c;
  copy_str(c.id, sizeof c.id, "esp32s3-3485180a1b2c");
  c.model = "elecrow-crowpanel-50-hmi";
  c.firmware_version = "0.1.0";
  c.technology = Technology::Lcd;
  c.native_width = 800;
  c.native_height = 480;
  c.orientations_mask = 0x05;
  c.colour = ColourClass::Rgb;
  c.pixel_formats[0] = PixelFormat::RGB565;
  c.pixel_format_count = 1;
  c.max_frame_rate = 10;
  c.min_refresh_interval_s = 0;
  c.touch = true;
  c.touch_max_points = 1;
  c.gesture_tap = c.gesture_long_press = c.gesture_swipe = true;
  c.brightness_control = true;
  c.partial_refresh = true;
  c.compression_rle = c.compression_deflate = true;
  c.heap_bytes = 190000;
  c.psram_bytes = 6500000;
  c.largest_block_bytes = 90000;
  c.modes[0] = TransportMode::Push;
  c.modes[1] = TransportMode::Pull;
  c.mode_count = 2;
  c.range_requests = true;
  const size_t n = build_capabilities(c, out, sizeof out);
  TEST_ASSERT_TRUE(n > 0);
  assert_json_equal(example("capabilities.lcd.json"), out, n);
}

static void test_capabilities_rejects_bad_fields() {
  Capabilities c = eink_caps_like_example();
  copy_str(c.id, sizeof c.id, "bad id!");
  TEST_ASSERT_EQUAL_size_t(0, build_capabilities(c, out, sizeof out));
  c = eink_caps_like_example();
  c.firmware_version = "v1";
  TEST_ASSERT_EQUAL_size_t(0, build_capabilities(c, out, sizeof out));
  c = eink_caps_like_example();
  c.native_width = 5000;
  TEST_ASSERT_EQUAL_size_t(0, build_capabilities(c, out, sizeof out));
  c = eink_caps_like_example();
  TEST_ASSERT_EQUAL_size_t(0, build_capabilities(c, out, 100));  // buffer too small
}

static void test_register_response_example() {
  const std::string j = example("register-response.json");
  RegisterResponse r;
  TEST_ASSERT_TRUE(parse_register_response(j.data(), j.size(), r));
  TEST_ASSERT_EQUAL_STRING("pr_4Jx9Qb2LmV7sTz1K", r.pairing_id);
  TEST_ASSERT_EQUAL_STRING("K7Q-M4R", r.code);
  TEST_ASSERT_EQUAL_UINT32(600, r.expires_in_s);
  TEST_ASSERT_EQUAL_UINT32(5, r.poll_interval_s);
  TEST_ASSERT_EQUAL_STRING("srv_8f3a2c71d94b4e06", r.server_id);
  // Field validation.
  const char* bad[] = {
      R"({"pairing_id":"pr_short","code":"K7Q-M4R","poll_secret":"EkxV9eLOKGBmPvmvUxL3AZE6gbcJPXYAnYObzCucR1U","expires_in_s":600,"poll_interval_s":5,"server_id":"srv_8f3a2c71d94b4e06"})",
      R"({"pairing_id":"pr_4Jx9Qb2LmV7sTz1K","code":"K0Q-M4R","poll_secret":"EkxV9eLOKGBmPvmvUxL3AZE6gbcJPXYAnYObzCucR1U","expires_in_s":600,"poll_interval_s":5,"server_id":"srv_8f3a2c71d94b4e06"})",
      R"({"pairing_id":"pr_4Jx9Qb2LmV7sTz1K","code":"K7Q-M4R","poll_secret":"short","expires_in_s":600,"poll_interval_s":5,"server_id":"srv_8f3a2c71d94b4e06"})",
      R"({"pairing_id":"pr_4Jx9Qb2LmV7sTz1K","code":"K7Q-M4R","poll_secret":"EkxV9eLOKGBmPvmvUxL3AZE6gbcJPXYAnYObzCucR1U","expires_in_s":0,"poll_interval_s":5,"server_id":"srv_8f3a2c71d94b4e06"})",
      R"({"pairing_id":"pr_4Jx9Qb2LmV7sTz1K","code":"K7Q-M4R","poll_secret":"EkxV9eLOKGBmPvmvUxL3AZE6gbcJPXYAnYObzCucR1U","expires_in_s":600,"poll_interval_s":5,"server_id":"srv_XYZ"})",
      R"([1,2,3])",
      R"({"pairing_id":)",
  };
  for (const char* b : bad) TEST_ASSERT_FALSE_MESSAGE(parse_register_response(b, std::strlen(b), r), b);
}

static void test_pairing_status_examples() {
  PairingStatus p;
  std::string j = example("pairing-status.pending.json");
  TEST_ASSERT_TRUE(parse_pairing_status(j.data(), j.size(), p));
  TEST_ASSERT_EQUAL(PairingStatus::Kind::Pending, p.kind);
  TEST_ASSERT_EQUAL_UINT32(540, p.expires_in_s);
  j = example("pairing-status.approved.json");
  TEST_ASSERT_TRUE(parse_pairing_status(j.data(), j.size(), p));
  TEST_ASSERT_EQUAL(PairingStatus::Kind::Approved, p.kind);
  TEST_ASSERT_EQUAL_STRING("phd1_JsvW2HoGsXp5T3XbIV_v6uoHymX-8GEGNFTB4d2hkdo", p.token);
  TEST_ASSERT_TRUE(is_device_token(p.token));
  TEST_ASSERT_EQUAL_STRING("Hallway e-paper", p.name);
  // A token with a CR/LF (header injection) or wrong length is refused.
  const char* evil =
      "{\"status\":\"approved\",\"token\":\"phd1_JsvW2HoGsXp5T3XbIV_v6uoHymX-8GEGNFTB4d2h\\r\\nX: y\","
      "\"device_key\":\"dev_5c1e9a\",\"name\":\"x\",\"server_id\":\"srv_8f3a2c71d94b4e06\"}";
  TEST_ASSERT_FALSE(parse_pairing_status(evil, std::strlen(evil), p));
  const char* unknown = R"({"status":"maybe"})";
  TEST_ASSERT_FALSE(parse_pairing_status(unknown, std::strlen(unknown), p));
}

static void test_error_and_info_examples() {
  ErrorBody e;
  std::string j = example("error.json");
  TEST_ASSERT_TRUE(parse_error_body(j.data(), j.size(), e));
  TEST_ASSERT_EQUAL_STRING("token_revoked", e.code);
  const char* rl = R"({"detail":"slow down","code":"rate_limited","retry_after_s":30})";
  TEST_ASSERT_TRUE(parse_error_body(rl, std::strlen(rl), e));
  TEST_ASSERT_TRUE(e.has_retry_after);
  TEST_ASSERT_EQUAL_UINT32(30, e.retry_after_s);
  const char* html = "<html>captive portal</html>";
  TEST_ASSERT_FALSE(parse_error_body(html, std::strlen(html), e));
  ServerInfo i;
  j = example("info.json");
  TEST_ASSERT_TRUE(parse_server_info(j.data(), j.size(), i));
  TEST_ASSERT_EQUAL_STRING("srv_8f3a2c71d94b4e06", i.server_id);
  TEST_ASSERT_TRUE(i.speaks_v1);
  TEST_ASSERT_TRUE(i.pairing_open);
  TEST_ASSERT_TRUE(i.has_time);
  int64_t t;
  TEST_ASSERT_TRUE(parse_rfc3339("2026-11-29T12:00:00Z", t));
  TEST_ASSERT_EQUAL_INT64(t, i.time_epoch_s);
}

static void test_config_example() {
  const std::string j = example("config.eink.json");
  DeviceConfig c;
  TEST_ASSERT_TRUE(parse_config(j.data(), j.size(), c));
  TEST_ASSERT_EQUAL_UINT32(3, c.config_version);
  TEST_ASSERT_EQUAL_STRING("Hallway e-paper", c.name);
  TEST_ASSERT_EQUAL(TransportMode::Pull, c.mode);
  TEST_ASSERT_EQUAL_UINT16(90, c.orientation);
  TEST_ASSERT_EQUAL_INT16(-1, c.brightness);
  TEST_ASSERT_EQUAL(PixelFormat::MONO1, c.pixel_format);
  TEST_ASSERT_EQUAL(Compression::Deflate, c.compression);
  TEST_ASSERT_EQUAL_UINT32(300, c.poll_interval_s);
  TEST_ASSERT_EQUAL_UINT16(20, c.full_refresh_every);
  TEST_ASSERT_EQUAL(SleepPolicy::DeepSleep, c.sleep_policy);
  TEST_ASSERT_TRUE(c.has_quiet);
  TEST_ASSERT_EQUAL_UINT16(23 * 60, c.quiet_start_min);
  TEST_ASSERT_EQUAL_UINT16(6 * 60 + 30, c.quiet_end_min);
  TEST_ASSERT_EQUAL_UINT32(3600, c.quiet_poll_interval_s);
  TEST_ASSERT_TRUE(c.has_next_offset_change);
  TEST_ASSERT_EQUAL_UINT8(1, c.command_count);
  TEST_ASSERT_EQUAL_STRING("c12", c.commands[0].id);
  TEST_ASSERT_EQUAL(CommandKind::Identify, c.commands[0].kind);
  TEST_ASSERT_EQUAL_UINT16(10, c.commands[0].duration_s);
  TEST_ASSERT_FALSE(c.commands[0].test_pattern);
  // ws.config wraps the same document.
  const std::string w = example("ws.config.json");
  WsMessage m;
  DeviceConfig c2;
  TEST_ASSERT_EQUAL(WsType::Config, parse_ws_text(w.data(), w.size(), m, c2));
  TEST_ASSERT_EQUAL_UINT32(3, c2.config_version);
}

static std::string replace(std::string s, const std::string& from, const std::string& to) {
  const size_t p = s.find(from);
  TEST_ASSERT_TRUE_MESSAGE(p != std::string::npos, from.c_str());
  return s.replace(p, from.size(), to);
}

static void test_config_validation() {
  const std::string base = example("config.eink.json");
  DeviceConfig c;
  c.config_version = 77;  // must stay untouched on failure
  const std::pair<const char*, const char*> bad[] = {
      {"\"config_version\": 3", "\"config_version\": 0"},
      {"\"mode\": \"pull\"", "\"mode\": \"carrier-pigeon\""},
      {"\"orientation\": 90", "\"orientation\": 45"},
      {"\"brightness\": null", "\"brightness\": 101"},
      {"\"pixel_format\": \"MONO1\"", "\"pixel_format\": \"CMYK\""},
      {"\"deflate_window_bits\": 15", "\"deflate_window_bits\": 16"},
      {"\"poll_interval_s\": 300", "\"poll_interval_s\": 0"},
      {"\"poll_interval_s\": 300", "\"poll_interval_s\": \"300\""},
      {"\"full_refresh_every\": 20", "\"full_refresh_every\": 0"},
      {"\"start\": \"23:00\"", "\"start\": \"25:00\""},
      {"\"server_time\": \"2026-11-29T12:00:00Z\"", "\"server_time\": \"yesterday\""},
      {"\"heartbeat_s\": 20", "\"heartbeat_s\": 1"},
      {"\"brightness\": null,", ""},  // required nullable field missing
      {"\"id\": \"c12\"", "\"id\": \"c 12\""},
      {"\"name\": \"Hallway e-paper\"", "\"name\": \"bell\\u0007\""},
  };
  for (const auto& b : bad) {
    const std::string j = replace(base, b.first, b.second);
    TEST_ASSERT_FALSE_MESSAGE(parse_config(j.data(), j.size(), c), b.second);
    TEST_ASSERT_EQUAL_UINT32(77, c.config_version);
  }
  // Unknown members and unknown command names are fine (§1.4, §10.2).
  std::string ok = replace(base, "\"heartbeat_s\": 20", "\"heartbeat_s\": 20, \"future\": {\"x\": [1,2]}");
  ok = replace(ok, "\"command\": \"identify\"", "\"command\": \"self_destruct\"");
  TEST_ASSERT_TRUE(parse_config(ok.data(), ok.size(), c));
  TEST_ASSERT_EQUAL(CommandKind::Unknown, c.commands[0].kind);
  // Nesting deeper than 8 is refused.
  std::string deep = replace(base, "\"heartbeat_s\": 20",
                             "\"heartbeat_s\": 20, \"d\": [[[[[[[[[[1]]]]]]]]]]");
  TEST_ASSERT_FALSE(parse_config(deep.data(), deep.size(), c));
  // Over the 16 KiB limit: refused unread.
  std::string big = replace(base, "\"heartbeat_s\": 20",
                            "\"heartbeat_s\": 20, \"pad\": \"" + std::string(16500, 'x') + "\"");
  TEST_ASSERT_FALSE(parse_config(big.data(), big.size(), c));
  // Just under the limit still parses within the bounded arena.
  std::string large = replace(base, "\"heartbeat_s\": 20",
                              "\"heartbeat_s\": 20, \"pad\": \"" +
                                  std::string(16384 - base.size() - 32, 'x') + "\"");
  TEST_ASSERT_TRUE(large.size() <= 16384);
  TEST_ASSERT_TRUE(parse_config(large.data(), large.size(), c));
  TEST_ASSERT_TRUE(json_arena().high_water() <= 24576);
}

static void test_status_matches_example() {
  CommandDone done[1];
  copy_str(done[0].id, sizeof done[0].id, "c12");
  done[0].result = CommandResult::Ok;
  StatusError err[1];
  err[0].uptime_s = 3;
  copy_str(err[0].code, sizeof err[0].code, "wifi_retry");
  copy_str(err[0].message, sizeof err[0].message, "AP not found, retry 1");
  StatusReport s;
  s.frame_id_shown = 42;
  copy_str(s.etag_shown, sizeof s.etag_shown, "\"f-3a7bd3e2360a3d29\"");
  s.firmware_version = "0.1.0";
  s.uptime_s = 12;
  s.wake_reason = WakeReason::Timer;
  s.has_boot_count = true;
  s.boot_count = 311;
  s.has_rssi = true;
  s.rssi_dbm = -61;
  s.has_battery = false;  // example (after N1): battery fields null
  s.free_heap_bytes = 201234;
  s.has_min_free_heap = true;
  s.min_free_heap_bytes = 180002;
  s.has_psram = true;
  s.free_psram_bytes = 8100000;
  s.done = done;
  s.done_count = 1;
  s.errors = err;
  s.error_count = 1;
  size_t n = build_status(s, out, sizeof out);
  TEST_ASSERT_TRUE(n > 0);
  assert_json_equal(example("status.json"), out, n);
  n = build_ws_status(s, out, sizeof out);
  assert_json_equal(example("ws.status.json"), out, n);
  // With battery values they are sent as numbers.
  s.has_battery = true;
  s.battery_mv = 3912;
  s.battery_pct = 78;
  n = build_status(s, out, sizeof out);
  {
    JsonDocument b;
    deserializeJson(b, out, n);
    TEST_ASSERT_EQUAL(3912, b["battery_mv"].as<int>());
    TEST_ASSERT_FALSE(b["charging"].as<bool>());
  }
  // CrowPanel: no battery ADC -> battery fields null.
  s.has_battery = false;
  n = build_status(s, out, sizeof out);
  dump("status.no-battery.json", out, n);
  JsonDocument d;
  deserializeJson(d, out, n);
  TEST_ASSERT_TRUE(d["battery_mv"].isNull());
  TEST_ASSERT_TRUE(d["battery_pct"].isNull());
  TEST_ASSERT_TRUE(d["charging"].isNull());
  // Invalid error codes are dropped, not sent.
  copy_str(err[0].code, sizeof err[0].code, "Bad Code");
  n = build_status(s, out, sizeof out);
  d.clear();
  deserializeJson(d, out, n);
  TEST_ASSERT_EQUAL_size_t(0, d["errors"].size());
}

static void test_input_matches_example() {
  InputEvent ev[4];
  ev[0].kind = InputKind::Tap;
  ev[0].x = 400;
  ev[0].y = 240;
  ev[0].t_ms = 123456;
  ev[1].kind = InputKind::Swipe;
  ev[1].direction = SwipeDir::Left;
  ev[1].x = 700;
  ev[1].y = 240;
  ev[1].x_end = 120;
  ev[1].y_end = 252;
  ev[1].t_ms = 124001;
  ev[2].kind = InputKind::Button;
  ev[2].button = Button::Confirm;
  ev[2].action = ButtonAction::Press;
  ev[2].t_ms = 125000;
  ev[3].kind = InputKind::Action;
  ev[3].action_name = ActionName::Next;
  ev[3].t_ms = 125100;
  size_t n = build_input(ev, 4, out, sizeof out);
  TEST_ASSERT_TRUE(n > 0);
  assert_json_equal(example("input.json"), out, n);
  dump("input.json", out, n);
  TEST_ASSERT_EQUAL_size_t(0, build_input(ev, 0, out, sizeof out));
  InputEvent many[33];
  TEST_ASSERT_EQUAL_size_t(0, build_input(many, 33, out, sizeof out));
  n = build_input(many, 32, out, sizeof out);
  TEST_ASSERT_TRUE(n > 0 && n <= 4096);
  InputEvent tap;
  tap.kind = InputKind::Tap;
  tap.x = 12;
  tap.y = 470;
  tap.t_ms = 9000;
  n = build_ws_input(&tap, 1, out, sizeof out);
  assert_json_equal(example("ws.input.json"), out, n);
}

static void test_ws_messages() {
  WsHello h;
  h.firmware_version = "0.1.0";
  h.last_frame_id = 41;
  h.config_version = 3;
  h.credits = 1;
  h.max_message_bytes = 15360;
  size_t n = build_ws_hello(h, out, sizeof out);
  assert_json_equal(example("ws.hello.json"), out, n);
  n = build_ws_ack(42, "shown", nullptr, out, sizeof out);
  assert_json_equal(example("ws.ack.json"), out, n);
  n = build_ws_ack(43, "error", "crc_mismatch", out, sizeof out);
  assert_json_equal(example("ws.ack-error.json"), out, n);
  n = build_ws_command_result("c13", CommandResult::Ok, out, sizeof out);
  assert_json_equal(example("ws.command-result.json"), out, n);

  WsMessage m;
  DeviceConfig cfg;
  std::string j = example("ws.welcome.json");
  TEST_ASSERT_EQUAL(WsType::Welcome, parse_ws_text(j.data(), j.size(), m, cfg));
  TEST_ASSERT_EQUAL_UINT16(20, m.welcome.heartbeat_s);
  TEST_ASSERT_EQUAL_UINT16(15, m.welcome.ack_timeout_s);
  TEST_ASSERT_EQUAL_UINT32(15360, m.welcome.max_message_bytes);
  j = example("ws.command.json");
  TEST_ASSERT_EQUAL(WsType::Command, parse_ws_text(j.data(), j.size(), m, cfg));
  TEST_ASSERT_EQUAL(CommandKind::SetBrightness, m.command.kind);
  TEST_ASSERT_EQUAL_INT16(40, m.command.value);
  j = example("ws.error.json");
  TEST_ASSERT_EQUAL(WsType::Error, parse_ws_text(j.data(), j.size(), m, cfg));
  TEST_ASSERT_EQUAL_STRING("protocol_error", m.error_code);
  const char* unknown = R"({"type":"future_thing","x":1})";
  TEST_ASSERT_EQUAL(WsType::Unknown, parse_ws_text(unknown, std::strlen(unknown), m, cfg));
  const char* notjson = "\x01\x02garbage";
  TEST_ASSERT_EQUAL(WsType::Invalid, parse_ws_text(notjson, std::strlen(notjson), m, cfg));
}

static void test_string_validators() {
  TEST_ASSERT_TRUE(is_frame_etag("\"f-3a7bd3e2360a3d29\""));
  TEST_ASSERT_FALSE(is_frame_etag("f-3a7bd3e2360a3d29"));
  TEST_ASSERT_FALSE(is_frame_etag("\"a\r\nb\""));
  TEST_ASSERT_FALSE(is_frame_etag(("\"" + std::string(70, 'a') + "\"").c_str()));
  TEST_ASSERT_TRUE(is_semver("0.1.0"));
  TEST_ASSERT_TRUE(is_semver("1.2.3-rc.1"));
  TEST_ASSERT_TRUE(is_semver("1.2.3+abc"));
  // Full SemVer since the N6 resolution.
  TEST_ASSERT_TRUE(is_semver("1.2.3-rc.1+abc.5"));
  TEST_ASSERT_FALSE(is_semver("1.2.3+abc-rc+x"));
  TEST_ASSERT_FALSE(is_semver("1.2.3-+x"));
  TEST_ASSERT_FALSE(is_semver("1.2.3-rc_1"));
  TEST_ASSERT_FALSE(is_semver("1.2"));
  TEST_ASSERT_FALSE(is_semver("1.2.3-"));
  TEST_ASSERT_TRUE(is_clean_utf8("Küche", 64));
  TEST_ASSERT_FALSE(is_clean_utf8("\xC3", 64));
  TEST_ASSERT_FALSE(is_clean_utf8("\xC0\xAF", 64));  // overlong
  uint32_t u;
  TEST_ASSERT_TRUE(parse_u32("4294967295", u));
  TEST_ASSERT_FALSE(parse_u32("4294967296", u));
  TEST_ASSERT_FALSE(parse_u32("-1", u));
  TEST_ASSERT_FALSE(parse_u32(" 1", u));
  TEST_ASSERT_TRUE(parse_hex32_lower("1c0ffee5", u));
  TEST_ASSERT_EQUAL_HEX32(0x1c0ffee5, u);
  TEST_ASSERT_FALSE(parse_hex32_lower("1C0FFEE5", u));
  int64_t t;
  TEST_ASSERT_TRUE(parse_rfc3339("1970-01-01T00:00:00Z", t));
  TEST_ASSERT_EQUAL_INT64(0, t);
  TEST_ASSERT_TRUE(parse_rfc3339("2026-11-29T13:00:00.250+01:00", t));
  int64_t t2;
  parse_rfc3339("2026-11-29T12:00:00Z", t2);
  TEST_ASSERT_EQUAL_INT64(t2, t);
  TEST_ASSERT_FALSE(parse_rfc3339("2026-13-29T12:00:00Z", t));
  char hhmm[6];
  format_hhmm(t2, 3600, hhmm);
  TEST_ASSERT_EQUAL_STRING("13:00", hhmm);
  format_hhmm(t2, -13 * 3600, hhmm);
  TEST_ASSERT_EQUAL_STRING("23:00", hhmm);
}

static void test_base_url() {
  char u[129];
  TEST_ASSERT_TRUE(normalise_base_url("http://192.168.1.20:8080/", u, sizeof u));
  TEST_ASSERT_EQUAL_STRING("http://192.168.1.20:8080", u);
  TEST_ASSERT_TRUE(normalise_base_url("http://pixelhub.local", u, sizeof u));
  TEST_ASSERT_EQUAL_STRING("http://pixelhub.local", u);
  const char* bad[] = {"https://x:1", "ftp://x", "http://", "http://x:0", "http://x:70000",
                       "http://x:80/api", "http://user@x", "http://x?y", "http://a b",
                       "http://x:", "http://:80", "pixelhub.local:8080"};
  for (const char* b : bad) TEST_ASSERT_FALSE_MESSAGE(normalise_base_url(b, u, sizeof u), b);
  TEST_ASSERT_FALSE(normalise_base_url("http://pixelhub.local:8080", u, 10));
}

static void test_json_fuzz() {
  // Random mutations of every example must never crash a parser.
  const char* files[] = {"config.eink.json", "register-response.json", "pairing-status.approved.json",
                         "pairing-status.pending.json", "error.json", "info.json", "ws.welcome.json",
                         "ws.command.json", "ws.config.json"};
  uint32_t seed = 7;
  for (const char* f : files) {
    const std::string base = example(f);
    for (int i = 0; i < 1500; ++i) {
      std::string s = base;
      seed = seed * 1103515245u + 12345u;
      const size_t pos = (seed >> 8) % s.size();
      s[pos] = static_cast<char>(seed >> 24);
      if (i % 3 == 0) s.resize(pos);
      DeviceConfig c;
      RegisterResponse r;
      PairingStatus p;
      ErrorBody e;
      ServerInfo info;
      WsMessage m;
      (void)parse_config(s.data(), s.size(), c);
      (void)parse_register_response(s.data(), s.size(), r);
      (void)parse_pairing_status(s.data(), s.size(), p);
      (void)parse_error_body(s.data(), s.size(), e);
      (void)parse_server_info(s.data(), s.size(), info);
      (void)parse_ws_text(s.data(), s.size(), m, c);
    }
  }
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_capabilities_matches_example);
  RUN_TEST(test_capabilities_lcd_example);
  RUN_TEST(test_capabilities_rejects_bad_fields);
  RUN_TEST(test_register_response_example);
  RUN_TEST(test_pairing_status_examples);
  RUN_TEST(test_error_and_info_examples);
  RUN_TEST(test_config_example);
  RUN_TEST(test_config_validation);
  RUN_TEST(test_status_matches_example);
  RUN_TEST(test_input_matches_example);
  RUN_TEST(test_ws_messages);
  RUN_TEST(test_string_validators);
  RUN_TEST(test_base_url);
  RUN_TEST(test_json_fuzz);
  return UNITY_END();
}
