#include "pixelhub/wake_state.h"

#include <cstring>

#include "pixelhub/strutil.h"

namespace pixelhub {

void InputQueue::push(const InputEvent& e) {
  if (count_ == kCapacity) {
    head_ = static_cast<uint8_t>((head_ + 1) % kCapacity);  // drop the oldest
    --count_;
  }
  items_[(head_ + count_) % kCapacity] = e;
  ++count_;
}

size_t InputQueue::copy_to(InputEvent* out, size_t cap) const {
  size_t n = count_ < cap ? count_ : cap;
  for (size_t i = 0; i < n; ++i) out[i] = items_[(head_ + i) % kCapacity];
  return n;
}

bool CommandLog::contains(const char* id) const {
  for (uint8_t i = 0; i < count_; ++i)
    if (std::strcmp(items_[i].id, id) == 0) return true;
  return false;
}

void CommandLog::add(const char* id, CommandResult r) {
  if (contains(id) || !is_id_chars(id, 1, 32)) return;
  if (count_ == kMaxCommands) {
    std::memmove(items_, items_ + 1, sizeof(CommandDone) * (kMaxCommands - 1));
    --count_;
  }
  copy_str(items_[count_].id, sizeof items_[count_].id, id);
  items_[count_].result = r;
  ++count_;
}

void ErrorLog::add(uint32_t uptime_s, const char* code, const char* message) {
  if (count_ == 8) {
    head_ = static_cast<uint8_t>((head_ + 1) % 8);
    --count_;
  }
  StatusError& e = items_[(head_ + count_) % 8];
  e.uptime_s = uptime_s;
  copy_str(e.code, sizeof e.code, code);
  // Truncate long messages instead of dropping them.
  if (!copy_str(e.message, sizeof e.message, message)) {
    const size_t n = message ? std::strlen(message) : 0;
    copy_str(e.message, sizeof e.message, message, n < sizeof e.message ? n : sizeof e.message - 1);
  }
  ++count_;
}

size_t ErrorLog::copy_to(StatusError* out, size_t cap) const {
  size_t n = count_ < cap ? count_ : cap;
  for (size_t i = 0; i < n; ++i) out[i] = items_[(head_ + count_ - n + i) % 8];
  return n;
}

void InputQueue::sanitize() {
  if (count_ > kCapacity) count_ = 0;
  if (head_ >= kCapacity) head_ = 0;
}

void CommandLog::sanitize() {
  if (count_ > kMaxCommands) count_ = 0;
  for (uint8_t i = 0; i < count_; ++i) {
    items_[i].id[sizeof items_[i].id - 1] = '\0';
    if (static_cast<uint8_t>(items_[i].result) > 2) items_[i].result = CommandResult::Error;
  }
}

void ErrorLog::sanitize() {
  if (count_ > 8) count_ = 0;
  if (head_ >= 8) head_ = 0;
  for (auto& e : items_) {
    e.code[sizeof e.code - 1] = '\0';
    e.message[sizeof e.message - 1] = '\0';
  }
}

void WakeState::reset() {
  const uint32_t boots = magic == kMagic ? boot_count : 0;
  *this = WakeState{};
  magic = kMagic;
  boot_count = boots;
}

bool WakeState::adopt() {
  if (magic != kMagic) return false;
  frame_etag[sizeof frame_etag - 1] = '\0';
  if (frame_etag[0] != '\0' && !is_frame_etag(frame_etag)) frame_etag[0] = '\0';
  inputs.sanitize();
  commands.sanitize();
  recent_commands.sanitize();
  errors.sanitize();
  return true;
}

}  // namespace pixelhub
