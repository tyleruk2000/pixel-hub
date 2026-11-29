// Push mode (§6) and touch (§9) logic for the LCD board: the push session
// against a scripted server that honours credits (latest wins, one frame in
// flight), region updates incl. deflate into non-full-row regions through the
// window buffer, reconnect and resume, the stale-image signal, oversized
// messages, input queueing, and the gesture recogniser with synthetic traces.
#include <unity.h>

#include <cstring>
#include <deque>
#include <memory>
#include <string>
#include <vector>

#include "../helpers/fakes.h"
#include "../helpers/vectors.h"
#include "miniz.h"
#include "pixelhub/crc32.h"
#include "pixelhub/frame_header.h"
#include "pixelhub/gesture.h"
#include "pixelhub/push_session.h"
#include "pixelhub/screens.h"
#include "pixelhub/strutil.h"

using namespace pixelhub;
using namespace fakes;

void setUp() {}
void tearDown() {}

static uint8_t g_window[32768];

// ---- Scripted server ----------------------------------------------------------

using Msg = std::vector<uint8_t>;

static std::vector<Msg> load_seq(const char* prefix, int count) {
  std::vector<Msg> v;
  for (int i = 0; i < count; ++i) {
    char name[80];
    std::snprintf(name, sizeof name, "%s.%02d.bin", prefix, i);
    v.push_back(testutil::vec(name));
  }
  return v;
}

// A region update as one message: rect filled with `colour` (RGB565).
static Msg make_region(uint32_t frame_id, Rect r, uint16_t colour, Compression c) {
  std::vector<uint8_t> raw(static_cast<size_t>(r.w) * r.h * 2);
  for (size_t i = 0; i < raw.size(); i += 2) rgb565_write_be(&raw[i], colour);
  std::vector<uint8_t> payload = raw;
  if (c == Compression::Deflate) {
    mz_ulong n = mz_compressBound(static_cast<mz_ulong>(raw.size()));
    payload.assign(n, 0);
    TEST_ASSERT_EQUAL(MZ_OK, mz_compress2(payload.data(), &n, raw.data(), static_cast<mz_ulong>(raw.size()), 6));
    payload.resize(n);
  }
  FrameHeader h;
  h.type = FrameType::Region;
  h.flags = frame_flags::kFirst | frame_flags::kLast;
  h.format = PixelFormat::RGB565;
  h.compression = c;
  h.frame_id = frame_id;
  h.x = r.x;
  h.y = r.y;
  h.w = r.w;
  h.h = r.h;
  h.payload_length = static_cast<uint32_t>(payload.size());
  h.crc32 = Crc32::compute(raw.data(), raw.size());
  Msg m(kFrameHeaderLen);
  encode_frame_header(h, m.data());
  m.insert(m.end(), payload.begin(), payload.end());
  return m;
}

struct PushServer {
  std::deque<std::vector<Msg>> pending;  // frames (each a list of chunk messages)
  int credits = 0;
  bool welcomed = false;
  std::vector<uint32_t> acked_shown, acked_error;
  std::vector<std::string> ack_codes;
  JsonDocument hello;
  int inputs = 0;
  int frames_sent = 0;

  // Read what the device sent since last time.
  void consume(FakeWs& ws, size_t& cursor) {
    for (; cursor < ws.sent.size(); ++cursor) {
      JsonDocument d;
      TEST_ASSERT_FALSE(deserializeJson(d, ws.sent[cursor]));
      const std::string type = d["type"] | "";
      if (type == "hello") {
        hello = d;
        credits = d["credits"] | 1;
      } else if (type == "ack") {
        ++credits;
        if (std::string(d["result"] | "") == "shown") acked_shown.push_back(d["frame_id"]);
        else {
          acked_error.push_back(d["frame_id"]);
          ack_codes.push_back(d["error"] | "");
        }
      } else if (type == "input") {
        inputs += static_cast<int>(d["events"].size());
      }
    }
  }
  // Send as many whole frames as credits allow (§6.6: never start a frame
  // without a credit; never interleave).
  void pump(PushSession& s, FakeWs& ws, size_t& cursor, uint32_t now) {
    consume(ws, cursor);
    while (credits > 0 && !pending.empty()) {
      --credits;
      ++frames_sent;
      for (const Msg& m : pending.front()) s.on_binary(m.data(), m.size(), now);
      pending.pop_front();
      consume(ws, cursor);
    }
  }
};

