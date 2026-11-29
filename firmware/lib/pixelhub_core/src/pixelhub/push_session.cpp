#include "pixelhub/push_session.h"

#include <cstring>

#include "pixelhub/policy.h"
#include "pixelhub/pull_cycle.h"

namespace pixelhub {

namespace {
char g_text[4097];  // device -> server text messages are ≤ 4 KiB (§12.1)
}

void PushSession::on_open(uint32_t now_ms) {
  state_kind_ = Kind::AwaitWelcome;
  opened_ms_ = last_rx_ms_ = last_status_ms_ = now_ms;
  credits_ = 1;
  max_msg_ = caps_.max_message_bytes;
  heartbeat_s_ = settings_.has_config ? settings_.config.heartbeat_s : 20;
  asm_.set_target(display_.framebuffer(),
                  AssemblerLimits{settings_.has_config ? settings_.config.deflate_window_bits
                                                       : caps_.deflate_window_bits,
                                  caps_.partial_refresh});
  WsHello h;
  h.firmware_version = caps_.firmware_version;
  h.last_frame_id = state_.frame_id;
  h.config_version = settings_.has_config ? settings_.config.config_version : 0;
  h.credits = 1;  // decode straight into the visible framebuffer: no back buffer
  h.max_message_bytes = caps_.max_message_bytes;
  const size_t n = build_ws_hello(h, g_text, sizeof g_text);
  if (n > 0) ws_.send_text(g_text, n);
}

void PushSession::send_ack(uint32_t frame_id, const char* result, const char* error) {
  if (frame_id == 0) return;
  const size_t n = build_ws_ack(frame_id, result, error, g_text, sizeof g_text);
  if (n > 0) ws_.send_text(g_text, n);
}

void PushSession::send_status(uint32_t now_ms) {
  static StatusError errors[8];
  StatusReport s;
  make_status_report(s, caps_, state_, clock_.uptime_ms() / 1000u, metrics_.read(), WakeReason::Other,
                     errors);
  const size_t n = build_ws_status(s, g_text, sizeof g_text);
  if (n > 0 && ws_.send_text(g_text, n)) {
    state_.commands.clear();
    state_.errors.clear();
  }
  last_status_ms_ = now_ms;
}

void PushSession::handle_command(const DeviceCommand& c, PushAction& action) {
  CommandResult res = CommandResult::Unsupported;
  if (state_.recent_commands.contains(c.id)) {
    res = CommandResult::Ok;  // already done: answer again, do not repeat
  } else {
    switch (c.kind) {
      case CommandKind::SetBrightness:
        if (!caps_.brightness_control) res = CommandResult::Unsupported;
        else if (c.value < 0) res = CommandResult::Error;
        else res = display_.set_brightness(static_cast<uint8_t>(c.value)) ? CommandResult::Ok
                                                                         : CommandResult::Error;
        break;
      case CommandKind::Restart:
        res = CommandResult::Ok;
        action = PushAction::Restart;
        break;
      case CommandKind::Identify:
        ui_.show_identify(settings_.config.name);
        res = CommandResult::Ok;
        break;
      case CommandKind::RefetchConfig:
        res = CommandResult::Ok;  // the server re-sends config on the socket
        break;
      case CommandKind::Ota:
      case CommandKind::Unknown: res = CommandResult::Unsupported; break;
    }
    state_.recent_commands.add(c.id, res);
  }
  const size_t n = build_ws_command_result(c.id, res, g_text, sizeof g_text);
  if (n > 0) ws_.send_text(g_text, n);
}

void PushSession::on_text(const char* data, size_t len, uint32_t now_ms) {
  last_rx_ms_ = now_ms;
  if (len > 16384 || len > max_msg_) return;  // §12.1: discarded unread
  static WsMessage msg;
  static DeviceConfig cfg;
  cfg = settings_.config;
  switch (parse_ws_text(data, len, msg, cfg)) {
    case WsType::Welcome:
      state_kind_ = Kind::Ready;
      heartbeat_s_ = msg.welcome.heartbeat_s;
      credits_ = msg.welcome.credits;
      max_msg_ = msg.welcome.max_message_bytes < caps_.max_message_bytes ? msg.welcome.max_message_bytes
                                                                         : caps_.max_message_bytes;
      break;
    case WsType::Config:
      settings_.config = cfg;
      settings_.has_config = true;
      heartbeat_s_ = cfg.heartbeat_s;
      if (cfg.brightness >= 0 && caps_.brightness_control)
        display_.set_brightness(static_cast<uint8_t>(cfg.brightness));
      break;
    case WsType::Command: {
      PushAction a = PushAction::None;
      handle_command(msg.command, a);
      if (a == PushAction::Restart) {
        ws_.close(1000);
        pending_ = PushAction::Restart;
      }
      break;
    }
    case WsType::Error:
    case WsType::Unknown:
    case WsType::Invalid: break;  // unknown types are ignored (§6.3)
  }
}

void PushSession::on_binary(const uint8_t* data, size_t len, uint32_t now_ms) {
  last_rx_ms_ = now_ms;
  if (len > max_msg_) {
    FrameHeader h;
    const uint32_t id = parse_frame_header(data, len, h) == FrameError::None ? h.frame_id : 0;
    asm_.reset();
    send_ack(id, "error", "too_large");
    return;
  }
  const AssemblyResult r = asm_.on_message(data, len);
  if (r.aborted_previous) send_ack(r.aborted_frame_id, "error", "bad_header");
  switch (r.kind) {
    case AssemblyResult::Kind::InProgress:
    case AssemblyResult::Kind::Ignored: break;
    case AssemblyResult::Kind::Failed:
      send_ack(r.frame_id, "error", frame_error_ack_code(r.error));
      break;
    case AssemblyResult::Kind::Complete: {
      const FrameHeader& h = asm_.header();
      const RefreshMode mode = (h.full_refresh() || !display_.supports_partial()) ? RefreshMode::Full
                                                                                  : RefreshMode::Partial;
      if (display_.present(mode)) {
        ++frames_shown_;
        state_.frame_id = h.frame_id;
        send_ack(h.frame_id, "shown", nullptr);
      } else {
        send_ack(h.frame_id, "error", "decode_error");
      }
      break;
    }
  }
}

void PushSession::schedule_reconnect(uint32_t now_ms, bool after_restart, bool replaced) {
  if (state_kind_ != Kind::Closed && now_ms - opened_ms_ >= 60000u) failures_ = 0;  // healthy 60 s
  state_kind_ = Kind::Closed;
  asm_.reset();
  if (after_restart) reconnect_delay_ms_ = reconnect_delay_after_restart_ms(rng_);
  else reconnect_delay_ms_ = pixelhub::reconnect_delay_ms(failures_, rng_);
  if (replaced && reconnect_delay_ms_ < 60000u) reconnect_delay_ms_ = 60000u;  // §6.7 4003
  if (failures_ < 32) ++failures_;
}

PushAction PushSession::on_close(uint16_t code, uint32_t now_ms) {
  if (pending_ == PushAction::Restart) {
    pending_ = PushAction::None;
    state_kind_ = Kind::Closed;
    return PushAction::Restart;
  }
  switch (code) {
    case 4001:
      state_kind_ = Kind::Closed;
      return PushAction::EraseToken;
    case 4004:
      state_kind_ = Kind::Closed;
      return PushAction::SwitchToPull;
    case 1001: schedule_reconnect(now_ms, true, false); break;
    case 4003: schedule_reconnect(now_ms, false, true); break;
    default: schedule_reconnect(now_ms, false, false); break;
  }
  return PushAction::Reconnect;
}

PushAction PushSession::on_handshake_failed(int http_status, uint32_t now_ms) {
  schedule_reconnect(now_ms, false, false);
  if (http_status >= 400 && http_status < 500) return PushAction::CheckConfig;
  return PushAction::Reconnect;
}

PushAction PushSession::tick(uint32_t now_ms) {
  if (state_kind_ == Kind::Closed) return PushAction::None;
  if (now_ms - last_rx_ms_ > 3000u * heartbeat_s_) {
    ws_.close(1000);  // dead connection (§6.8)
    schedule_reconnect(now_ms, false, false);
    return PushAction::Reconnect;
  }
  const uint32_t status_every_ms =
      1000u * (settings_.has_config ? settings_.config.status_interval_s : 3600u);
  if (state_kind_ == Kind::Ready && now_ms - last_status_ms_ >= status_every_ms) send_status(now_ms);
  return PushAction::None;
}

bool PushSession::send_input(const InputEvent* ev, size_t n) {
  if (state_kind_ != Kind::Ready) return false;
  const size_t len = build_ws_input(ev, n, g_text, sizeof g_text);
  return len > 0 && ws_.send_text(g_text, len);
}

}  // namespace pixelhub
