// State kept across deep sleep (RTC memory on the ESP32, lost on power-off),
// plus the small bounded queues the pull cycle needs. Plain data; after a
// power-on the memory holds garbage, so it is accepted only with the magic
// number and after sanitize() has forced every count and string in bounds.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/messages.h"
#include "pixelhub/policy.h"

namespace pixelhub {

// Button presses etc. made while asleep, sent on the next wake (§9.3: oldest
// dropped beyond 32).
class InputQueue {
 public:
  static constexpr size_t kCapacity = 32;
  void push(const InputEvent& e);
  size_t size() const { return count_; }
  // Copies events oldest first; returns how many.
  size_t copy_to(InputEvent* out, size_t cap) const;
  void clear() { head_ = count_ = 0; }
  void sanitize();

 private:
  InputEvent items_[kCapacity];
  uint8_t head_ = 0;  // index of the oldest
  uint8_t count_ = 0;
};

// Commands executed and not yet confirmed by a successful status post; used
// for idempotency (§10.1) and for commands_done.
class CommandLog {
 public:
  bool contains(const char* id) const;
  void add(const char* id, CommandResult r);
  size_t size() const { return count_; }
  const CommandDone* items() const { return items_; }
  void clear() { count_ = 0; }
  void sanitize();

 private:
  CommandDone items_[kMaxCommands];
  uint8_t count_ = 0;
};

// Recent errors for status reports (≤ 8, oldest dropped).
class ErrorLog {
 public:
  void add(uint32_t uptime_s, const char* code, const char* message);
  size_t size() const { return count_; }
  // Oldest first.
  size_t copy_to(StatusError* out, size_t cap) const;
  void clear() { head_ = count_ = 0; }
  void sanitize();

 private:
  StatusError items_[8];
  uint8_t head_ = 0;
  uint8_t count_ = 0;
};

struct WakeState {
  uint32_t magic = 0;
  uint32_t boot_count = 0;
  // What the panel shows (frame ETag as sent by the server, quotes included).
  char frame_etag[67] = {0};
  uint32_t frame_id = 0;
  bool has_rendered_at = false;
  int64_t rendered_at_s = 0;
  // Failure handling (§5.4) and the one-time offline notice.
  uint32_t consecutive_failures = 0;
  bool has_last_success = false;
  int64_t last_success_s = 0;
  bool offline_notice_shown = false;
  bool server_changed_shown = false;
  // Config refetch requested by a changed X-PixelHub-Config-Version.
  bool config_dirty = true;
  RefreshState refresh;
  TokenGuardState token_guard;
  InputQueue inputs;
  CommandLog commands;        // results not yet reported in a successful status
  CommandLog recent_commands; // ids already executed (never re-run, §10.1)
  ErrorLog errors;
  // Pairing attempts that expired unapproved in a row.
  uint8_t pairing_expiries = 0;
  // Wi-Fi joins that failed in a row (§3.2: 5 -> provisioning portal).
  uint8_t wifi_failures = 0;
  // "Searching for PixelHub" already on screen (shown once, not per wake).
  bool searching_shown = false;

  static constexpr uint32_t kMagic = 0x50485732;  // "PHW2"; change when the layout changes
  // Defaults (keeps boot_count if the old copy was valid).
  void reset();
  // Accept a retained copy: true if the magic matches; then clamps fields.
  bool adopt();
};

}  // namespace pixelhub