struct Rig {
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
  PushServer server;
  size_t cursor = 0;
  Rig() {
    copy_str(caps.id, sizeof caps.id, "esp32s3-aabbccddeeff");
    caps.model = "elecrow-crowpanel-50-hmi";
    caps.firmware_version = "0.1.0";
    caps.native_width = 128;
    caps.native_height = 64;
    caps.partial_refresh = true;
    caps.max_message_bytes = 4096;
    state.reset();
    clock.set_wall_time(1795953600);  // 2026-11-29T12:00:00Z
  }
  void connect(uint32_t now) {
    s.on_open(now);
    server.consume(ws, cursor);
    const std::string w =
        R"({"type":"welcome","protocol":1,"server_id":"srv_8f3a2c71d94b4e06","session_id":"ws_1","heartbeat_s":20,"ack_timeout_s":15,"credits":1,"max_message_bytes":4096})";
    s.on_text(w.data(), w.size(), now);
    server.consume(ws, cursor);
  }
};

static void test_session_with_credits_and_regions() {
  auto owner = std::make_unique<Rig>();
  Rig& r = *owner;
  r.connect(0);
  TEST_ASSERT_EQUAL(1, r.server.credits);
  TEST_ASSERT_TRUE(r.server.hello["last_frame_id"].isNull());
  // Keyframe 1, region 2 (rle), keyframe 7 (deflate), then a deflate region
  // that is not whole rows (needs the window buffer).
  r.server.pending.push_back(load_seq("push.keyframe.rgb565.none", 5));
  r.server.pending.push_back({testutil::vec("push.region.rgb565.rle.00.bin")});
  r.server.pending.push_back(load_seq("push.keyframe.rgb565.deflate", 4));
  r.server.pending.push_back({make_region(8, Rect{40, 20, 24, 10}, 0x1234, Compression::Deflate)});
  r.decoder.set_window_buffer(g_window, sizeof g_window);
  for (int i = 0; i < 10; ++i) r.server.pump(r.s, r.ws, r.cursor, static_cast<uint32_t>(100 + i));
  TEST_ASSERT_EQUAL(4, r.server.frames_sent);
  const std::vector<uint32_t> want = {1, 2, 7, 8};
  TEST_ASSERT_TRUE(r.server.acked_shown == want);  // each frame acked once, in order
  TEST_ASSERT_TRUE(r.server.acked_error.empty());
  // Regions were presented as rectangles, keyframes whole.
  TEST_ASSERT_EQUAL_size_t(2, r.display.rects.size());
  TEST_ASSERT_EQUAL(16, r.display.rects[0].x);
  TEST_ASSERT_EQUAL(32, r.display.rects[0].w);
  TEST_ASSERT_EQUAL(40, r.display.rects[1].x);
  // Pixels: inside the deflate region 0x1234, the rest as keyframe 7.
  const auto base = testutil::vec("128x64.rgb565.bin");
  for (uint32_t y = 0; y < 64; ++y)
    for (uint32_t x = 0; x < 128; ++x) {
      const size_t o = y * 256 + x * 2;
      const bool in = x >= 40 && x < 64 && y >= 20 && y < 30;
      if (in) TEST_ASSERT_EQUAL_HEX16(0x1234, rgb565_read_be(&r.display.fb[o]));
      else TEST_ASSERT_EQUAL_HEX16(rgb565_read_be(&base[o]), rgb565_read_be(&r.display.fb[o]));
    }
}

