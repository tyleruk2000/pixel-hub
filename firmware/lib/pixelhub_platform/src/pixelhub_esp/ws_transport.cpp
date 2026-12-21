#include "pixelhub_esp/ws_transport.h"

#include <Arduino.h>
#include <esp_websocket_client.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>

#include <cstdio>
#include <cstring>

#include "pixelhub/strutil.h"

namespace pixelhub_esp {

namespace {
SemaphoreHandle_t g_mutex = nullptr;
uint8_t g_msg[EspWsClient::kMaxMessage];  // one message at a time

void handler(void* arg, esp_event_base_t, int32_t id, void* data) {
  static_cast<EspWsClient*>(arg)->on_event(id, data);
}
}  // namespace

void EspWsClient::attach(pixelhub::PushSession* session) {
  session_ = session;
  if (g_mutex == nullptr) g_mutex = xSemaphoreCreateRecursiveMutex();
}

void EspWsClient::lock() { xSemaphoreTakeRecursive(g_mutex, portMAX_DELAY); }
void EspWsClient::unlock() { xSemaphoreGiveRecursive(g_mutex); }

bool EspWsClient::start(const char* base_url, const char* token) {
  stop();
  // base_url is a validated "http://host[:port]".
  if (base_url == nullptr || std::strncmp(base_url, "http://", 7) != 0 || !pixelhub::is_device_token(token))
    return false;
  std::snprintf(uri_, sizeof uri_, "ws://%s/api/device/v1/ws", base_url + 7);
  std::snprintf(headers_, sizeof headers_, "Authorization: Bearer %s\r\n", token);
  esp_websocket_client_config_t cfg;
  std::memset(&cfg, 0, sizeof cfg);
  cfg.uri = uri_;
  cfg.subprotocol = "pixelhub.device.v1";
  cfg.headers = headers_;
  cfg.user_agent = "PixelHub-firmware/" PIXELHUB_FIRMWARE_VERSION;
  cfg.disable_auto_reconnect = true;
  cfg.buffer_size = 4096;       // received in pieces of this size, reassembled below
  cfg.task_stack = 8192;        // the session decodes and presents in this task
  cfg.ping_interval_sec = 10;   // our own pings (§6.8 MAY)
  cfg.pingpong_timeout_sec = 0;  // dead-connection rule is the session's (3 × heartbeat_s)
  cfg.disable_pingpong_discon = true;
  opened_ = ended_ = false;
  close_code_ = close_request_ = 0;
  fill_ = 0;
  oversized_ = false;
  esp_websocket_client_handle_t c = esp_websocket_client_init(&cfg);
  if (c == nullptr) return false;
  esp_websocket_register_events(c, WEBSOCKET_EVENT_ANY, handler, this);
  if (esp_websocket_client_start(c) != ESP_OK) {
    esp_websocket_client_destroy(c);
    return false;
  }
  client_ = c;
  return true;
}

void EspWsClient::stop() {
  if (client_ == nullptr) return;
  auto c = static_cast<esp_websocket_client_handle_t>(client_);
  client_ = nullptr;
  esp_websocket_client_stop(c);
  esp_websocket_client_destroy(c);
}

bool EspWsClient::send_text(const char* data, size_t len) {
  auto c = static_cast<esp_websocket_client_handle_t>(client_);
  if (c == nullptr || !esp_websocket_client_is_connected(c)) return false;
  return esp_websocket_client_send_text(c, data, static_cast<int>(len), pdMS_TO_TICKS(5000)) ==
         static_cast<int>(len);
}

void EspWsClient::close(uint16_t code) { close_request_ = code ? code : 1000; }

EspWsClient::Event EspWsClient::poll() {
  Event e;
  if (client_ == nullptr) return e;
  if (close_request_ != 0 && !ended_) {
    const uint16_t code = close_request_;
    close_request_ = 0;
    esp_websocket_client_close_with_code(static_cast<esp_websocket_client_handle_t>(client_), code,
                                         nullptr, 0, pdMS_TO_TICKS(2000));
    ended_ = true;
  }
  if (!ended_) return e;
  e.kind = Event::Kind::Closed;
  e.close_code = close_code_;
  e.was_open = opened_;
  stop();
  return e;
}

void EspWsClient::on_event(int32_t id, void* data) {
  const auto* d = static_cast<const esp_websocket_event_data_t*>(data);
  const uint32_t now = millis();
  switch (id) {
    case WEBSOCKET_EVENT_CONNECTED:
      opened_ = true;
      lock();
      session_->on_open(now);
      unlock();
      break;
    case WEBSOCKET_EVENT_DISCONNECTED:
    case WEBSOCKET_EVENT_CLOSED:
    case WEBSOCKET_EVENT_ERROR:
      ended_ = true;
      break;
    case WEBSOCKET_EVENT_DATA: {
      if (d == nullptr) break;
      const uint8_t op = d->op_code;
      if (op == 0x08) {  // close frame: 2-byte big-endian code first
        if (d->data_len >= 2)
          close_code_ = static_cast<uint16_t>((static_cast<uint8_t>(d->data_ptr[0]) << 8) |
                                              static_cast<uint8_t>(d->data_ptr[1]));
        break;
      }
      if (op == 0x09 || op == 0x0A) {  // ping / pong: activity
        lock();
        session_->on_ping(now);
        unlock();
        break;
      }
      if (op != 0x01 && op != 0x02 && op != 0x00) break;
      if (d->payload_offset == 0) {
        fill_ = 0;
        oversized_ = d->payload_len < 0 || static_cast<size_t>(d->payload_len) > kMaxMessage;
        if (oversized_ && op == 0x02) {
          lock();
          session_->on_oversized(reinterpret_cast<const uint8_t*>(d->data_ptr),
                                 d->data_len < 64 ? static_cast<size_t>(d->data_len) : 64, now);
          unlock();
        }
      }
      if (oversized_ || d->data_len < 0) break;
      if (static_cast<size_t>(d->payload_offset) != fill_ ||
          fill_ + static_cast<size_t>(d->data_len) > kMaxMessage) {
        oversized_ = true;  // out-of-order piece: drop the message
        break;
      }
      std::memcpy(g_msg + fill_, d->data_ptr, static_cast<size_t>(d->data_len));
      fill_ += static_cast<size_t>(d->data_len);
      if (fill_ == static_cast<size_t>(d->payload_len)) {
        lock();
        if (op == 0x01) session_->on_text(reinterpret_cast<const char*>(g_msg), fill_, now);
        else session_->on_binary(g_msg, fill_, now);
        unlock();
        fill_ = 0;
      }
      break;
    }
    default: break;
  }
}

}  // namespace pixelhub_esp
