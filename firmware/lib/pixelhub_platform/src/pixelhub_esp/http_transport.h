// HttpTransport over Arduino-ESP32's HTTPClient (LGPL-2.1, part of the core).
// Plain http only in this version: https needs WiFiClientSecure and a trust
// decision (§13.3 pinning) that is not implemented yet.
// One keep-alive connection per wake. Bodies are read from the socket in
// 1460-byte pieces into a static buffer and handed to the sink; nothing is
// buffered whole. Timeouts (§12.1 defaults): connect 5 s, response 15 s,
// frame body 60 s.
#pragma once

#include "pixelhub/device_api.h"

namespace pixelhub_esp {

class ArduinoHttpTransport : public pixelhub::HttpTransport {
 public:
  // `base_url`: "http://host:port" or "https://host:port" (no trailing /).
  bool set_base_url(const char* base_url);
  const char* base_url() const { return base_; }
  int perform(const pixelhub::HttpRequest& req, pixelhub::HttpResponseSink& sink) override;
  void end();  // close the keep-alive connection

 private:
  char base_[129] = {0};
};

}  // namespace pixelhub_esp