static void test_region_deflate_without_window_buffer() {
  auto owner = std::make_unique<Rig>();
  Rig& r = *owner;
  r.decoder.set_window_buffer(nullptr, 0);
  r.connect(0);
  r.server.pending.push_back(load_seq("push.keyframe.rgb565.none", 5));
  r.server.pending.push_back({make_region(2, Rect{8, 8, 16, 8}, 0xFFFF, Compression::Deflate)});
  // A full-row deflate region needs no window buffer.
  r.server.pending.push_back({make_region(3, Rect{0, 10, 128, 4}, 0x0000, Compression::Deflate)});
  for (int i = 0; i < 5; ++i) r.server.pump(r.s, r.ws, r.cursor, 10);
  TEST_ASSERT_EQUAL_size_t(2, r.server.acked_shown.size());
  TEST_ASSERT_EQUAL_size_t(1, r.server.acked_error.size());
  TEST_ASSERT_EQUAL_UINT32(2, r.server.acked_error[0]);
  TEST_ASSERT_EQUAL_STRING("out_of_memory", r.server.ack_codes[0].c_str());
}

static void test_reconnect_and_resume() {
  auto owner = std::make_unique<Rig>();
  Rig& r = *owner;
  r.connect(0);
  r.server.pending.push_back(load_seq("push.keyframe.rgb565.deflate", 4));
  r.server.pump(r.s, r.ws, r.cursor, 10);
  TEST_ASSERT_EQUAL_size_t(1, r.server.acked_shown.size());
  // Connection drops mid-frame: the half frame is discarded.
  auto kf = load_seq("push.keyframe.rgb565.none", 5);
  r.s.on_binary(kf[0].data(), kf[0].size(), 20);
  TEST_ASSERT_EQUAL(PushAction::Reconnect, r.s.on_close(1006, 30));
  TEST_ASSERT_FALSE(r.s.ready());
  // Stale signal: not before 15 s, exactly once after.
  TEST_ASSERT_FALSE(r.s.take_stale_notice(30 + 14000));
  TEST_ASSERT_TRUE(r.s.take_stale_notice(30 + 15000));
  TEST_ASSERT_FALSE(r.s.take_stale_notice(30 + 60000));
  TEST_ASSERT_TRUE(r.s.has_last_frame_time());
  // Resume: hello reports the last frame; the server always starts with a
  // keyframe (§6.2), which replaces the stale image.
  PushServer fresh;
  r.server = fresh;
  r.connect(70000);
  TEST_ASSERT_EQUAL_UINT32(7, r.server.hello["last_frame_id"].as<uint32_t>());
  r.server.pending.push_back(kf);
  r.server.pump(r.s, r.ws, r.cursor, 70010);
  TEST_ASSERT_EQUAL_size_t(1, r.server.acked_shown.size());
  TEST_ASSERT_EQUAL_UINT32(1, r.server.acked_shown[0]);
  TEST_ASSERT_TRUE(r.display.fb == testutil::vec("128x64.rgb565.bin"));
  // A later outage can raise the stale signal again.
  r.s.on_close(1000, 80000);
  TEST_ASSERT_TRUE(r.s.take_stale_notice(96000));
}

static void test_oversized_and_inputs() {
  auto owner = std::make_unique<Rig>();
  Rig& r = *owner;
  // Input while disconnected is queued, then sent after welcome.
  InputEvent tap;
  tap.kind = InputKind::Tap;
  tap.x = 5;
  tap.y = 6;
  TEST_ASSERT_FALSE(r.s.send_input(&tap, 1));
  TEST_ASSERT_EQUAL_size_t(1, r.state.inputs.size());
  r.connect(0);
  TEST_ASSERT_EQUAL(1, r.server.inputs);
  TEST_ASSERT_EQUAL_size_t(0, r.state.inputs.size());
  TEST_ASSERT_TRUE(r.s.send_input(&tap, 1));
  r.server.consume(r.ws, r.cursor);
  TEST_ASSERT_EQUAL(2, r.server.inputs);
  // A message over max_message_bytes: acked too_large from its header.
  Msg big = load_seq("push.keyframe.rgb565.none", 1)[0];
  big.resize(5000, 0);
  r.s.on_oversized(big.data(), 64, 10);
  r.server.consume(r.ws, r.cursor);
  TEST_ASSERT_EQUAL_size_t(1, r.server.acked_error.size());
  TEST_ASSERT_EQUAL_STRING("too_large", r.server.ack_codes[0].c_str());
  r.s.on_binary(big.data(), big.size(), 11);  // same via on_binary
  r.server.consume(r.ws, r.cursor);
  TEST_ASSERT_EQUAL_STRING("too_large", r.server.ack_codes[1].c_str());
}

