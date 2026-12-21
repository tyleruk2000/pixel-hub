#include "pixelhub/messages.h"

#include <cstring>

#include "pixelhub/json.h"
#include "pixelhub/strutil.h"

namespace pixelhub {

// ---- Arena -----------------------------------------------------------------

namespace {

class ArenaAllocator : public ArduinoJson::Allocator {
 public:
  static constexpr size_t kCapacity = 24576;
  static constexpr size_t kAlign = 8;
  static constexpr size_t kHdr = 8;  // block size, kept before each block

  void* allocate(size_t n) override {
    const size_t sz = round_up(n);
    if (sz < n || used_ + kHdr + sz > kCapacity) return nullptr;
    const size_t off = used_;
    std::memcpy(buf_ + off, &sz, sizeof sz);
    last_ = off;
    used_ = off + kHdr + sz;
    if (used_ > high_water_) high_water_ = used_;
    return buf_ + off + kHdr;
  }
  void deallocate(void* p) override {
    if (p == nullptr) return;
    const size_t off = offset_of(p);
    if (off == last_ && off + kHdr <= used_) used_ = off;  // reclaim the top block only
  }
  void* reallocate(void* p, size_t n) override {
    if (p == nullptr) return allocate(n);
    const size_t off = offset_of(p);
    size_t old;
    std::memcpy(&old, buf_ + off, sizeof old);
    const size_t sz = round_up(n);
    if (sz < n) return nullptr;
    if (off == last_) {
      if (off + kHdr + sz > kCapacity) return nullptr;
      std::memcpy(buf_ + off, &sz, sizeof sz);
      used_ = off + kHdr + sz;
      if (used_ > high_water_) high_water_ = used_;
      return p;
    }
    if (sz <= old) return p;
    void* q = allocate(n);
    if (q != nullptr) std::memcpy(q, p, old);
    return q;
  }
  void reset() {
    used_ = 0;
    last_ = static_cast<size_t>(-1);
  }
  size_t high_water() const { return high_water_; }

