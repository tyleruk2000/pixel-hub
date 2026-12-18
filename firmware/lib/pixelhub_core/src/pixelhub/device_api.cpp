#include "pixelhub/device_api.h"

#include <cstdio>
#include <cstring>

#include "pixelhub/strutil.h"

namespace pixelhub {

namespace {

char g_scratch[DeviceApi::kScratchSize];
char g_registration[8192 + 1];  // shared by pairing and authenticated capability updates

// Collects headers into ResponseMeta and a bounded JSON body into scratch.
// A body larger than `limit` is not read at all (§12.4: discarded unread).
class JsonSink : public HttpResponseSink {
 public:
  JsonSink(ResponseMeta& meta, size_t limit) : meta_(meta), limit_(limit) {}
  void on_status(int status) override { status_ = status; }
  void on_header(const char* name, const char* value) override { meta_.collect(name, value); }
  bool on_body_start(int64_t content_length) override {
    if (content_length > static_cast<int64_t>(limit_)) {
      overflow_ = true;
      return false;
    }
    return true;
  }
  bool on_body(const uint8_t* data, size_t len) override {
    if (len > limit_ - len_) {
      overflow_ = true;
      return false;
    }
    std::memcpy(g_scratch + len_, data, len);
    len_ += len;
    g_scratch[len_] = '\0';
    return true;
  }
  size_t len() const { return len_; }
  bool overflow() const { return overflow_; }

 private:
  ResponseMeta& meta_;
  size_t limit_;
  size_t len_ = 0;
  int status_ = 0;
  bool overflow_ = false;
};

class FrameSink : public HttpResponseSink {
 public:
  FrameSink(ResponseMeta& meta, FrameAssembler& a, uint16_t w, uint16_t h)
      : meta_(meta), json_(meta, 4096), a_(a), w_(w), h_(h) {}
  void on_status(int status) override { status_ = status; }
  void on_header(const char* name, const char* value) override { meta_.collect(name, value); }
  bool on_body_start(int64_t content_length) override {
    if (status_ != 200) return json_.on_body_start(content_length);  // error body
    started_ = true;
    FrameHeader fh;
    error_ = meta_to_frame_header(meta_, content_length, w_, h_, fh);
    if (error_ == FrameError::None) error_ = a_.begin_frame(fh);
    return error_ == FrameError::None;
  }
  bool on_body(const uint8_t* data, size_t len) override {
    if (status_ != 200) return json_.on_body(data, len);
    if (error_ != FrameError::None) return false;
    error_ = a_.feed_payload(data, len);
    return error_ == FrameError::None;
  }
  bool started() const { return started_; }
  FrameError finish() {
    if (!started_) return FrameError::Incomplete;
    if (error_ != FrameError::None) return error_;
    return a_.finish_frame();
  }
  const JsonSink& json() const { return json_; }