static void test_brightness_from_config_and_command() {
  auto owner = std::make_unique<Rig>();
  Rig& r = *owner;
  r.caps.brightness_control = true;
  r.connect(0);
  std::string cfg = testutil::example("ws.config.json");
  const size_t p = cfg.find("\"brightness\": null");
  TEST_ASSERT_TRUE(p != std::string::npos);
  cfg.replace(p, std::strlen("\"brightness\": null"), "\"brightness\": 55");
  r.s.on_text(cfg.data(), cfg.size(), 5);
  TEST_ASSERT_EQUAL(55, r.display.brightness);
  const char* cmd = R"({"type":"command","id":"b1","command":"set_brightness","value":0})";
  r.s.on_text(cmd, std::strlen(cmd), 6);
  TEST_ASSERT_EQUAL(0, r.display.brightness);
}

// ---- HUB75: negotiated format, compact LED screens ------------------------------

// Split into chunk messages of at most `max` bytes (§6.5).
static std::vector<Msg> make_keyframe_rgb888(uint32_t id, size_t max) {
  const auto raw = testutil::vec("128x64.rgb888.bin");
  FrameHeader h;
  h.type = FrameType::Keyframe;
  h.flags = frame_flags::kFirst | frame_flags::kLast;
  h.format = PixelFormat::RGB888;
  h.frame_id = id;
  h.w = 128;
  h.h = 64;
  h.payload_length = static_cast<uint32_t>(raw.size());
  h.crc32 = Crc32::compute(raw.data(), raw.size());
  std::vector<Msg> out;
  const size_t per = max - kFrameHeaderLen;
  for (size_t off = 0; off < raw.size(); off += per) {
    const size_t n = std::min(per, raw.size() - off);
    h.flags = static_cast<uint8_t>((off == 0 ? frame_flags::kFirst : 0) |
                                   (off + n == raw.size() ? frame_flags::kLast : 0));
    h.chunk_offset = static_cast<uint32_t>(off);
    Msg m(kFrameHeaderLen);
    encode_frame_header(h, m.data());
    m.insert(m.end(), raw.begin() + static_cast<long>(off), raw.begin() + static_cast<long>(off + n));
    out.push_back(m);
  }
  return out;
}

static void test_server_chosen_pixel_format() {
  auto owner = std::make_unique<Rig>();
  Rig& r = *owner;
  r.display.formats = {PixelFormat::RGB888};
  r.connect(0);
  std::string cfg = testutil::example("ws.config.json");
  const size_t p = cfg.find("\"MONO1\"");
  cfg.replace(p, 7, "\"RGB888\"");
  r.s.on_text(cfg.data(), cfg.size(), 1);
  TEST_ASSERT_EQUAL(PixelFormat::RGB888, r.display.view.format);
  r.server.pending.push_back(make_keyframe_rgb888(5, 4096));
  r.server.pump(r.s, r.ws, r.cursor, 2);
  TEST_ASSERT_EQUAL_size_t(1, r.server.acked_shown.size());
  TEST_ASSERT_TRUE(r.display.fb == testutil::vec("128x64.rgb888.bin"));
  // A format the display does not have: the frame is refused, not mangled.
  cfg.replace(cfg.find("\"RGB888\""), 8, "\"GRAY4\"");
  r.s.on_text(cfg.data(), cfg.size(), 3);
  TEST_ASSERT_EQUAL(PixelFormat::RGB888, r.display.view.format);
  r.server.pending.push_back(load_seq("push.keyframe.rgb565.none", 5));
  r.server.pump(r.s, r.ws, r.cursor, 4);
  TEST_ASSERT_EQUAL_STRING("unsupported", r.server.ack_codes.back().c_str());
}

