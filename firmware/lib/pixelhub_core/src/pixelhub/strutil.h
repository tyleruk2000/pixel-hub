// Small, bounds-checked string helpers used for every value that comes from
// the network before it is stored, logged or put into an HTTP header.
#pragma once

#include <cstddef>
#include <cstdint>

namespace pixelhub {

// Copies NUL-terminated `src` into `dst[cap]`. Returns false (and writes an
// empty string) if it does not fit.
bool copy_str(char* dst, size_t cap, const char* src);
bool copy_str(char* dst, size_t cap, const char* src, size_t len);

bool ieq(const char* a, const char* b);  // ASCII case-insensitive

// Strict unsigned decimal: digits only, no sign/space, fits in uint32/int64.
bool parse_u32(const char* s, uint32_t& out);
bool parse_u32(const char* s, size_t len, uint32_t& out);
// Exactly 8 lowercase hex digits (X-PixelHub-CRC32).
bool parse_hex32_lower(const char* s, uint32_t& out);

// Charset checks over a whole string.
bool is_base64url(const char* s, size_t min_len, size_t max_len);
// [A-Za-z0-9_-]
bool is_id_chars(const char* s, size_t min_len, size_t max_len, bool allow_dot = false);
// Printable ASCII 0x20–0x7E, length within bounds (HTTP header safe).
bool is_printable_ascii(const char* s, size_t min_len, size_t max_len);
// Valid UTF-8 with no U+0000–U+001F, at most max_cp code points.
bool is_clean_utf8(const char* s, size_t max_cp);

// Protocol token shapes.
bool is_device_token(const char* s);  // phd1_ + 43 base64url
bool is_server_id(const char* s);     // srv_ + 16 lowercase hex
bool is_pairing_id(const char* s);    // pr_ + 16–32 base64url
bool is_pairing_code(const char* s);  // XXX-XXX from ABCDEFGHJKLMNPQRSTUVWXYZ23456789
bool is_frame_etag(const char* s);    // quoted, printable, ≤ 66 chars incl. quotes
bool is_semver(const char* s);

// Base URL typed by the user or built from mDNS: "http://host[:port]" with
// an optional trailing "/" removed. Rejects other schemes, paths, userinfo,
// query, spaces and over-long input. Writes the normalised URL to `out`.
bool normalise_base_url(const char* in, char* out, size_t cap);

// RFC 3339 date-time ("2026-11-29T12:00:00Z", fraction and offset allowed)
// to Unix seconds. False on anything malformed or out of range.
bool parse_rfc3339(const char* s, int64_t& epoch_s);
// "HH:MM" -> minutes since midnight.
bool parse_hhmm(const char* s, uint16_t& minutes);
// Unix seconds -> "HH:MM" in UTC + offset. `out` needs 6 bytes.
void format_hhmm(int64_t epoch_s, int32_t utc_offset_s, char out[6]);

}  // namespace pixelhub
