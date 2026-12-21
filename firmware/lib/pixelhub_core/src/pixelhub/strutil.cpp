#include "pixelhub/strutil.h"

#include <cstring>

namespace pixelhub {

bool copy_str(char* dst, size_t cap, const char* src) {
  if (dst == nullptr || cap == 0) return false;
  if (src == nullptr) {
    dst[0] = '\0';
    return false;
  }
  return copy_str(dst, cap, src, std::strlen(src));
}

bool copy_str(char* dst, size_t cap, const char* src, size_t len) {
  if (dst == nullptr || cap == 0) return false;
  if (src == nullptr || len >= cap) {
    dst[0] = '\0';
    return false;
  }
  std::memcpy(dst, src, len);
  dst[len] = '\0';
  return true;
}

static char lower(char c) { return (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c; }

bool ieq(const char* a, const char* b) {
  if (a == nullptr || b == nullptr) return false;
  while (*a && *b) {
    if (lower(*a) != lower(*b)) return false;
    ++a;
    ++b;
  }
  return *a == *b;
}

bool parse_u32(const char* s, size_t len, uint32_t& out) {
  if (s == nullptr || len == 0 || len > 10) return false;
  uint64_t v = 0;
  for (size_t i = 0; i < len; ++i) {
    if (s[i] < '0' || s[i] > '9') return false;
    v = v * 10u + static_cast<uint64_t>(s[i] - '0');
  }
  if (v > 0xFFFFFFFFull) return false;
  out = static_cast<uint32_t>(v);
  return true;
}

bool parse_u32(const char* s, uint32_t& out) {
  return s != nullptr && parse_u32(s, std::strlen(s), out);
}

bool parse_hex32_lower(const char* s, uint32_t& out) {
  if (s == nullptr || std::strlen(s) != 8) return false;
  uint32_t v = 0;
  for (int i = 0; i < 8; ++i) {
    const char c = s[i];
    uint32_t d;
    if (c >= '0' && c <= '9') d = static_cast<uint32_t>(c - '0');
    else if (c >= 'a' && c <= 'f') d = static_cast<uint32_t>(c - 'a' + 10);
    else return false;
    v = (v << 4) | d;
  }
  out = v;
  return true;
}

static bool b64url_char(char c) {
  return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' ||
         c == '_';
}

bool is_base64url(const char* s, size_t min_len, size_t max_len) {
  if (s == nullptr) return false;
  size_t n = 0;
  for (; s[n]; ++n) {
    if (n >= max_len || !b64url_char(s[n])) return false;
  }
  return n >= min_len;
}

bool is_id_chars(const char* s, size_t min_len, size_t max_len, bool allow_dot) {
  if (s == nullptr) return false;
  size_t n = 0;
  for (; s[n]; ++n) {
    if (n >= max_len) return false;
    if (!b64url_char(s[n]) && !(allow_dot && s[n] == '.')) return false;
  }
  return n >= min_len;
}

bool is_printable_ascii(const char* s, size_t min_len, size_t max_len) {
  if (s == nullptr) return false;
  size_t n = 0;
  for (; s[n]; ++n) {
    if (n >= max_len) return false;
    const unsigned char c = static_cast<unsigned char>(s[n]);
    if (c < 0x20 || c > 0x7E) return false;
  }
  return n >= min_len;
}

bool is_clean_utf8(const char* s, size_t max_cp) {
  if (s == nullptr) return false;
  const unsigned char* p = reinterpret_cast<const unsigned char*>(s);
  size_t cps = 0;
  while (*p) {
    const unsigned char c = *p;
    size_t extra;
    uint32_t cp;
    if (c < 0x20) return false;
    if (c < 0x80) {
      extra = 0;
      cp = c;
    } else if ((c & 0xE0) == 0xC0) {
      extra = 1;
      cp = c & 0x1Fu;
    } else if ((c & 0xF0) == 0xE0) {
      extra = 2;
      cp = c & 0x0Fu;
    } else if ((c & 0xF8) == 0xF0) {
      extra = 3;
      cp = c & 0x07u;
    } else {
      return false;
    }
    ++p;
    for (size_t i = 0; i < extra; ++i, ++p) {
      if ((*p & 0xC0) != 0x80) return false;
      cp = (cp << 6) | (*p & 0x3Fu);
    }
    const uint32_t min_cp[] = {0, 0x80, 0x800, 0x10000};
    if (cp < min_cp[extra] || cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) return false;
    if (++cps > max_cp) return false;
  }
  return true;
}

bool is_device_token(const char* s) {
  return s != nullptr && std::strncmp(s, "phd1_", 5) == 0 && std::strlen(s) == 48 &&
         is_base64url(s + 5, 43, 43);
}

bool is_server_id(const char* s) {
  if (s == nullptr || std::strncmp(s, "srv_", 4) != 0 || std::strlen(s) != 20) return false;
  for (int i = 4; i < 20; ++i) {
    const char c = s[i];
    if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
  }
  return true;
}

bool is_pairing_id(const char* s) {
  return s != nullptr && std::strncmp(s, "pr_", 3) == 0 && is_base64url(s + 3, 16, 32);
}

bool is_pairing_code(const char* s) {
  static const char kAlphabet[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  if (s == nullptr || std::strlen(s) != 7 || s[3] != '-') return false;
  for (int i = 0; i < 7; ++i) {
    if (i == 3) continue;
    if (s[i] == '\0' || std::strchr(kAlphabet, s[i]) == nullptr) return false;
  }
  return true;
}

bool is_frame_etag(const char* s) {
  if (!is_printable_ascii(s, 3, 66)) return false;  // 64 + quotes (PROTOCOL-NOTES N8)
  const size_t n = std::strlen(s);
  if (s[0] != '"' || s[n - 1] != '"') return false;
  for (size_t i = 1; i + 1 < n; ++i)
    if (s[i] == '"' || s[i] == '\\') return false;
  return true;
}

bool is_semver(const char* s) {
  if (!is_printable_ascii(s, 5, 32)) return false;
  const char* p = s;
  for (int part = 0; part < 3; ++part) {
    if (*p < '0' || *p > '9') return false;
    while (*p >= '0' && *p <= '9') ++p;
    if (part < 2) {
      if (*p != '.') return false;
      ++p;
    }
  }
  // Spec (N6 resolution): (-pre)?(+build)? with [0-9A-Za-z.-]+ each.
  auto suffix = [&p](char lead) {
    if (*p != lead) return true;
    ++p;
    if (*p == '\0' || *p == '+') return false;
    for (; *p && *p != '+'; ++p)
      if (!((*p >= '0' && *p <= '9') || (*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
            *p == '.' || *p == '-'))
        return false;
    return true;
  };
  if (!suffix('-')) return false;
  if (*p == '+') {
    ++p;
    if (*p == '\0') return false;
    for (; *p; ++p)
      if (!((*p >= '0' && *p <= '9') || (*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
            *p == '.' || *p == '-'))
        return false;
  }
  return *p == '\0';
}

bool normalise_base_url(const char* in, char* out, size_t cap) {
  if (in == nullptr || out == nullptr || cap == 0) return false;
  out[0] = '\0';
  if (!is_printable_ascii(in, 8, 128) || std::strncmp(in, "http://", 7) != 0) return false;
  const char* host = in + 7;
  size_t n = std::strlen(host);
  while (n > 0 && host[n - 1] == '/') --n;  // trailing slashes
  if (n == 0) return false;
  size_t colons = 0;
  for (size_t i = 0; i < n; ++i) {
    const char c = host[i];
    const bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
                    c == '.' || c == '-' || c == ':';
    if (!ok) return false;  // '/', '@', '?', '#', '[' (IPv6 literals unsupported), spaces
    if (c == ':') {
      if (++colons > 1 || i == 0) return false;
      uint32_t port;
      if (!parse_u32(host + i + 1, n - i - 1, port) || port < 1 || port > 65535) return false;
      break;
    }
  }
  if (7 + n >= cap) return false;
  std::memcpy(out, in, 7 + n);
  out[7 + n] = '\0';
  return true;
}

static int64_t days_from_civil(int64_t y, unsigned m, unsigned d) {
  y -= m <= 2;
  const int64_t era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = static_cast<unsigned>(y - era * 400);
  const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + static_cast<int64_t>(doe) - 719468;
}

static bool digits(const char* s, int n, int& out) {
  int v = 0;
  for (int i = 0; i < n; ++i) {
    if (s[i] < '0' || s[i] > '9') return false;
    v = v * 10 + (s[i] - '0');
  }
  out = v;
  return true;
}

bool parse_rfc3339(const char* s, int64_t& epoch_s) {
  if (s == nullptr || std::strlen(s) < 20 || std::strlen(s) > 40) return false;
  int Y, M, D, h, m, sec;
  if (!digits(s, 4, Y) || s[4] != '-' || !digits(s + 5, 2, M) || s[7] != '-' ||
      !digits(s + 8, 2, D) || (s[10] != 'T' && s[10] != 't') || !digits(s + 11, 2, h) ||
      s[13] != ':' || !digits(s + 14, 2, m) || s[16] != ':' || !digits(s + 17, 2, sec))
    return false;
  if (M < 1 || M > 12 || D < 1 || D > 31 || h > 23 || m > 59 || sec > 60) return false;
  const char* p = s + 19;
  if (*p == '.') {
    ++p;
    if (*p < '0' || *p > '9') return false;
    while (*p >= '0' && *p <= '9') ++p;
  }
  int64_t offset = 0;
  if (*p == 'Z' || *p == 'z') {
    ++p;
  } else if (*p == '+' || *p == '-') {
    int oh, om;
    if (!digits(p + 1, 2, oh) || p[3] != ':' || !digits(p + 4, 2, om) || oh > 23 || om > 59)
      return false;
    offset = (oh * 3600 + om * 60) * (*p == '-' ? -1 : 1);
    p += 6;
  } else {
    return false;
  }
  if (*p != '\0') return false;
  const int64_t days = days_from_civil(Y, static_cast<unsigned>(M), static_cast<unsigned>(D));
  epoch_s = days * 86400 + h * 3600 + m * 60 + sec - offset;
  return true;
}

bool parse_hhmm(const char* s, uint16_t& minutes) {
  int h, m;
  if (s == nullptr || std::strlen(s) != 5 || !digits(s, 2, h) || s[2] != ':' || !digits(s + 3, 2, m) ||
      h > 23 || m > 59)
    return false;
  minutes = static_cast<uint16_t>(h * 60 + m);
  return true;
}

void format_hhmm(int64_t epoch_s, int32_t utc_offset_s, char out[6]) {
  int64_t t = (epoch_s + utc_offset_s) % 86400;
  if (t < 0) t += 86400;
  const int h = static_cast<int>(t / 3600), m = static_cast<int>((t / 60) % 60);
  out[0] = static_cast<char>('0' + h / 10);
  out[1] = static_cast<char>('0' + h % 10);
  out[2] = ':';
  out[3] = static_cast<char>('0' + m / 10);
  out[4] = static_cast<char>('0' + m % 10);
  out[5] = '\0';
}

}  // namespace pixelhub