static int lit(const FakeDisplay& d) {
  int n = 0;
  for (size_t i = 0; i + 2 < d.fb.size(); i += 3)
    if (d.fb[i] | d.fb[i + 1] | d.fb[i + 2]) ++n;
  return n;
}

static void test_compact_led_screens() {
  FakeDisplay d(128, 64, PixelFormat::RGB888);
  static uint8_t patch[1024];
  Screens s(d, patch, sizeof patch);
  s.set_led_style(true);
  s.show_pairing_code("K7Q-M4R", "http://x");
  const int on = lit(d);
  TEST_ASSERT_TRUE(on > 300);            // the code is there
  TEST_ASSERT_TRUE(on < 128 * 64 / 3);   // on a dark background
  // The code fits the width: nothing lit in the outermost column.
  for (int y = 0; y < 64; ++y) TEST_ASSERT_EQUAL_HEX8(0, d.fb[(y * 128 + 127) * 3]);
  s.show_provisioning("PixelHub-1A2B", "192.168.4.1");
  TEST_ASSERT_TRUE(lit(d) > 100 && lit(d) < 128 * 64 / 3);
  s.show_message("Server changed", "Factory reset and pair again.");
  TEST_ASSERT_TRUE(lit(d) > 100);
  // Offline: a 4x4 red corner marker, not a box over the frame.
  s.show_offline_notice("Offline - last update 12:04");
  TEST_ASSERT_EQUAL_size_t(1, d.patches.size());
  TEST_ASSERT_EQUAL(123, d.patches[0].x);
  TEST_ASSERT_EQUAL(1, d.patches[0].y);
  TEST_ASSERT_EQUAL(4, d.patches[0].w);
  TEST_ASSERT_EQUAL(4, d.patches[0].h);
  TEST_ASSERT_EQUAL_HEX8(0xFF, patch[0]);
  TEST_ASSERT_EQUAL_HEX8(0x00, patch[1]);
  // Upside-down mounting: the marker moves to the native bottom-left.
  s.set_orientation(180);
  s.show_offline_notice("x");
  TEST_ASSERT_EQUAL(1, d.patches[1].x);
  TEST_ASSERT_EQUAL(59, d.patches[1].y);
}

// ---- Gestures -----------------------------------------------------------------

struct Trace {
  GestureRecognizer g;
  std::vector<InputEvent> events;
  explicit Trace(GestureConfig c = GestureConfig{}) : g(c) {}
  void sample(uint32_t t, bool down, uint16_t x = 0, uint16_t y = 0) {
    InputEvent ev[4];
    const size_t n = g.update(t, down, x, y, ev, 4);
    events.insert(events.end(), ev, ev + n);
  }
  // Straight line from (x0,y0) to (x1,y1) over [t0,t1], 10 ms polls, then up.
  void stroke(uint32_t t0, uint32_t t1, int x0, int y0, int x1, int y1) {
    for (uint32_t t = t0; t <= t1; t += 10) {
      const double f = t1 == t0 ? 1.0 : static_cast<double>(t - t0) / (t1 - t0);
      sample(t, true, static_cast<uint16_t>(x0 + (x1 - x0) * f), static_cast<uint16_t>(y0 + (y1 - y0) * f));
    }
    sample(t1 + 10, false);
  }
};

