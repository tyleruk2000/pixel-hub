#include "pixelhub_esp/http_transport.h"

#include <Arduino.h>
#include <HTTPClient.h>
#include <WiFi.h>

#include <cstring>

#include "pixelhub/strutil.h"
#include "pixelhub_esp/system.h"

namespace pixelhub_esp {

using namespace pixelhub;

namespace {

WiFiClient g_client;
HTTPClient g_http;
uint8_t g_buf[1460];

constexpr uint32_t kConnectTimeoutMs = 5000;
constexpr uint32_t kResponseTimeoutMs = 15000;
constexpr uint32_t kBodyTimeoutMs = 60000;

int map_error(int code) {
  switch (code) {
    case HTTPC_ERROR_CONNECTION_REFUSED:
    case HTTPC_ERROR_NOT_CONNECTED:
    case HTTPC_ERROR_CONNECTION_LOST: return transport_error::kConnect;
    case HTTPC_ERROR_READ_TIMEOUT: return transport_error::kTimeout;
    default: return transport_error::kProtocol;
  }
}

// Stream adaptor for bodies without Content-Length (chunked JSON):
// HTTPClient::writeToStream de-chunks and writes here.
class SinkStream : public Stream {
 public:
  explicit SinkStream(HttpResponseSink& s) : sink_(s) {}
  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t* b, size_t n) override {
    if (stopped_) return 0;
    if (!sink_.on_body(b, n)) {
      stopped_ = true;
      return 0;
    }
    return n;
  }
  int available() override { return 0; }
  int read() override { return -1; }
  int peek() override { return -1; }
  void flush() override {}
  bool stopped() const { return stopped_; }

 private:
  HttpResponseSink& sink_;
  bool stopped_ = false;
};

}  // namespace

bool ArduinoHttpTransport::set_base_url(const char* base_url) {
  return normalise_base_url(base_url, base_, sizeof base_);
}

void ArduinoHttpTransport::end() {
  g_http.end();
  g_client.stop();
}

int ArduinoHttpTransport::perform(const HttpRequest& req, HttpResponseSink& sink) {
  if (base_[0] == '\0' || WiFi.status() != WL_CONNECTED) return transport_error::kConnect;
  char url[200];
  const int n = snprintf(url, sizeof url, "%s/api/device/v1/%s", base_, req.path);
  if (n <= 0 || static_cast<size_t>(n) >= sizeof url) return transport_error::kProtocol;

  g_http.setReuse(true);
  g_http.setConnectTimeout(kConnectTimeoutMs);
  g_http.setTimeout(kResponseTimeoutMs);
  g_http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  if (!g_http.begin(g_client, url)) return transport_error::kConnect;
  size_t count = 0;
  const char* const* names = response_header_names(count);
  g_http.collectHeaders(const_cast<const char**>(names), count);
  g_http.setUserAgent("PixelHub-firmware/" PIXELHUB_FIRMWARE_VERSION);
  // Token only ever in the Authorization header, never in the URL (§6.1, §13).
  if (req.bearer != nullptr && is_printable_ascii(req.bearer, 1, 64))
    g_http.addHeader("Authorization", String("Bearer ") + req.bearer);
  if (req.if_none_match != nullptr && is_printable_ascii(req.if_none_match, 1, 66))
    g_http.addHeader("If-None-Match", req.if_none_match);
  int code;
  if (req.body != nullptr) {
    g_http.addHeader("Content-Type", "application/json; charset=utf-8");
    code = g_http.sendRequest(req.method, reinterpret_cast<uint8_t*>(const_cast<char*>(req.body)),
                              req.body_len);
  } else {
    code = g_http.sendRequest(req.method);
  }
  if (code <= 0) {
    end();
    return map_error(code);
  }
  sink.on_status(code);
  for (int i = 0; i < g_http.headers(); ++i) {
    const String v = g_http.header(i);
    if (v.length() > 0) sink.on_header(g_http.headerName(i).c_str(), v.c_str());
  }
  if (code == 204 || code == 304 || std::strcmp(req.method, "HEAD") == 0) {
    g_http.end();
    return code;
  }
  const int size = g_http.getSize();  // -1: chunked or unknown
  if (!sink.on_body_start(size)) {
    end();  // declined: close instead of draining
    return code;
  }
  if (size < 0) {
    SinkStream s(sink);
    const int w = g_http.writeToStream(&s);
    if (s.stopped()) {
      end();
      return code;
    }
    g_http.end();
    return w < 0 ? map_error(w) : code;
  }
  WiFiClient* stream = g_http.getStreamPtr();
  size_t left = static_cast<size_t>(size);
  const uint32_t start = millis();
  uint32_t last_data = start;
  while (left > 0) {
    watchdog_feed();
    if (stream == nullptr || (!stream->connected() && stream->available() == 0)) {
      end();
      return transport_error::kProtocol;  // body shorter than Content-Length
    }
    const int avail = stream->available();
    if (avail <= 0) {
      const uint32_t now = millis();
      if (now - last_data > kResponseTimeoutMs || now - start > kBodyTimeoutMs) {
        end();
        return transport_error::kTimeout;
      }
      delay(2);
      continue;
    }
    size_t want = static_cast<size_t>(avail);
    if (want > sizeof g_buf) want = sizeof g_buf;
    if (want > left) want = left;
    const int got = stream->read(g_buf, want);
    if (got <= 0) continue;
    last_data = millis();
    left -= static_cast<size_t>(got);
    if (!sink.on_body(g_buf, static_cast<size_t>(got))) {
      end();
      return code;
    }
  }
  g_http.end();  // keeps the connection for the next request of this wake
  return code;
}

}  // namespace pixelhub_esp