 private:
  static size_t round_up(size_t n) { return (n + kAlign - 1) & ~(kAlign - 1); }
  size_t offset_of(void* p) const {
    return static_cast<size_t>(static_cast<uint8_t*>(p) - buf_) - kHdr;
  }
  alignas(8) uint8_t buf_[kCapacity];
  size_t used_ = 0;
  size_t last_ = static_cast<size_t>(-1);
  size_t high_water_ = 0;
};

ArenaAllocator g_arena;

// One document at a time: reset the arena for each.
struct Doc {
  Doc() : doc(&reset_arena()) {}
  static ArenaAllocator& reset_arena() {
    g_arena.reset();
    return g_arena;
  }
  JsonDocument doc;
};

bool parse_into(const char* json, size_t len, JsonDocument& doc) {
  if (json == nullptr || len == 0) return false;
  const DeserializationError e =
      deserializeJson(doc, json, len, DeserializationOption::NestingLimit(8));
  return !e && doc.is<JsonObject>();
}

size_t finish(JsonDocument& doc, char* out, size_t cap) {
  if (doc.overflowed() || out == nullptr || cap == 0) return 0;
  const size_t n = measureJson(doc);
  if (n + 1 > cap) return 0;
  const size_t w = serializeJson(doc, out, cap);
  return w == n ? n : 0;
}

// Field readers: each returns false if the member is missing or invalid.
bool get_u32(JsonObjectConst o, const char* key, uint32_t min, uint32_t max, uint32_t& out) {
  JsonVariantConst v = o[key];
  if (!v.is<uint32_t>()) return false;
  const uint32_t x = v.as<uint32_t>();
  if (x < min || x > max) return false;
  out = x;
  return true;
}

bool get_i64(JsonObjectConst o, const char* key, int64_t min, int64_t max, int64_t& out) {
  JsonVariantConst v = o[key];
  if (!v.is<int64_t>()) return false;
  const int64_t x = v.as<int64_t>();
  if (x < min || x > max) return false;
  out = x;
  return true;
}

bool get_number(JsonObjectConst o, const char* key, double min, double max, double& out) {
  JsonVariantConst v = o[key];
  if (!v.is<double>()) return false;
  const double x = v.as<double>();
  if (!(x >= min && x <= max)) return false;  // also rejects NaN
  out = x;
  return true;
}

bool get_bool(JsonObjectConst o, const char* key, bool& out) {
  JsonVariantConst v = o[key];
  if (!v.is<bool>()) return false;
  out = v.as<bool>();
  return true;
}

// Present (possibly null) member. ArduinoJson returns a null variant for a
// missing key, so required-but-nullable fields need this explicit check.
bool has_key(JsonObjectConst o, const char* key) {
  for (JsonPairConst kv : o)
    if (std::strcmp(kv.key().c_str(), key) == 0) return true;
  return false;
}

bool is_present_null(JsonObjectConst o, const char* key) {
  return has_key(o, key) && o[key].isNull();
}

const char* get_cstr(JsonObjectConst o, const char* key) {
  JsonVariantConst v = o[key];
  return v.is<const char*>() ? v.as<const char*>() : nullptr;
}

template <size_t N>
bool get_str(JsonObjectConst o, const char* key, char (&out)[N], bool (*valid)(const char*)) {
  const char* s = get_cstr(o, key);
  if (s == nullptr || (valid != nullptr && !valid(s))) return false;
  return copy_str(out, N, s);
}

bool valid_name(const char* s) { return s[0] != '\0' && is_clean_utf8(s, 64); }

void add_nullable_u32(JsonObject o, const char* key, bool has, uint32_t v) {
  if (has) o[key] = v;
  else o[key] = nullptr;
}

}  // namespace

void* JsonArena::allocator() { return &g_arena; }
size_t JsonArena::high_water() const { return g_arena.high_water(); }
void JsonArena::reset() { g_arena.reset(); }
JsonArena& json_arena() {
  static JsonArena a;
  return a;
}

// ---- Names -------------------------------------------------------------------

const char* technology_name(Technology t) {
  switch (t) {
    case Technology::LedMatrix: return "led_matrix";
    case Technology::Eink: return "eink";
    case Technology::Lcd: return "lcd";
    case Technology::Oled: return "oled";
    case Technology::Amoled: return "amoled";
  }
  return "eink";
}

const char* colour_name(ColourClass c) {
  switch (c) {
    case ColourClass::Rgb: return "rgb";
    case ColourClass::Gray: return "gray";
    case ColourClass::Mono: return "mono";
  }
  return "mono";
}

const char* mode_name(TransportMode m) { return m == TransportMode::Push ? "push" : "pull"; }

const char* button_name(Button b) {
  static const char* const kNames[] = {"menu",    "back",  "up",    "down",  "left", "right",
                                       "confirm", "user1", "user2", "user3", "user4"};
  const auto i = static_cast<size_t>(b);
  return i < 11 ? kNames[i] : "menu";
}

const char* wake_reason_name(WakeReason w) {
  static const char* const kNames[] = {"power_on", "timer",    "button", "touch", "reset",
                                       "watchdog", "brownout", "panic",  "ota",   "other"};
  const auto i = static_cast<size_t>(w);
  return i < 10 ? kNames[i] : "other";
}

const char* command_result_name(CommandResult r) {
  switch (r) {
    case CommandResult::Ok: return "ok";
    case CommandResult::Unsupported: return "unsupported";
    case CommandResult::Error: return "error";
  }
  return "error";
}

// ---- Capabilities ------------------------------------------------------------

static bool fill_capabilities(const Capabilities& c, JsonObject o) {
  if (!is_id_chars(c.id, 1, 64, true) || !is_id_chars(c.model, 1, 64, true) ||
      !is_semver(c.firmware_version))
    return false;
  if (c.native_width < 1 || c.native_width > 4096 || c.native_height < 1 || c.native_height > 4096)
    return false;
  if (c.pixel_format_count == 0 || c.pixel_format_count > 6) return false;
  if ((c.orientations_mask & 0x0F) == 0) return false;
  if (c.mode_count < 1 || c.mode_count > 2) return false;
  if (c.max_message_bytes < 1024 || c.max_message_bytes > 1048576) return false;
  if (c.deflate_window_bits < 9 || c.deflate_window_bits > 15) return false;
  if (!(c.max_frame_rate >= 0 && c.max_frame_rate <= 120)) return false;
  if (!(c.min_refresh_interval_s >= 0 && c.min_refresh_interval_s <= 86400)) return false;

  o["id"] = c.id;
  o["model"] = c.model;
  o["firmware_version"] = c.firmware_version;
  o["technology"] = technology_name(c.technology);
  o["native_width"] = c.native_width;
  o["native_height"] = c.native_height;
  JsonArray orient = o["orientations"].to<JsonArray>();
  static const uint16_t kDeg[] = {0, 90, 180, 270};
  for (int i = 0; i < 4; ++i)
    if (c.orientations_mask & (1u << i)) orient.add(kDeg[i]);
  o["colour"] = colour_name(c.colour);
  JsonArray fmts = o["pixel_formats"].to<JsonArray>();
  for (uint8_t i = 0; i < c.pixel_format_count; ++i) {
    if (!is_valid_format_id(static_cast<uint8_t>(c.pixel_formats[i]))) return false;
    fmts.add(format_name(c.pixel_formats[i]));
  }
  o["max_frame_rate"] = c.max_frame_rate;
  o["min_refresh_interval_s"] = c.min_refresh_interval_s;
  if (c.touch) {
    JsonObject t = o["touch"].to<JsonObject>();
    t["max_points"] = c.touch_max_points;
    JsonArray g = t["gestures"].to<JsonArray>();
    if (c.gesture_tap) g.add("tap");
    if (c.gesture_long_press) g.add("long_press");
    if (c.gesture_swipe) g.add("swipe");
  } else {
    o["touch"] = nullptr;
  }
  JsonArray buttons = o["buttons"].to<JsonArray>();
  for (uint8_t i = 0; i < 11; ++i)
    if (c.buttons_mask & (1u << i)) buttons.add(button_name(static_cast<Button>(i)));
  o["brightness_control"] = c.brightness_control;
  o["partial_refresh"] = c.partial_refresh;
  o["battery"] = c.battery;
  o["deep_sleep"] = c.deep_sleep;
  JsonArray comp = o["compression"].to<JsonArray>();
  comp.add("none");
  if (c.compression_rle) comp.add("rle");
  if (c.compression_deflate) comp.add("deflate");
  JsonObject mem = o["free_memory"].to<JsonObject>();
  mem["heap_bytes"] = c.heap_bytes;
  mem["psram_bytes"] = c.psram_bytes;
  mem["largest_block_bytes"] = c.largest_block_bytes;
  JsonObject tr = o["transport"].to<JsonObject>();
  tr["protocol_versions"].to<JsonArray>().add(1);
  JsonArray modes = tr["modes"].to<JsonArray>();
  for (uint8_t i = 0; i < c.mode_count; ++i) modes.add(mode_name(c.modes[i]));
  tr["max_message_bytes"] = c.max_message_bytes;
  tr["deflate_window_bits"] = c.deflate_window_bits;
  tr["range_requests"] = c.range_requests;
  return true;
}

size_t build_capabilities(const Capabilities& c, char* out, size_t cap) {
  Doc d;
  if (!fill_capabilities(c, d.doc.to<JsonObject>())) return 0;
  return finish(d.doc, out, cap);
}

size_t build_register_request(const Capabilities& c, char* out, size_t cap) {
  Doc d;
  if (!fill_capabilities(c, d.doc["capabilities"].to<JsonObject>())) return 0;
  const size_t n = finish(d.doc, out, cap);
  return n <= 8192 ? n : 0;
}

// ---- Pairing -----------------------------------------------------------------

bool parse_register_response(const char* json, size_t len, RegisterResponse& out) {
  Doc d;
  if (!parse_into(json, len, d.doc)) return false;
  JsonObjectConst o = d.doc.as<JsonObjectConst>();
  RegisterResponse r;
  if (!get_str(o, "pairing_id", r.pairing_id, is_pairing_id)) return false;
  if (!get_str(o, "code", r.code, is_pairing_code)) return false;
  if (!get_str(o, "poll_secret", r.poll_secret, [](const char* s) { return is_base64url(s, 43, 43); }))
    return false;
  if (!get_u32(o, "expires_in_s", 1, 3600, r.expires_in_s)) return false;
  if (!get_u32(o, "poll_interval_s", 1, 60, r.poll_interval_s)) return false;
  if (!get_str(o, "server_id", r.server_id, is_server_id)) return false;
  out = r;
  return true;
}

bool parse_pairing_status(const char* json, size_t len, PairingStatus& out) {
  Doc d;
  if (!parse_into(json, len, d.doc)) return false;
  JsonObjectConst o = d.doc.as<JsonObjectConst>();
  const char* status = get_cstr(o, "status");
  if (status == nullptr) return false;
  PairingStatus p;
  if (std::strcmp(status, "pending") == 0) {
    p.kind = PairingStatus::Kind::Pending;
    if (!get_u32(o, "expires_in_s", 0, 3600, p.expires_in_s)) return false;
    if (!get_u32(o, "poll_interval_s", 1, 60, p.poll_interval_s)) return false;
  } else if (std::strcmp(status, "approved") == 0) {
    p.kind = PairingStatus::Kind::Approved;
    if (!get_str(o, "token", p.token, is_device_token)) return false;
    if (!get_str(o, "device_key", p.device_key, [](const char* s) {
          return std::strncmp(s, "dev_", 4) == 0 && is_base64url(s + 4, 1, 32);
        }))
      return false;
    if (!get_str(o, "name", p.name, valid_name)) return false;
    if (!get_str(o, "server_id", p.server_id, is_server_id)) return false;
  } else {
    return false;
  }
  out = p;
  return true;
}

// ---- Error / info ------------------------------------------------------------

bool parse_error_body(const char* json, size_t len, ErrorBody& out) {
  Doc d;
  if (!parse_into(json, len, d.doc)) return false;
  JsonObjectConst o = d.doc.as<JsonObjectConst>();
  ErrorBody e;
  if (!get_str(o, "code", e.code, [](const char* s) {
        if (!is_printable_ascii(s, 1, 32)) return false;
        for (const char* p = s; *p; ++p)
          if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_')) return false;
        return true;
      }))
    return false;
  uint32_t r;
  if (get_u32(o, "retry_after_s", 0, 86400, r)) {
    e.has_retry_after = true;
    e.retry_after_s = r;
  }
  out = e;
  return true;
}

bool parse_server_info(const char* json, size_t len, ServerInfo& out) {
  Doc d;
  if (!parse_into(json, len, d.doc)) return false;
  JsonObjectConst o = d.doc.as<JsonObjectConst>();
  ServerInfo i;
  if (!get_str(o, "server_id", i.server_id, is_server_id)) return false;
  if (!get_str(o, "name", i.name, valid_name)) return false;
  JsonArrayConst pv = o["protocol_versions"];
  if (pv.isNull() || pv.size() == 0) return false;
  for (JsonVariantConst v : pv)
    if (v.is<int>() && v.as<int>() == 1) i.speaks_v1 = true;
  const char* t = get_cstr(o, "time");
  if (t != nullptr && parse_rfc3339(t, i.time_epoch_s)) i.has_time = true;
  if (!get_bool(o, "pairing_open", i.pairing_open)) return false;
  out = i;
  return true;
}

// ---- Config ------------------------------------------------------------------

static void parse_command(JsonObjectConst o, DeviceCommand& c, bool& ok) {
  ok = false;
  if (!get_str(o, "id", c.id, [](const char* s) { return is_id_chars(s, 1, 32); })) return;
  const char* cmd = get_cstr(o, "command");
  if (cmd == nullptr) return;
  ok = true;
  if (std::strcmp(cmd, "set_brightness") == 0) c.kind = CommandKind::SetBrightness;
  else if (std::strcmp(cmd, "restart") == 0) c.kind = CommandKind::Restart;
  else if (std::strcmp(cmd, "identify") == 0) c.kind = CommandKind::Identify;
  else if (std::strcmp(cmd, "refetch_config") == 0) c.kind = CommandKind::RefetchConfig;
  else if (std::strcmp(cmd, "ota") == 0) c.kind = CommandKind::Ota;
  else c.kind = CommandKind::Unknown;  // §10.2: unknown command -> unsupported
  uint32_t v;
  c.value = -1;
  if (get_u32(o, "value", 0, 100, v)) c.value = static_cast<int16_t>(v);
  c.duration_s = 0;
  if (get_u32(o, "duration_s", 1, 600, v)) c.duration_s = static_cast<uint16_t>(v);
  const char* pat = get_cstr(o, "pattern");
  c.test_pattern = pat != nullptr && std::strcmp(pat, "test_pattern") == 0;
}

static bool parse_config_object(JsonObjectConst o, DeviceConfig& c) {
  uint32_t u;
  int64_t i64;
  double num;
  if (!get_u32(o, "config_version", 1, 0xFFFFFFFFu, c.config_version)) return false;
  if (!get_str(o, "name", c.name, valid_name)) return false;
  const char* mode = get_cstr(o, "mode");
  if (mode == nullptr) return false;
  if (std::strcmp(mode, "pull") == 0) c.mode = TransportMode::Pull;
  else if (std::strcmp(mode, "push") == 0) c.mode = TransportMode::Push;
  else return false;
  if (!get_u32(o, "orientation", 0, 270, u) || u % 90 != 0) return false;
  c.orientation = static_cast<uint16_t>(u);
  if (is_present_null(o, "brightness")) {
    c.brightness = -1;
  } else if (get_u32(o, "brightness", 0, 100, u)) {
    c.brightness = static_cast<int16_t>(u);
  } else {
    return false;
  }
  if (!parse_format_name(get_cstr(o, "pixel_format"), c.pixel_format)) return false;
  if (!parse_compression_name(get_cstr(o, "compression"), c.compression)) return false;
  if (!get_u32(o, "deflate_window_bits", 9, 15, u)) return false;
  c.deflate_window_bits = static_cast<uint8_t>(u);
  if (!get_u32(o, "poll_interval_s", 1, 86400, c.poll_interval_s)) return false;
  if (!get_u32(o, "status_interval_s", 10, 86400, c.status_interval_s)) return false;
  if (!get_number(o, "max_frame_rate", 0, 120, num)) return false;
  c.max_frame_rate = static_cast<float>(num);
  if (!get_u32(o, "max_bandwidth_bps", 0, 1000000000u, c.max_bandwidth_bps)) return false;
  if (is_present_null(o, "full_refresh_every")) c.full_refresh_every = 0;
  else if (get_u32(o, "full_refresh_every", 1, 1000, u)) c.full_refresh_every = static_cast<uint16_t>(u);
  else return false;

  JsonObjectConst sleep = o["sleep"];
  if (sleep.isNull()) return false;
  const char* policy = get_cstr(sleep, "policy");
  if (policy == nullptr) return false;
  if (std::strcmp(policy, "awake") == 0) c.sleep_policy = SleepPolicy::Awake;
  else if (std::strcmp(policy, "light_sleep") == 0) c.sleep_policy = SleepPolicy::LightSleep;
  else if (std::strcmp(policy, "deep_sleep") == 0) c.sleep_policy = SleepPolicy::DeepSleep;
  else return false;
  if (is_present_null(sleep, "quiet")) {
    c.has_quiet = false;
  } else {
    JsonObjectConst q = sleep["quiet"];
    if (q.isNull()) return false;
    if (!parse_hhmm(get_cstr(q, "start"), c.quiet_start_min)) return false;
    if (!parse_hhmm(get_cstr(q, "end"), c.quiet_end_min)) return false;
    if (!get_u32(q, "poll_interval_s", 1, 86400, c.quiet_poll_interval_s)) return false;
    c.has_quiet = true;
  }
  JsonObjectConst input = o["input"];
  if (input.isNull() || !get_bool(input, "raw_touch", c.raw_touch)) return false;

  JsonObjectConst t = o["time"];
  if (t.isNull()) return false;
  if (!parse_rfc3339(get_cstr(t, "server_time"), c.server_time_s)) return false;
  if (!(is_present_null(t, "timezone") || t["timezone"].is<const char*>())) return false;
  if (!get_i64(t, "utc_offset_s", -86400, 86400, i64)) return false;
  c.utc_offset_s = static_cast<int32_t>(i64);
  if (is_present_null(t, "next_offset_change")) {
    c.has_next_offset_change = false;
  } else {
    if (!parse_rfc3339(get_cstr(t, "next_offset_change"), c.next_offset_change_s)) return false;
    c.has_next_offset_change = true;
  }
  if (!get_u32(o, "heartbeat_s", 5, 300, u)) return false;
  c.heartbeat_s = static_cast<uint16_t>(u);

  JsonArrayConst cmds = o["commands"];
  if (cmds.isNull() || cmds.size() > kMaxCommands) return false;
  c.command_count = 0;
  for (JsonVariantConst v : cmds) {
    if (!v.is<JsonObjectConst>()) return false;
    bool ok;
    parse_command(v.as<JsonObjectConst>(), c.commands[c.command_count], ok);
    if (!ok) return false;
    ++c.command_count;
  }
  return true;
}

bool parse_config(const char* json, size_t len, DeviceConfig& out) {
  if (len > 16384) return false;  // §12.1
  Doc d;
  if (!parse_into(json, len, d.doc)) return false;
  static DeviceConfig tmp;  // large; not on the stack
  tmp = DeviceConfig{};
  if (!parse_config_object(d.doc.as<JsonObjectConst>(), tmp)) return false;
  out = tmp;
  return true;
}

// ---- Status ------------------------------------------------------------------

static bool valid_error_code(const char* s) {
  if (!is_printable_ascii(s, 1, 32)) return false;
  for (const char* p = s; *p; ++p)
    if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_')) return false;
  return true;
}

static void fill_status(const StatusReport& s, JsonObject o) {
  add_nullable_u32(o, "frame_id_shown", s.frame_id_shown != 0, s.frame_id_shown);
  if (is_frame_etag(s.etag_shown)) o["etag_shown"] = s.etag_shown;
  else o["etag_shown"] = nullptr;
  o["firmware_version"] = s.firmware_version;
  o["uptime_s"] = s.uptime_s;
  o["wake_reason"] = wake_reason_name(s.wake_reason);
  if (s.has_boot_count) o["boot_count"] = s.boot_count;
  if (s.has_rssi && s.rssi_dbm >= -127 && s.rssi_dbm <= 0) o["rssi_dbm"] = s.rssi_dbm;
  else o["rssi_dbm"] = nullptr;
  if (s.has_battery) {
    o["battery_mv"] = s.battery_mv;
    o["battery_pct"] = s.battery_pct;
    o["charging"] = s.charging;
  } else {
    o["battery_mv"] = nullptr;
    o["battery_pct"] = nullptr;
    o["charging"] = nullptr;
  }
  o["free_heap_bytes"] = s.free_heap_bytes;
  if (s.has_min_free_heap) o["min_free_heap_bytes"] = s.min_free_heap_bytes;
  add_nullable_u32(o, "free_psram_bytes", s.has_psram, s.free_psram_bytes);
  if (s.done != nullptr && s.done_count > 0) {
    JsonArray a = o["commands_done"].to<JsonArray>();
    for (uint8_t i = 0; i < s.done_count && i < kMaxCommands; ++i) {
      if (!is_id_chars(s.done[i].id, 1, 32)) continue;
      JsonObject e = a.add<JsonObject>();
      e["id"] = s.done[i].id;
      e["result"] = command_result_name(s.done[i].result);
    }
  }
  if (s.errors != nullptr && s.error_count > 0) {
    JsonArray a = o["errors"].to<JsonArray>();
    const uint8_t n = s.error_count > 8 ? 8 : s.error_count;
    for (uint8_t i = static_cast<uint8_t>(s.error_count - n); i < s.error_count; ++i) {
      const StatusError& er = s.errors[i];
      if (!valid_error_code(er.code) || !is_clean_utf8(er.message, 120)) continue;
      JsonObject e = a.add<JsonObject>();
      e["uptime_s"] = er.uptime_s;
      e["code"] = er.code;
      e["message"] = er.message;
    }
  }
}

size_t build_status(const StatusReport& s, char* out, size_t cap) {
  if (!is_semver(s.firmware_version)) return 0;
  Doc d;
  fill_status(s, d.doc.to<JsonObject>());
  const size_t n = finish(d.doc, out, cap);
  return n <= 4096 ? n : 0;
}

// ---- Input -------------------------------------------------------------------

static const char* button_action_name(ButtonAction a) {
  switch (a) {
    case ButtonAction::Press: return "press";
    case ButtonAction::LongPress: return "long_press";
    case ButtonAction::Release: return "release";
  }
  return "press";
}
static const char* action_name(ActionName a) {
  static const char* const kNames[] = {"next", "previous", "select", "back", "home", "refresh"};
  const auto i = static_cast<size_t>(a);
  return i < 6 ? kNames[i] : "next";
}
static const char* dir_name(SwipeDir d) {
  static const char* const kNames[] = {"left", "right", "up", "down"};
  const auto i = static_cast<size_t>(d);
  return i < 4 ? kNames[i] : "left";
}
static const char* phase_name(TouchPhase p) {
  static const char* const kNames[] = {"down", "move", "up"};
  const auto i = static_cast<size_t>(p);
  return i < 3 ? kNames[i] : "down";
}

static bool fill_events(const InputEvent* ev, size_t n, JsonArray a) {
  if (ev == nullptr || n < 1 || n > 32) return false;
  for (size_t i = 0; i < n; ++i) {
    const InputEvent& e = ev[i];
    if (e.x > 4095 || e.y > 4095 || e.x_end > 4095 || e.y_end > 4095) return false;
    JsonObject o = a.add<JsonObject>();
    switch (e.kind) {
      case InputKind::Button:
        o["kind"] = "button";
        o["button"] = button_name(e.button);
        o["action"] = button_action_name(e.action);
        break;
      case InputKind::Action:
        o["kind"] = "action";
        o["name"] = action_name(e.action_name);
        break;
      case InputKind::Tap:
      case InputKind::LongPress:
        o["kind"] = e.kind == InputKind::Tap ? "tap" : "long_press";
        o["x"] = e.x;
        o["y"] = e.y;
        break;
      case InputKind::Swipe:
        o["kind"] = "swipe";
        o["direction"] = dir_name(e.direction);
        o["x"] = e.x;
        o["y"] = e.y;
        o["x_end"] = e.x_end;
        o["y_end"] = e.y_end;
        break;
      case InputKind::Touch:
        if (e.touch_id > 9) return false;
        o["kind"] = "touch";
        o["phase"] = phase_name(e.phase);
        o["id"] = e.touch_id;
        o["x"] = e.x;
        o["y"] = e.y;
        break;
    }
    o["t_ms"] = e.t_ms;
  }
  return true;
}

size_t build_input(const InputEvent* ev, size_t n, char* out, size_t cap) {
  Doc d;
  if (!fill_events(ev, n, d.doc["events"].to<JsonArray>())) return 0;
  const size_t len = finish(d.doc, out, cap);
  return len <= 4096 ? len : 0;
}

// ---- WebSocket -----------------------------------------------------------------

size_t build_ws_hello(const WsHello& h, char* out, size_t cap) {
  if (!is_semver(h.firmware_version) || h.credits < 1 || h.credits > 4 ||
      h.max_message_bytes < 1024 || h.max_message_bytes > 1048576)
    return 0;
  Doc d;
  JsonObject o = d.doc.to<JsonObject>();
  o["type"] = "hello";
  o["protocol"] = 1;
  o["firmware_version"] = h.firmware_version;
  add_nullable_u32(o, "last_frame_id", h.last_frame_id != 0, h.last_frame_id);
  add_nullable_u32(o, "config_version", h.config_version != 0, h.config_version);
  o["credits"] = h.credits;
  o["max_message_bytes"] = h.max_message_bytes;
  return finish(d.doc, out, cap);
}

size_t build_ws_ack(uint32_t frame_id, const char* result, const char* error, char* out, size_t cap) {
  if (frame_id == 0 || result == nullptr) return 0;
  Doc d;
  JsonObject o = d.doc.to<JsonObject>();
  o["type"] = "ack";
  o["frame_id"] = frame_id;
  o["result"] = result;
  if (error != nullptr) o["error"] = error;
  return finish(d.doc, out, cap);
}

size_t build_ws_command_result(const char* id, CommandResult r, char* out, size_t cap) {
  if (!is_id_chars(id, 1, 32)) return 0;
  Doc d;
  JsonObject o = d.doc.to<JsonObject>();
  o["type"] = "command_result";
  o["id"] = id;
  o["result"] = command_result_name(r);
  return finish(d.doc, out, cap);
}

size_t build_ws_input(const InputEvent* ev, size_t n, char* out, size_t cap) {
  Doc d;
  JsonObject o = d.doc.to<JsonObject>();
  o["type"] = "input";
  if (!fill_events(ev, n, o["events"].to<JsonArray>())) return 0;
  const size_t len = finish(d.doc, out, cap);
  return len <= 4096 ? len : 0;
}

size_t build_ws_status(const StatusReport& s, char* out, size_t cap) {
  if (!is_semver(s.firmware_version)) return 0;
  Doc d;
  JsonObject o = d.doc.to<JsonObject>();
  o["type"] = "status";
  fill_status(s, o["status"].to<JsonObject>());
  const size_t len = finish(d.doc, out, cap);
  return len <= 4096 ? len : 0;
}

WsType parse_ws_text(const char* json, size_t len, WsMessage& out, DeviceConfig& config) {
  out = WsMessage{};
  if (len > 16384) return out.type = WsType::Invalid;
  Doc d;
  if (!parse_into(json, len, d.doc)) return out.type = WsType::Invalid;
  JsonObjectConst o = d.doc.as<JsonObjectConst>();
  const char* type = get_cstr(o, "type");
  if (type == nullptr) return out.type = WsType::Invalid;
  if (std::strcmp(type, "welcome") == 0) {
    uint32_t u;
    WsWelcome& w = out.welcome;
    if (!get_str(o, "server_id", w.server_id, is_server_id)) return out.type = WsType::Invalid;
    if (!get_u32(o, "heartbeat_s", 5, 300, u)) return out.type = WsType::Invalid;
    w.heartbeat_s = static_cast<uint16_t>(u);
    if (!get_u32(o, "ack_timeout_s", 1, 300, u)) return out.type = WsType::Invalid;
    w.ack_timeout_s = static_cast<uint16_t>(u);
    if (!get_u32(o, "credits", 1, 4, u)) return out.type = WsType::Invalid;
    w.credits = static_cast<uint8_t>(u);
    if (!get_u32(o, "max_message_bytes", 1024, 1048576, w.max_message_bytes))
      return out.type = WsType::Invalid;
    return out.type = WsType::Welcome;
  }
  if (std::strcmp(type, "config") == 0) {
    JsonObjectConst c = o["config"];
    if (c.isNull()) return out.type = WsType::Invalid;
    static DeviceConfig tmp;
    tmp = DeviceConfig{};
    if (!parse_config_object(c, tmp)) return out.type = WsType::Invalid;
    config = tmp;
    return out.type = WsType::Config;
  }
  if (std::strcmp(type, "command") == 0) {
    bool ok;
    parse_command(o, out.command, ok);
    return out.type = ok ? WsType::Command : WsType::Invalid;
  }
  if (std::strcmp(type, "error") == 0) {
    const char* code = get_cstr(o, "code");
    if (code == nullptr || !valid_error_code(code)) return out.type = WsType::Invalid;
    copy_str(out.error_code, sizeof out.error_code, code);
    return out.type = WsType::Error;
  }
  return out.type = WsType::Unknown;
}

}  // namespace pixelhub
