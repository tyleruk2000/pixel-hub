#include "pixelhub/http_meta.h"

#include <cstring>

#include "pixelhub/strutil.h"

namespace pixelhub {

namespace {
const char* const kNames[] = {
    "ETag",
    "Date",
    "Retry-After",
    "X-PixelHub-Frame-Id",
    "X-PixelHub-Next-Poll",
    "X-PixelHub-Config-Version",
    "X-PixelHub-Format",
    "X-PixelHub-Width",
    "X-PixelHub-Height",
    "X-PixelHub-Stride",
    "X-PixelHub-Compression",
    "X-PixelHub-Uncompressed-Length",
    "X-PixelHub-CRC32",
    "X-PixelHub-Refresh",
    "X-PixelHub-Rendered-At",
};
}  // namespace

const char* const* response_header_names(size_t& count) {
  count = sizeof kNames / sizeof kNames[0];
  return kNames;
}

void ResponseMeta::collect(const char* name, const char* value) {
  if (name == nullptr || value == nullptr) return;
  uint32_t u;
  if (ieq(name, "ETag")) {
    has_etag = copy_str(etag, sizeof etag, value) && is_printable_ascii(etag, 1, 66);
    if (!has_etag) etag[0] = '\0';
  } else if (ieq(name, "Date")) {
    has_date = parse_http_date(value, date_s);
  } else if (ieq(name, "Retry-After")) {
    has_retry_after = parse_u32(value, u) && u <= 86400;
    retry_after_s = has_retry_after ? u : 0;
  } else if (ieq(name, "X-PixelHub-Frame-Id")) {
    has_frame_id = parse_u32(value, u) && u >= 1;
    frame_id = has_frame_id ? u : 0;
  } else if (ieq(name, "X-PixelHub-Next-Poll")) {
    // Invalid -> treated as missing (§5.3: use poll_interval_s).
    has_next_poll = parse_u32(value, u);
    next_poll_s = has_next_poll ? u : 0;
  } else if (ieq(name, "X-PixelHub-Config-Version")) {
    has_config_version = parse_u32(value, u) && u >= 1;
    config_version = has_config_version ? u : 0;
  } else if (ieq(name, "X-PixelHub-Format")) {
    has_format = parse_format_name(value, format);
    if (!has_format) frame_header_invalid = true;
  } else if (ieq(name, "X-PixelHub-Width")) {
    has_width = parse_u32(value, width);
    if (!has_width) frame_header_invalid = true;
  } else if (ieq(name, "X-PixelHub-Height")) {
    has_height = parse_u32(value, height);
    if (!has_height) frame_header_invalid = true;
  } else if (ieq(name, "X-PixelHub-Stride")) {
    has_stride = parse_u32(value, stride);
    if (!has_stride) frame_header_invalid = true;
  } else if (ieq(name, "X-PixelHub-Compression")) {
    has_compression = parse_compression_name(value, compression);
    if (!has_compression) frame_header_invalid = true;
  } else if (ieq(name, "X-PixelHub-Uncompressed-Length")) {
    has_uncompressed_length = parse_u32(value, uncompressed_length);
    if (!has_uncompressed_length) frame_header_invalid = true;
  } else if (ieq(name, "X-PixelHub-CRC32")) {
    has_crc32 = parse_hex32_lower(value, crc32);
    if (!has_crc32) frame_header_invalid = true;
  } else if (ieq(name, "X-PixelHub-Refresh")) {
    if (std::strcmp(value, "full") == 0) refresh = RefreshHint::Full;
    else if (std::strcmp(value, "partial") == 0) refresh = RefreshHint::Partial;
    else refresh = RefreshHint::Unspecified;  // unknown value: device decides
  } else if (ieq(name, "X-PixelHub-Rendered-At")) {
    has_rendered_at = parse_rfc3339(value, rendered_at_s);
  }
}

FrameError meta_to_frame_header(const ResponseMeta& m, int64_t content_length, uint16_t native_w,
                                uint16_t native_h, FrameHeader& out) {
  if (m.frame_header_invalid) return FrameError::BadGeometry;
  if (!m.has_format || !m.has_width || !m.has_height || !m.has_stride || !m.has_compression ||
      !m.has_uncompressed_length || !m.has_crc32 || !m.has_frame_id)
    return FrameError::BadGeometry;
  if (m.width != native_w || m.height != native_h) return FrameError::BadGeometry;  // §5.1 MUST
  if (m.stride != row_stride(m.format, m.width)) return FrameError::BadPayloadLength;
  if (static_cast<uint64_t>(m.stride) * m.height != m.uncompressed_length)
    return FrameError::BadPayloadLength;
  if (content_length < 0 || content_length > 0xFFFFFFFFll) return FrameError::BadPayloadLength;
  FrameHeader h;
  h.type = FrameType::Keyframe;
  h.flags = frame_flags::kFirst | frame_flags::kLast;
  if (m.refresh == RefreshHint::Full) h.flags |= frame_flags::kFullRefresh;
  h.format = m.format;
  h.compression = m.compression;
  h.frame_id = m.frame_id;
  h.x = 0;
  h.y = 0;
  h.w = native_w;
  h.h = native_h;
  h.payload_length = static_cast<uint32_t>(content_length);
  h.chunk_offset = 0;
  h.crc32 = m.crc32;
  const FrameError g = validate_frame_geometry(h, native_w, native_h);
  if (g != FrameError::None) return g;
  out = h;
  return FrameError::None;
}

bool parse_http_date(const char* s, int64_t& epoch_s) {
  // "Sun, 06 Nov 1994 08:49:37 GMT"
  if (s == nullptr || std::strlen(s) != 29 || s[3] != ',' || s[4] != ' ' || s[7] != ' ' ||
      s[11] != ' ' || s[16] != ' ' || std::strcmp(s + 25, " GMT") != 0)
    return false;
  static const char* const kMonths = "JanFebMarAprMayJunJulAugSepOctNovDec";
  int month = -1;
  for (int i = 0; i < 12; ++i)
    if (std::strncmp(s + 8, kMonths + 3 * i, 3) == 0) month = i + 1;
  if (month < 0) return false;
  char iso[21];
  std::memcpy(iso, s + 12, 4);  // year
  iso[4] = '-';
  iso[5] = static_cast<char>('0' + month / 10);
  iso[6] = static_cast<char>('0' + month % 10);
  iso[7] = '-';
  iso[8] = s[5];
  iso[9] = s[6];
  iso[10] = 'T';
  std::memcpy(iso + 11, s + 17, 8);  // HH:MM:SS
  iso[19] = 'Z';
  iso[20] = '\0';
  return parse_rfc3339(iso, epoch_s);
}

}  // namespace pixelhub
