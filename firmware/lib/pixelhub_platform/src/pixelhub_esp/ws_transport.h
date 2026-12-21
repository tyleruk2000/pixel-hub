// WsTransport over ESP-IDF's esp_websocket_client (Apache-2.0), the copy
// bundled with Arduino core 2.0.17 / ESP-IDF 4.4.
//
// - Upgrade: GET <base>/api/device/v1/ws, subprotocol pixelhub.device.v1,
//   "Authorization: Bearer <token>" via the config `headers` string (§6.1).
// - The client's task receives frames in buffer_size pieces; they are
//   reassembled into one static buffer of max_message_bytes and handed to
//   the PushSession *in that task*, under a mutex the main loop also takes.
//   Messages over the limit are not buffered: only their header is passed.
// - Close codes come from the server's close frame (opcode 8).
// - Auto-reconnect is off: the app reconnects with §6.9 backoff.
// - Limitation (PROTOCOL-NOTES N14): this client version does not report the
//   HTTP status of a refused upgrade, so every failed handshake looks alike.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/push_session.h"

namespace pixelhub_esp {

class EspWsClient : public pixelhub::WsTransport {
 public:
  static constexpr size_t kMaxMessage = 15360;  // = capabilities.transport.max_message_bytes

  struct Event {
    enum class Kind : uint8_t { None, Closed } kind = Kind::None;
    uint16_t close_code = 0;  // 0: dropped without a close frame
    bool was_open = false;    // false: the handshake never completed
  };

  // Must be called once before start().
  void attach(pixelhub::PushSession* session);
  bool start(const char* base_url, const char* token);
  void stop();
  bool active() const { return client_ != nullptr; }
  // Main loop: report a finished connection; also performs a deferred close.
  Event poll();
  // Main loop: take before calling PushSession methods.
  void lock();
  void unlock();

  bool send_text(const char* data, size_t len) override;
  void close(uint16_t code) override;  // deferred to poll()

  // Event handler internals (public for the C callback).
  void on_event(int32_t id, void* data);

 private:
  void* client_ = nullptr;  // esp_websocket_client_handle_t
  pixelhub::PushSession* session_ = nullptr;
  volatile bool opened_ = false;
  volatile bool ended_ = false;
  volatile uint16_t close_code_ = 0;
  volatile uint16_t close_request_ = 0;
  size_t fill_ = 0;
  bool oversized_ = false;
  char headers_[96] = {0};
  char uri_[200] = {0};
};

}  // namespace pixelhub_esp