 private:
  ResponseMeta& meta_;
  JsonSink json_;
  FrameAssembler& a_;
  uint16_t w_, h_;
  int status_ = 0;
  bool started_ = false;
  FrameError error_ = FrameError::None;
};

}  // namespace

char* api_scratch() { return g_scratch; }

ApiResult DeviceApi::classify(int status, ApiResult r) {
  r.http = status;
  if (status < 0) {
    r.outcome = ApiOutcome::Network;
    return r;
  }
  if (status >= 400 && body_len_ > 0)
    r.has_error_body = parse_error_body(g_scratch, body_len_, r.error);
  if (status == 304) r.outcome = ApiOutcome::NotModified;
  else if (status >= 200 && status < 300) r.outcome = ApiOutcome::Ok;
  else if (status == 401) {
    const bool revoked = r.has_error_body && (std::strcmp(r.error.code, "token_revoked") == 0 ||
                                              std::strcmp(r.error.code, "token_unknown") == 0);
    r.outcome = revoked ? ApiOutcome::TokenRevoked : ApiOutcome::Unauthorized;
  } else if (status == 403) r.outcome = ApiOutcome::Forbidden;
  else if (status == 404) r.outcome = ApiOutcome::NotFound;
  else if (status == 410) r.outcome = ApiOutcome::Gone;
  else if (status == 429) r.outcome = ApiOutcome::RateLimited;
  else if (status >= 500) r.outcome = ApiOutcome::ServerError;
  else r.outcome = ApiOutcome::ClientError;
  return r;
}

ApiResult DeviceApi::json_request(const HttpRequest& req, size_t body_limit) {
  ApiResult r;
  JsonSink sink(r.meta, body_limit);
  const int status = transport_.perform(req, sink);
  body_len_ = sink.overflow() ? 0 : sink.len();
  if (sink.overflow() && status >= 200 && status < 300) {
    r.http = status;
    r.outcome = ApiOutcome::BadResponse;
    return r;
  }
  return classify(status, r);
}

ApiResult DeviceApi::get_info(ServerInfo& out) {
  HttpRequest req;
  req.path = "info";
  ApiResult r = json_request(req, 4096);
  if (r.outcome == ApiOutcome::Ok && !parse_server_info(g_scratch, body_len_, out))
    r.outcome = ApiOutcome::BadResponse;
  return r;
}

bool DeviceApi::announce_capabilities(const char* server_id, const char* token,
                                      const Capabilities& caps) {
  ServerInfo info;
  if (get_info(info).outcome != ApiOutcome::Ok || !info.speaks_v1 ||
      std::strcmp(info.server_id, server_id) != 0) return false;
  const size_t n = build_register_request(caps, g_registration, sizeof g_registration);
  if (!n) return false;
  HttpRequest req;
  req.method = "POST";
  req.path = "capabilities";
  req.bearer = token;
  req.body = g_registration;
  req.body_len = n;
  return json_request(req, 4096).http == 204;
}

ApiResult DeviceApi::register_device(const Capabilities& caps, RegisterResponse& out) {
  auto& body = g_registration;
  const size_t n = build_register_request(caps, body, sizeof body);
  ApiResult r;
  if (n == 0) {
    r.outcome = ApiOutcome::BadResponse;  // our own document failed validation
    return r;
  }
  HttpRequest req;
  req.method = "POST";
  req.path = "register";
  req.body = body;
  req.body_len = n;
  r = json_request(req, 4096);
  if (r.outcome == ApiOutcome::Ok && !parse_register_response(g_scratch, body_len_, out))
    r.outcome = ApiOutcome::BadResponse;
  return r;
}

ApiResult DeviceApi::poll_pairing(const char* pairing_id, const char* poll_secret,
                                  PairingStatus& out) {
  ApiResult r;
  if (!is_pairing_id(pairing_id) || !is_base64url(poll_secret, 43, 43)) {
    r.outcome = ApiOutcome::BadResponse;
    return r;
  }
  char path[48];
  std::snprintf(path, sizeof path, "pairing/%s", pairing_id);
  HttpRequest req;
  req.path = path;
  req.bearer = poll_secret;
  r = json_request(req, 4096);
  if (r.outcome == ApiOutcome::Ok && !parse_pairing_status(g_scratch, body_len_, out))
    r.outcome = ApiOutcome::BadResponse;
  return r;
}

ApiResult DeviceApi::get_config(const char* token, char* etag, size_t etag_cap, DeviceConfig& out) {
  HttpRequest req;
  req.path = "config";
  req.bearer = token;
  req.if_none_match = (etag != nullptr && etag[0] != '\0') ? etag : nullptr;
  ApiResult r = json_request(req, 16384);
  if (r.outcome == ApiOutcome::Ok) {
    if (!parse_config(g_scratch, body_len_, out)) {
      r.outcome = ApiOutcome::BadResponse;
    } else if (etag != nullptr) {
      if (!r.meta.has_etag || !copy_str(etag, etag_cap, r.meta.etag)) etag[0] = '\0';
    }
  }
  return r;
}

ApiResult DeviceApi::get_frame(const char* token, const char* if_none_match,
                               FrameAssembler& assembler, uint16_t native_w, uint16_t native_h) {
  ApiResult r;
  HttpRequest req;
  req.path = "frame";
  req.bearer = token;
  req.if_none_match = (if_none_match != nullptr && if_none_match[0] != '\0') ? if_none_match : nullptr;
  FrameSink sink(r.meta, assembler, native_w, native_h);
  const int status = transport_.perform(req, sink);
  body_len_ = sink.json().overflow() ? 0 : sink.json().len();
  if (status == 200 && sink.started()) {
    // The server answered; if our checks refused the frame (headers, decode,
    // length, CRC) that is a bad response, not a network failure.
    r.http = 200;
    r.frame_error = sink.finish();
    r.outcome = r.frame_error == FrameError::None ? ApiOutcome::Ok : ApiOutcome::BadResponse;
    return r;
  }
  assembler.reset();
  if (status == 200) {  // 200 without a body
    r.http = 200;
    r.frame_error = FrameError::Incomplete;
    r.outcome = ApiOutcome::BadResponse;
    return r;
  }
  return classify(status, r);
}

ApiResult DeviceApi::post_status(const char* token, const char* json, size_t len) {
  HttpRequest req;
  req.method = "POST";
  req.path = "status";
  req.bearer = token;
  req.body = json;
  req.body_len = len;
  return json_request(req, 4096);
}

ApiResult DeviceApi::post_input(const char* token, const char* json, size_t len) {
  HttpRequest req;
  req.method = "POST";
  req.path = "input";
  req.bearer = token;
  req.body = json;
  req.body_len = len;
  return json_request(req, 4096);
}

ApiResult DeviceApi::post_unpair(const char* token) {
  HttpRequest req;
  req.method = "POST";
  req.path = "unpair";
  req.bearer = token;
  req.body = "{}";
  req.body_len = 2;
  return json_request(req, 4096);
}

}  // namespace pixelhub