static void test_gesture_tap_and_long_press() {
  Trace a;
  a.stroke(1000, 1150, 400, 240, 403, 238);  // short, tiny jitter
  TEST_ASSERT_EQUAL_size_t(1, a.events.size());
  TEST_ASSERT_EQUAL(InputKind::Tap, a.events[0].kind);
  TEST_ASSERT_EQUAL(400, a.events[0].x);
  TEST_ASSERT_EQUAL(240, a.events[0].y);
  TEST_ASSERT_EQUAL_UINT32(1000, a.events[0].t_ms);

  Trace b;
  for (uint32_t t = 0; t <= 900; t += 10) b.sample(t, true, 100, 100);
  TEST_ASSERT_EQUAL_size_t(1, b.events.size());  // fires while held (≥ 600 ms)
  TEST_ASSERT_EQUAL(InputKind::LongPress, b.events[0].kind);
  b.sample(910, false);
  TEST_ASSERT_EQUAL_size_t(1, b.events.size());  // no tap on release

  Trace c;  // held 450 ms without moving: neither tap nor long press
  c.stroke(0, 450, 10, 10, 10, 10);
  TEST_ASSERT_EQUAL_size_t(0, c.events.size());

  Trace d;  // moved 30 px: too far for a tap, too short for a swipe
  d.stroke(0, 200, 100, 100, 130, 100);
  TEST_ASSERT_EQUAL_size_t(0, d.events.size());

  Trace e;  // a finger that has moved > 16 px by 600 ms is no long press
  e.stroke(0, 1000, 100, 100, 140, 100);
  TEST_ASSERT_EQUAL_size_t(0, e.events.size());
}

static void test_gesture_swipes() {
  struct S {
    int x0, y0, x1, y1;
    SwipeDir dir;
  } cases[] = {{700, 240, 120, 252, SwipeDir::Left},
               {100, 240, 400, 230, SwipeDir::Right},
               {400, 400, 410, 100, SwipeDir::Up},
               {400, 100, 390, 460, SwipeDir::Down},
               {200, 200, 248, 200, SwipeDir::Right}};  // exactly 48 px
  for (const auto& c : cases) {
    Trace t;
    t.stroke(0, 250, c.x0, c.y0, c.x1, c.y1);
    TEST_ASSERT_EQUAL_size_t(1, t.events.size());
    TEST_ASSERT_EQUAL(InputKind::Swipe, t.events[0].kind);
    TEST_ASSERT_EQUAL(c.dir, t.events[0].direction);
    TEST_ASSERT_EQUAL(c.x0, t.events[0].x);
    TEST_ASSERT_EQUAL(c.x1, t.events[0].x_end);
    TEST_ASSERT_EQUAL(c.y1, t.events[0].y_end);
  }
  Trace slow;  // a slow swipe is still a swipe (no time limit in §9.2)
  slow.stroke(0, 2000, 600, 200, 100, 200);
  TEST_ASSERT_EQUAL_size_t(1, slow.events.size());
  TEST_ASSERT_EQUAL(InputKind::Swipe, slow.events[0].kind);
}

static void test_gesture_raw_touch() {
  GestureConfig c;
  c.raw_touch = true;
  Trace t(c);
  t.stroke(0, 1000, 0, 0, 500, 0);  // 10 ms polls for 1 s
  int down = 0, move = 0, up = 0, swipe = 0;
  for (const auto& e : t.events) {
    if (e.kind == InputKind::Touch && e.phase == TouchPhase::Down) ++down;
    if (e.kind == InputKind::Touch && e.phase == TouchPhase::Move) ++move;
    if (e.kind == InputKind::Touch && e.phase == TouchPhase::Up) ++up;
    if (e.kind == InputKind::Swipe) ++swipe;
  }
  TEST_ASSERT_EQUAL(1, down);
  TEST_ASSERT_EQUAL(1, up);
  TEST_ASSERT_EQUAL(1, swipe);
  TEST_ASSERT_TRUE(move >= 25 && move <= 30);  // ≤ 30 per second
  // Idle samples produce nothing.
  Trace idle;
  for (uint32_t i = 0; i < 100; ++i) idle.sample(i * 10, false);
  TEST_ASSERT_EQUAL_size_t(0, idle.events.size());
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_session_with_credits_and_regions);
  RUN_TEST(test_region_deflate_without_window_buffer);
  RUN_TEST(test_reconnect_and_resume);
  RUN_TEST(test_oversized_and_inputs);
  RUN_TEST(test_brightness_from_config_and_command);
  RUN_TEST(test_server_chosen_pixel_format);
  RUN_TEST(test_compact_led_screens);
  RUN_TEST(test_gesture_tap_and_long_press);
  RUN_TEST(test_gesture_swipes);
  RUN_TEST(test_gesture_raw_touch);
  return UNITY_END();
}
