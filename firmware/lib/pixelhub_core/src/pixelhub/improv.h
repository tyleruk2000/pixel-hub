// Improv Wi-Fi over serial (https://www.improv-wifi.com/serial/), device
// side: lets ESP Web Tools set Wi-Fi credentials right after flashing.
//
// Packet: "IMPROV" | version 1 | type | length | data[length] | checksum,
// checksum = (sum of all preceding bytes) & 0xFF. The client
// (@improv-wifi/serial-sdk 3.0.0, used by ESP Web Tools 10.5.2) appends a
// newline; this device does the same. RPC command data: [command, length,
// payload...]; RPC result data: [command, length, (strlen, bytes)...].
// Improv carries only SSID and password; the PixelHub server URL still comes
// from mDNS or the captive portal.
#pragma once

#include <cstddef>
#include <cstdint>

namespace pixelhub {

namespace improv {
enum State : uint8_t { kStopped = 0x00, kReady = 0x02, kProvisioning = 0x03, kProvisioned = 0x04 };
enum Error : uint8_t {
  kNoError = 0x00,
  kInvalidRpc = 0x01,
  kUnknownRpc = 0x02,
  kUnableToConnect = 0x03,
  kBadHostname = 0x05,
  kUnknown = 0xFF,
};
enum Type : uint8_t { kCurrentState = 0x01, kErrorState = 0x02, kRpc = 0x03, kRpcResult = 0x04 };
enum Command : uint8_t {
  kWifiSettings = 0x01,
  kRequestState = 0x02,
  kRequestInfo = 0x03,
  kRequestScan = 0x04,
};
constexpr size_t kMaxPacket = 6 + 3 + 255 + 1 + 1;  // header, ver/type/len, data, checksum, \n
}  // namespace improv

struct ImprovRequest {
  enum class Kind : uint8_t { WifiSettings, RequestState, RequestInfo, RequestScan, Unknown, Invalid };
  Kind kind = Kind::Invalid;
  uint8_t command = 0;
  char ssid[33] = {0};
  char password[65] = {0};
};

class ImprovParser {
 public:
  // Feed one received byte. Returns true when a whole packet ended with this
  // byte; `out` then says what it was (Invalid for a bad checksum, version
  // or layout). Other serial traffic is skipped.
  bool feed(uint8_t byte, ImprovRequest& out);
  void reset() { n_ = 0; }

 private:
  uint8_t buf_[6 + 3 + 255 + 1];
  size_t n_ = 0;
};

// Builders: return bytes written (0 if it did not fit). Each ends with '\n'.
size_t improv_state(uint8_t state, uint8_t* out, size_t cap);
size_t improv_error(uint8_t error, uint8_t* out, size_t cap);
// `strings` may be empty (n = 0): an empty result (e.g. end of a scan).
size_t improv_result(uint8_t command, const char* const* strings, size_t n, uint8_t* out, size_t cap);

}  // namespace pixelhub
