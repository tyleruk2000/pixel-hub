// Push mode (§6), device side, as a transport-independent state machine. The
// platform owns the WebSocket client (handshake with Authorization and the
// pixelhub.device.v1 subprotocol, ping/pong) and forwards events here.
//
// Not used by the e-paper board (pull only). Host-tested against the push
// vectors so the LCD board can build on it; no WebSocket client is linked yet
// (see docs/firmware.md, "Push transport").
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/frame_assembler.h"
#include "pixelhub/platform_api.h"
#include "pixelhub/wake_state.h"

namespace pixelhub {

class WsTransport {
 public:
  virtual ~WsTransport() = default;
  virtual bool send_text(const char* data, size_t len) = 0;
  virtual void close(uint16_t code) = 0;
};

enum class PushAction : uint8_t {
  None,
  Reconnect,      // after reconnect_delay_ms()
  CheckConfig,    // handshake refused with 4xx: GET config once to learn why (§6.1)
  EraseToken,     // close 4001
  SwitchToPull,   // close 4004
  Restart,        // `restart` command acknowledged
};

class PushSession {
 public:
  PushSession(WsTransport& ws, FrameAssembler& assembler, DisplayDriver& display, LocalUi& ui,
              Clock& clock, Random& rng, MetricsSource& metrics, const Capabilities& caps,
              Settings& settings, WakeState& state)
      : ws_(ws), asm_(assembler), display_(display), ui_(ui), clock_(clock), rng_(rng),
        metrics_(metrics), caps_(caps), settings_(settings), state_(state) {}

  void on_open(uint32_t now_ms);
  void on_text(const char* data, size_t len, uint32_t now_ms);
  void on_binary(const uint8_t* data, size_t len, uint32_t now_ms);
  void on_ping(uint32_t now_ms) { last_rx_ms_ = now_ms; }
  // A binary message longer than the effective max_message_bytes: only its
  // first bytes are passed (the transport does not buffer the rest).
  void on_oversized(const uint8_t* head, size_t head_len, uint32_t now_ms);
  // `code` is the close code received (0 when the connection just dropped).
  PushAction on_close(uint16_t code, uint32_t now_ms);
  PushAction on_handshake_failed(int http_status, uint32_t now_ms);
  // Periodic: dead-connection check (3 × heartbeat_s silence), status.
  PushAction tick(uint32_t now_ms);

  // Sends now when connected, else queues (sent after the next welcome).
  bool send_input(const InputEvent* ev, size_t n);
  // True once per outage, kStaleAfterMs after the connection was lost while a
  // frame is on screen: the app then marks the image as not live.
  bool take_stale_notice(uint32_t now_ms);
  static constexpr uint32_t kStaleAfterMs = 15000;
  bool has_last_frame_time() const { return has_last_frame_s_; }
  int64_t last_frame_time_s() const { return last_frame_s_; }
  uint32_t reconnect_delay_ms() const { return reconnect_delay_ms_; }
  bool ready() const { return state_kind_ == Kind::Ready; }
  uint32_t frames_shown() const { return frames_shown_; }
  uint8_t effective_credits() const { return credits_; }
  uint32_t effective_max_message_bytes() const { return max_msg_; }

 private:
  enum class Kind : uint8_t { Closed, AwaitWelcome, Ready };
  void send_ack(uint32_t frame_id, const char* result, const char* error);
  void handle_command(const DeviceCommand& c, PushAction& action);
  void send_status(uint32_t now_ms);
  void schedule_reconnect(uint32_t now_ms, bool after_restart, bool replaced);
  void flush_inputs();

  WsTransport& ws_;
  FrameAssembler& asm_;
  DisplayDriver& display_;
  LocalUi& ui_;
  Clock& clock_;
  Random& rng_;
  MetricsSource& metrics_;
  const Capabilities& caps_;
  Settings& settings_;
  WakeState& state_;

  Kind state_kind_ = Kind::Closed;
  uint32_t opened_ms_ = 0;
  uint32_t last_rx_ms_ = 0;
  uint32_t last_status_ms_ = 0;
  uint16_t heartbeat_s_ = 20;
  uint8_t credits_ = 1;
  uint32_t max_msg_ = 15360;
  uint32_t failures_ = 0;
  uint32_t reconnect_delay_ms_ = 0;
  uint32_t frames_shown_ = 0;
  PushAction pending_ = PushAction::None;
  uint32_t closed_ms_ = 0;
  bool closed_known_ = false;
  bool stale_shown_ = false;
  int64_t last_frame_s_ = 0;
  bool has_last_frame_s_ = false;
};

}  // namespace pixelhub
