#include "pixelhub/improv.h"

#include <cstring>

namespace pixelhub {

namespace {
constexpr uint8_t kHeader[6] = {'I', 'M', 'P', 'R', 'O', 'V'};

size_t finish(uint8_t* out, size_t n, size_t cap) {
  if (n + 2 > cap) return 0;
  uint32_t sum = 0;
  for (size_t i = 0; i < n; ++i) sum += out[i];
  out[n] = static_cast<uint8_t>(sum & 0xFFu);
  out[n + 1] = '\n';
  return n + 2;
}

size_t start(uint8_t type, uint8_t* out, size_t cap) {
  if (cap < 9) return 0;
  std::memcpy(out, kHeader, 6);
  out[6] = 1;
  out[7] = type;
  out[8] = 0;
  return 9;
}

bool take_string(const uint8_t* p, size_t avail, size_t& pos, char* dst, size_t cap) {
  if (pos >= avail) return false;
  const size_t len = p[pos++];
  if (len > avail - pos || len >= cap) return false;
  std::memcpy(dst, p + pos, len);
  dst[len] = '\0';
  for (size_t i = 0; i < len; ++i)
    if (dst[i] == '\0') return false;  // embedded NUL
  pos += len;
  return true;
}
}  // namespace

bool ImprovParser::feed(uint8_t b, ImprovRequest& out) {
  if (n_ < 6) {
    if (b == kHeader[n_]) {
      buf_[n_++] = b;
    } else {
      n_ = (b == kHeader[0]) ? 1 : 0;  // resynchronise
      if (n_ == 1) buf_[0] = b;
    }
    return false;
  }
  // Version and type are checked as soon as they arrive, so text that merely
  // contains "IMPROV" (logs) cannot make the parser swallow later packets.
  if ((n_ == 6 && b != 1) || (n_ == 7 && b != improv::kRpc)) {
    n_ = (b == kHeader[0]) ? 1 : 0;
    if (n_ == 1) buf_[0] = b;
    return false;
  }
  buf_[n_++] = b;
  if (n_ < 9) return false;
  const size_t len = buf_[8];
  if (n_ < 9 + len + 1) return false;
  // Whole packet: validate.
  out = ImprovRequest{};
  uint32_t sum = 0;
  for (size_t i = 0; i < 9 + len; ++i) sum += buf_[i];
  const bool ok = buf_[6] == 1 && buf_[7] == improv::kRpc && static_cast<uint8_t>(sum & 0xFFu) == buf_[9 + len];
  const uint8_t* d = buf_ + 9;
  n_ = 0;
  if (!ok || len < 2 || static_cast<size_t>(d[1]) + 2 > len) {
    out.kind = ImprovRequest::Kind::Invalid;
    return true;
  }
  out.command = d[0];
  const uint8_t* payload = d + 2;
  const size_t plen = d[1];
  switch (d[0]) {
    case improv::kWifiSettings: {
      size_t pos = 0;
      if (!take_string(payload, plen, pos, out.ssid, sizeof out.ssid) || out.ssid[0] == '\0' ||
          !take_string(payload, plen, pos, out.password, sizeof out.password) || pos != plen) {
        out = ImprovRequest{};
        out.kind = ImprovRequest::Kind::Invalid;
        out.command = improv::kWifiSettings;
      } else {
        out.kind = ImprovRequest::Kind::WifiSettings;
      }
      break;
    }
    case improv::kRequestState: out.kind = ImprovRequest::Kind::RequestState; break;
    case improv::kRequestInfo: out.kind = ImprovRequest::Kind::RequestInfo; break;
    case improv::kRequestScan: out.kind = ImprovRequest::Kind::RequestScan; break;
    default: out.kind = ImprovRequest::Kind::Unknown; break;
  }
  return true;
}

size_t improv_state(uint8_t state, uint8_t* out, size_t cap) {
  size_t n = start(improv::kCurrentState, out, cap);
  if (n == 0 || n + 1 > cap) return 0;
  out[8] = 1;
  out[n++] = state;
  return finish(out, n, cap);
}

size_t improv_error(uint8_t error, uint8_t* out, size_t cap) {
  size_t n = start(improv::kErrorState, out, cap);
  if (n == 0 || n + 1 > cap) return 0;
  out[8] = 1;
  out[n++] = error;
  return finish(out, n, cap);
}

size_t improv_result(uint8_t command, const char* const* strings, size_t count, uint8_t* out,
                     size_t cap) {
  size_t n = start(improv::kRpcResult, out, cap);
  if (n == 0 || n + 2 > cap) return 0;
  out[n++] = command;
  const size_t len_at = n++;
  size_t total = 0;
  for (size_t i = 0; i < count; ++i) {
    const size_t len = strings[i] ? std::strlen(strings[i]) : 0;
    if (len > 255 || total + 1 + len > 253 || n + 1 + len > cap) return 0;  // data[] ≤ 255
    out[n++] = static_cast<uint8_t>(len);
    if (len) std::memcpy(out + n, strings[i], len);
    n += len;
    total += 1 + len;
  }
  out[len_at] = static_cast<uint8_t>(total);
  out[8] = static_cast<uint8_t>(total + 2);
  return finish(out, n, cap);
}

}  // namespace pixelhub
