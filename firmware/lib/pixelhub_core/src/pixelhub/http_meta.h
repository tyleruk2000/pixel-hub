// Response headers of the device API (§5.1, §4, §12.2) collected from an
// HTTP client, validated, and turned into a FrameHeader for the pull path.
#pragma once

#include <cstddef>
#include <cstdint>

#include "pixelhub/frame_header.h"

namespace pixelhub {

enum class RefreshHint : uint8_t { Unspecified, Full, Partial };

struct ResponseMeta {
  char etag[67] = {0};
  bool has_etag = false;
  uint32_t frame_id = 0;
  bool has_frame_id = false;
  uint32_t next_poll_s = 0;
  bool has_next_poll = false;
  uint32_t config_version = 0;
  bool has_config_version = false;
  PixelFormat format = PixelFormat::Invalid;
  bool has_format = false;
  uint32_t width = 0, height = 0, stride = 0, uncompressed_length = 0;
  bool has_width = false, has_height = false, has_stride = false, has_uncompressed_length = false;
  Compression compression = Compression::None;
  bool has_compression = false;
  uint32_t crc32 = 0;
  bool has_crc32 = false;
  RefreshHint refresh = RefreshHint::Unspecified;
  int64_t rendered_at_s = 0;
  bool has_rendered_at = false;
  int64_t date_s = 0;  // HTTP Date (IMF-fixdate)
  bool has_date = false;
  uint32_t retry_after_s = 0;
  bool has_retry_after = false;
  // A frame-describing header was present but malformed: the frame must be
  // rejected (other headers are best-effort and simply ignored if bad).
  bool frame_header_invalid = false;

  void reset() { *this = ResponseMeta{}; }
  // Feed one response header. Names are matched case-insensitively.
  void collect(const char* name, const char* value);
};

// Header names an HTTP client must be told to keep (Arduino HTTPClient
// discards headers it was not asked for).
const char* const* response_header_names(size_t& count);

// For a 200 frame response: build the FrameHeader the assembler checks the
// body against. `content_length` < 0 means unknown, which §5.1 forbids.
FrameError meta_to_frame_header(const ResponseMeta& m, int64_t content_length, uint16_t native_w,
                                uint16_t native_h, FrameHeader& out);

// IMF-fixdate ("Sun, 06 Nov 1994 08:49:37 GMT") to Unix seconds.
bool parse_http_date(const char* s, int64_t& epoch_s);

}  // namespace pixelhub
