// JSON documents of display protocol v1, device side: fixed-size structs,
// strict parsers (schema rules for every field the device uses) and
// builders that write into caller buffers. ArduinoJson works from a bounded
// arena (JsonArena), never the general heap.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/pixel_format.h"

namespace pixelhub {

// ---- Bounded allocation for ArduinoJson -------------------------------------

// Arena for one JSON document at a time (24 KiB, static). Sized so that a
// config document at the §12.1 limit (16 KiB of text) still parses; tested.
class JsonArena {
 public:
  void* allocator();  // ArduinoJson::Allocator*, opaque to avoid the include
  size_t high_water() const;
  void reset();
};
JsonArena& json_arena();

// ---- Enumerations with wire names ------------------------------------------

enum class Technology : uint8_t { LedMatrix, Eink, Lcd, Oled, Amoled };
enum class ColourClass : uint8_t { Rgb, Gray, Mono };
enum class TransportMode : uint8_t { Pull, Push };
enum class Button : uint8_t { Menu, Back, Up, Down, Left, Right, Confirm, User1, User2, User3, User4 };
enum class WakeReason : uint8_t { PowerOn, Timer, Button, Touch, Reset, Watchdog, Brownout, Panic, Ota, Other };
enum class SleepPolicy : uint8_t { Awake, LightSleep, DeepSleep };

const char* technology_name(Technology t);
const char* colour_name(ColourClass c);
const char* mode_name(TransportMode m);
const char* button_name(Button b);
const char* wake_reason_name(WakeReason w);

constexpr uint16_t button_bit(Button b) { return static_cast<uint16_t>(1u << static_cast<uint8_t>(b)); }

// ---- Capabilities (§2) ---------------------------------------------------

struct Capabilities {
  char id[65] = {0};
  const char* model = "";
  const char* firmware_version = "";
  Technology technology = Technology::Eink;
  uint16_t native_width = 0, native_height = 0;
  uint8_t orientations_mask = 1;  // bit0 = 0°, bit1 = 90°, bit2 = 180°, bit3 = 270°
  ColourClass colour = ColourClass::Mono;
  PixelFormat pixel_formats[6] = {};
  uint8_t pixel_format_count = 0;
  float max_frame_rate = 0;
  float min_refresh_interval_s = 0;
  bool touch = false;
  uint8_t touch_max_points = 1;
  bool gesture_tap = false, gesture_long_press = false, gesture_swipe = false;
  uint16_t buttons_mask = 0;
  bool brightness_control = false;
  bool partial_refresh = false;
  bool battery = false;
  bool deep_sleep = false;
  bool compression_rle = false, compression_deflate = false;  // `none` always listed
  uint32_t heap_bytes = 0, psram_bytes = 0, largest_block_bytes = 0;
  TransportMode modes[2] = {TransportMode::Pull, TransportMode::Push};
  uint8_t mode_count = 1;
  uint32_t max_message_bytes = 15360;
  uint8_t deflate_window_bits = 15;
  bool range_requests = false;
};

// {"capabilities": {...}} (register request, ≤ 8 KiB). Returns bytes written
// (without NUL) or 0 if it did not fit or a field is out of range.
size_t build_register_request(const Capabilities& c, char* out, size_t cap);
size_t build_capabilities(const Capabilities& c, char* out, size_t cap);

// ---- Pairing (§3) ------------------------------------------------------------

struct RegisterResponse {
  char pairing_id[40] = {0};
  char code[8] = {0};
  char poll_secret[44] = {0};
  uint32_t expires_in_s = 0;
  uint32_t poll_interval_s = 0;
  char server_id[21] = {0};
};
bool parse_register_response(const char* json, size_t len, RegisterResponse& out);

struct PairingStatus {
  enum class Kind : uint8_t { Pending, Approved } kind = Kind::Pending;
  uint32_t expires_in_s = 0;
  uint32_t poll_interval_s = 0;
  char token[49] = {0};
  char device_key[40] = {0};
  char name[257] = {0};
  char server_id[21] = {0};
};
bool parse_pairing_status(const char* json, size_t len, PairingStatus& out);

// ---- Errors (§12.3) and info (§11) ------------------------------------------

struct ErrorBody {
  char code[33] = {0};
  bool has_retry_after = false;
  uint32_t retry_after_s = 0;
};
bool parse_error_body(const char* json, size_t len, ErrorBody& out);

struct ServerInfo {
  char server_id[21] = {0};
  char name[257] = {0};
  bool speaks_v1 = false;
  bool has_time = false;
  int64_t time_epoch_s = 0;
  bool pairing_open = false;
};
bool parse_server_info(const char* json, size_t len, ServerInfo& out);

// ---- Config (§4) ---------------------------------------------------------------

enum class CommandKind : uint8_t { SetBrightness, Restart, Identify, RefetchConfig, Ota, Unknown };
enum class CommandResult : uint8_t { Ok, Unsupported, Error };
const char* command_result_name(CommandResult r);

struct DeviceCommand {
  char id[33] = {0};
  CommandKind kind = CommandKind::Unknown;
  int16_t value = -1;       // set_brightness, -1 = absent
  uint16_t duration_s = 0;  // identify
  bool test_pattern = false;
};

constexpr size_t kMaxCommands = 8;

struct DeviceConfig {
  uint32_t config_version = 0;  // 0 = no config yet
  char name[257] = {0};
  TransportMode mode = TransportMode::Pull;
  uint16_t orientation = 0;
  int16_t brightness = -1;  // -1 = null
  PixelFormat pixel_format = PixelFormat::Invalid;
  Compression compression = Compression::None;
  uint8_t deflate_window_bits = 15;
  uint32_t poll_interval_s = 300;
  uint32_t status_interval_s = 3600;
  float max_frame_rate = 0;
  uint32_t max_bandwidth_bps = 0;
  uint16_t full_refresh_every = 0;  // 0 = null
  SleepPolicy sleep_policy = SleepPolicy::DeepSleep;
  bool has_quiet = false;
  uint16_t quiet_start_min = 0, quiet_end_min = 0;
  uint32_t quiet_poll_interval_s = 0;
  bool raw_touch = false;
  int64_t server_time_s = 0;
  int32_t utc_offset_s = 0;
  bool has_next_offset_change = false;
  int64_t next_offset_change_s = 0;
  uint16_t heartbeat_s = 20;
  DeviceCommand commands[kMaxCommands];
  uint8_t command_count = 0;
};

// Accepts only a document that satisfies config.json for every field; on
// failure `out` is untouched so the previous config stays in effect.
bool parse_config(const char* json, size_t len, DeviceConfig& out);

// ---- Status (§5.5) -------------------------------------------------------------

struct CommandDone {
  char id[33] = {0};
  CommandResult result = CommandResult::Ok;
};

struct StatusError {
  uint32_t uptime_s = 0;
  char code[33] = {0};
  char message[121] = {0};
};

struct StatusReport {
  uint32_t frame_id_shown = 0;  // 0 = null
  char etag_shown[67] = {0};    // "" = null
  const char* firmware_version = "";
  uint32_t uptime_s = 0;
  WakeReason wake_reason = WakeReason::Other;
  bool has_boot_count = false;
  uint32_t boot_count = 0;
  bool has_rssi = false;
  int16_t rssi_dbm = 0;
  bool has_battery = false;  // false: battery_mv / battery_pct / charging are null
  uint16_t battery_mv = 0;
  uint8_t battery_pct = 0;
  bool charging = false;
  uint32_t free_heap_bytes = 0;
  bool has_min_free_heap = false;
  uint32_t min_free_heap_bytes = 0;
  bool has_psram = false;
  uint32_t free_psram_bytes = 0;
  const CommandDone* done = nullptr;
  uint8_t done_count = 0;
  const StatusError* errors = nullptr;
  uint8_t error_count = 0;
};
size_t build_status(const StatusReport& s, char* out, size_t cap);

// ---- Input (§9) ------------------------------------------------------------------

enum class InputKind : uint8_t { Button, Action, Tap, LongPress, Swipe, Touch };
enum class ButtonAction : uint8_t { Press, LongPress, Release };
enum class ActionName : uint8_t { Next, Previous, Select, Back, Home, Refresh };
enum class SwipeDir : uint8_t { Left, Right, Up, Down };
enum class TouchPhase : uint8_t { Down, Move, Up };

struct InputEvent {
  InputKind kind = InputKind::Button;
  Button button = Button::Menu;
  ButtonAction action = ButtonAction::Press;
  ActionName action_name = ActionName::Next;
  SwipeDir direction = SwipeDir::Left;
  TouchPhase phase = TouchPhase::Down;
  uint8_t touch_id = 0;
  uint16_t x = 0, y = 0, x_end = 0, y_end = 0;
  uint32_t t_ms = 0;
};
// {"events": [...]} (POST input). 1–32 events.
size_t build_input(const InputEvent* ev, size_t n, char* out, size_t cap);

// ---- WebSocket text messages (§6) -------------------------------------------

struct WsHello {
  const char* firmware_version = "";
  uint32_t last_frame_id = 0;  // 0 = null
  uint32_t config_version = 0;  // 0 = null
  uint8_t credits = 1;
  uint32_t max_message_bytes = 15360;
};
size_t build_ws_hello(const WsHello& h, char* out, size_t cap);
// result: "shown" "skipped" "error"; error code may be nullptr.
size_t build_ws_ack(uint32_t frame_id, const char* result, const char* error, char* out, size_t cap);
size_t build_ws_command_result(const char* id, CommandResult r, char* out, size_t cap);
size_t build_ws_input(const InputEvent* ev, size_t n, char* out, size_t cap);
size_t build_ws_status(const StatusReport& s, char* out, size_t cap);

struct WsWelcome {
  char server_id[21] = {0};
  uint16_t heartbeat_s = 20;
  uint16_t ack_timeout_s = 15;
  uint8_t credits = 1;
  uint32_t max_message_bytes = 15360;
};

enum class WsType : uint8_t { Welcome, Config, Command, Error, Unknown, Invalid };
struct WsMessage {
  WsType type = WsType::Invalid;
  WsWelcome welcome;
  DeviceCommand command;
  char error_code[33] = {0};
};
// Config messages are parsed into `config` (left untouched unless valid).
WsType parse_ws_text(const char* json, size_t len, WsMessage& out, DeviceConfig& config);

}  // namespace pixelhub
