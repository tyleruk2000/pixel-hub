// Device side of the HTTP API (/api/device/v1), on top of a small transport
// interface the platform implements (Arduino HTTPClient on ESP32, a scripted
// fake in host tests). Bodies are read in bounded pieces; frame bodies go
// straight into the decoder, JSON bodies into one bounded scratch buffer.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/frame_assembler.h"
#include "pixelhub/http_meta.h"
#include "pixelhub/messages.h"

namespace pixelhub {

// Negative statuses from HttpTransport::perform.
namespace transport_error {
constexpr int kConnect = -1;   // DNS, TCP connect, TLS
constexpr int kTimeout = -2;   // no response, or the body stalled
constexpr int kProtocol = -4;  // malformed HTTP, body shorter than Content-Length
}  // namespace transport_error

struct HttpRequest {
  const char* method = "GET";
  const char* path = "";            // relative to <base>/api/device/v1/, e.g. "frame"
  const char* bearer = nullptr;     // Authorization: Bearer <bearer>; never in the URL
  const char* if_none_match = nullptr;
  const char* body = nullptr;       // JSON (Content-Type: application/json)
  size_t body_len = 0;
};

class HttpResponseSink {
 public:
  virtual ~HttpResponseSink() = default;
  virtual void on_status(int status) = 0;
  virtual void on_header(const char* name, const char* value) = 0;
  // Called once before the body; content_length -1 if unknown. Return false
  // to skip (close without reading) the body.
  virtual bool on_body_start(int64_t content_length) = 0;
  // Return false to abort reading.
  virtual bool on_body(const uint8_t* data, size_t len) = 0;
};

class HttpTransport {
 public:
  virtual ~HttpTransport() = default;
  // One request/response. Returns the HTTP status once a status line was
  // received — also when the sink declined or stopped the body (the
  // connection is then closed) — or a negative transport_error when no
  // response arrived or the body broke off for a network reason.
  virtual int perform(const HttpRequest& req, HttpResponseSink& sink) = 0;
};

enum class ApiOutcome : uint8_t {
  Ok,            // 2xx
  NotModified,   // 304
  TokenRevoked,  // 401 token_revoked / token_unknown: erase the token (§3.5)
  Unauthorized,  // other 401 (bad_secret, or no parseable body)
  Forbidden,     // 403 (pairing_rejected)
  NotFound,      // 404
  Gone,          // 410
  RateLimited,   // 429
  ClientError,   // other 4xx
  ServerError,   // 5xx
  Network,       // no HTTP response
  BadResponse,   // 2xx with an invalid body
};

struct ApiResult {
  int http = 0;
  ApiOutcome outcome = ApiOutcome::Network;
  ErrorBody error;
  bool has_error_body = false;
  ResponseMeta meta;
  FrameError frame_error = FrameError::None;  // GET frame only

  bool ok() const { return outcome == ApiOutcome::Ok || outcome == ApiOutcome::NotModified; }
  // Worth retrying within the wake (§5.4): transport failures, 5xx and 429.
  bool transient() const {
    return outcome == ApiOutcome::Network || outcome == ApiOutcome::ServerError ||
           outcome == ApiOutcome::RateLimited;
  }
  uint32_t retry_after_s() const {
    if (meta.has_retry_after) return meta.retry_after_s;
    if (has_error_body && error.has_retry_after) return error.retry_after_s;
    return 0;
  }
};

class DeviceApi {
 public:
  // Scratch must hold the largest JSON body accepted (16 KiB config, §12.1).
  static constexpr size_t kScratchSize = 16 * 1024 + 1;

  explicit DeviceApi(HttpTransport& t) : transport_(t) {}

  ApiResult get_info(ServerInfo& out);
  // A cold boot MAY update capabilities. Never send a token before verifying server_id.
  bool announce_capabilities(const char* server_id, const char* token, const Capabilities& caps);
  ApiResult register_device(const Capabilities& caps, RegisterResponse& out);
  ApiResult poll_pairing(const char* pairing_id, const char* poll_secret, PairingStatus& out);
  // `etag` in/out: the stored config ETag ("c3"), "" if none.
  ApiResult get_config(const char* token, char* etag, size_t etag_cap, DeviceConfig& out);
  // On 200 the body is decoded into the assembler's target framebuffer and
  // checked (length, CRC); result.frame_error says why a frame was refused.
  ApiResult get_frame(const char* token, const char* if_none_match, FrameAssembler& assembler,
                      uint16_t native_w, uint16_t native_h);
  ApiResult post_status(const char* token, const char* json, size_t len);
  ApiResult post_input(const char* token, const char* json, size_t len);
  ApiResult post_unpair(const char* token);

 private:
  ApiResult json_request(const HttpRequest& req, size_t body_limit);
  ApiResult classify(int status, ApiResult r);

  HttpTransport& transport_;
  size_t body_len_ = 0;
};

// The scratch buffer JSON bodies are read into (static, one per program).
char* api_scratch();

}  // namespace pixelhub
