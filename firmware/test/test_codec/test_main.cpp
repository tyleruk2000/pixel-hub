// Codec tests: CRC, formats, header parsing, RLE/inflate, chunk reassembly,
// region application. Every relevant file in protocol/v1/vectors is read via
// manifest.json at run time.
#include <unity.h>

#include <cstring>
#include <map>
#include <random>
#include <string>
#include <vector>

#include "../helpers/vectors.h"
#include "pixelhub/crc32.h"
#include "pixelhub/frame_assembler.h"
#include "pixelhub/frame_header.h"
#include "pixelhub/payload_decoder.h"
#include "pixelhub/pixel_format.h"

using namespace pixelhub;
using testutil::vec;

void setUp() {}
void tearDown() {}

// Framebuffer with guard bytes on both sides to catch stray writes.
struct GuardedFb {
  static constexpr size_t kGuard = 64;
  std::vector<uint8_t> mem;
  FramebufferView view;
  GuardedFb(uint16_t w, uint16_t h, PixelFormat f, uint8_t fill = 0xA5) {
    const size_t n = static_cast<size_t>(payload_size(f, w, h));
    mem.assign(n + 2 * kGuard, 0xEE);
    std::memset(mem.data() + kGuard, fill, n);
    view.data = mem.data() + kGuard;
    view.size = n;
    view.width = w;
    view.height = h;
    view.format = f;
  }
  std::vector<uint8_t> bytes() const {
    return std::vector<uint8_t>(view.data, view.data + view.size);
  }
  void check_guards() const {
    for (size_t i = 0; i < kGuard; ++i) {
      TEST_ASSERT_EQUAL_HEX8(0xEE, mem[i]);
      TEST_ASSERT_EQUAL_HEX8(0xEE, mem[mem.size() - 1 - i]);
    }
  }
};

static uint8_t g_window[32768];
static PayloadDecoder g_decoder;

// ---- CRC and formats -------------------------------------------------------

static void test_crc_check_value() {
  const char* s = "123456789";
  TEST_ASSERT_EQUAL_HEX32(0xCBF43926u, Crc32::compute(reinterpret_cast<const uint8_t*>(s), 9));
  Crc32 c;
  c.update(reinterpret_cast<const uint8_t*>(s), 4);
  c.update(reinterpret_cast<const uint8_t*>(s) + 4, 5);
  TEST_ASSERT_EQUAL_HEX32(0xCBF43926u, c.value());
  TEST_ASSERT_EQUAL_HEX32(0x00000000u, Crc32::compute(nullptr, 0));
}

static void test_formats() {
  TEST_ASSERT_EQUAL_UINT32(99, row_stride(PixelFormat::MONO1, 792));
  TEST_ASSERT_EQUAL_UINT64(26928, payload_size(PixelFormat::MONO1, 792, 272));
  TEST_ASSERT_EQUAL_UINT32(2, row_stride(PixelFormat::MONO1, 13));
  TEST_ASSERT_EQUAL_UINT32(7, row_stride(PixelFormat::GRAY4, 13));
  TEST_ASSERT_EQUAL_UINT32(4, row_stride(PixelFormat::GRAY2, 13));
  TEST_ASSERT_EQUAL_UINT32(26, row_stride(PixelFormat::RGB565, 13));
  TEST_ASSERT_EQUAL_UINT32(39, row_stride(PixelFormat::RGB888, 13));
  TEST_ASSERT_EQUAL_UINT32(1600, row_stride(PixelFormat::RGB565, 800));
  TEST_ASSERT_EQUAL_UINT8(8, pixels_per_byte(PixelFormat::MONO1));
  TEST_ASSERT_EQUAL_UINT8(2, pixels_per_byte(PixelFormat::GRAY4));
  TEST_ASSERT_EQUAL_UINT8(1, pixels_per_byte(PixelFormat::RGB565));
  TEST_ASSERT_EQUAL_UINT8(3, rle_element_size(PixelFormat::RGB888));
  TEST_ASSERT_EQUAL_UINT8(2, rle_element_size(PixelFormat::RGB565));
  TEST_ASSERT_EQUAL_UINT8(1, rle_element_size(PixelFormat::GRAY4));
  PixelFormat f;
  TEST_ASSERT_TRUE(parse_format_name("MONO1", f));
  TEST_ASSERT_EQUAL(PixelFormat::MONO1, f);
  TEST_ASSERT_FALSE(parse_format_name("mono1", f));
  TEST_ASSERT_FALSE(parse_format_name("", f));
  TEST_ASSERT_FALSE(parse_format_name(nullptr, f));
  Compression c;
  TEST_ASSERT_TRUE(parse_compression_name("deflate", c));
  TEST_ASSERT_EQUAL(Compression::Deflate, c);
  TEST_ASSERT_FALSE(parse_compression_name("zlib", c));
  TEST_ASSERT_FALSE(is_valid_format_id(0));
  TEST_ASSERT_FALSE(is_valid_format_id(7));
  TEST_ASSERT_FALSE(is_valid_format_id(0x40));
}

static void test_rgb565_byte_order() {
  // §7.2: value = R5<<11 | G6<<5 | B5, big-endian on the wire.
  uint8_t b[2];
  rgb565_write_be(b, rgb565_pack(0xF0, 0x80, 0x10));
  TEST_ASSERT_EQUAL_HEX8(0xF4, b[0]);  // §15.3: orange F0 80 10 -> F4 02
  TEST_ASSERT_EQUAL_HEX8(0x02, b[1]);
  TEST_ASSERT_EQUAL_HEX16(0xF402, rgb565_read_be(b));
  uint8_t r, g, bl;
  rgb565_unpack(0xFFFF, r, g, bl);
  TEST_ASSERT_EQUAL_UINT8(255, r);
  TEST_ASSERT_EQUAL_UINT8(255, g);
  TEST_ASSERT_EQUAL_UINT8(255, bl);
  rgb565_unpack(0x8410, r, g, bl);  // R5=16 G6=32 B5=16
  TEST_ASSERT_EQUAL_UINT8(0x84, r);
  TEST_ASSERT_EQUAL_UINT8(0x82, g);
  TEST_ASSERT_EQUAL_UINT8(0x84, bl);
  uint8_t buf[5] = {1, 2, 3, 4, 5};
  rgb565_swap_bytes(buf, sizeof buf);
  const uint8_t want[5] = {2, 1, 4, 3, 5};
  TEST_ASSERT_EQUAL_UINT8_ARRAY(want, buf, 5);
}

static void test_mono1_bit_order() {
  // 8x4 vector: check the helper against the reference bit layout.
  const auto px = vec("8x4.mono1.bin");
  TEST_ASSERT_EQUAL_size_t(4, px.size());
  for (uint32_t y = 0; y < 4; ++y)
    for (uint32_t x = 0; x < 8; ++x)
      TEST_ASSERT_EQUAL(((px[y] >> (7 - x)) & 1) != 0, mono1_is_white(px.data(), 1, x, y));
  uint8_t fb[2] = {0, 0};
  mono1_set(fb, 2, 0, 0, true);
  mono1_set(fb, 2, 9, 0, true);
  TEST_ASSERT_EQUAL_HEX8(0x80, fb[0]);
  TEST_ASSERT_EQUAL_HEX8(0x40, fb[1]);
  mono1_set(fb, 2, 0, 0, false);
  TEST_ASSERT_EQUAL_HEX8(0x00, fb[0]);
}

// ---- Standalone payload vectors -------------------------------------------

static PixelFormat format_of(const char* name) {
  PixelFormat f = PixelFormat::Invalid;
  TEST_ASSERT_TRUE_MESSAGE(parse_format_name(name, f), name);
  return f;
}

static FrameError decode_payload(const std::vector<uint8_t>& data, Compression c, PixelFormat f,
                                 GuardedFb& fb, const Rect& r, size_t piece, bool windowed,
                                 uint8_t wbits, uint32_t* crc_out) {
  RegionWriter w;
  TEST_ASSERT_TRUE(w.begin(fb.view, r));
  PayloadDecoder& d = g_decoder;
  d.set_window_buffer(windowed ? g_window : nullptr, windowed ? (size_t{1} << wbits) : 0);
  // Force the windowed path for keyframes by giving a writer that is not
  // contiguous: not possible for whole rows, so windowed mode is exercised
  // through region tests; here `windowed` only supplies the buffer.
  FrameError e = d.begin(c, f, w, wbits);
  if (e != FrameError::None) return e;
  for (size_t off = 0; off < data.size(); off += piece) {
    const size_t n = std::min(piece, data.size() - off);
    e = d.feed(data.data() + off, n);
    if (e != FrameError::None) return e;
  }
  e = d.finish();
  if (crc_out) *crc_out = w.crc();
  return e;
}

static int g_vectors_checked = 0;

static void test_every_standalone_vector() {
  JsonArray vectors = testutil::manifest()["vectors"].as<JsonArray>();
  TEST_ASSERT_TRUE(vectors.size() > 40);
  const size_t pieces[] = {1, 3, 7, 64, 1000, 1u << 20};
  for (JsonObject v : vectors) {
    if (!v["sequence"].isNull()) continue;
    const char* file = v["file"];
    const auto data = vec(file);
    TEST_ASSERT_EQUAL_size_t_MESSAGE(v["bytes"].as<size_t>(), data.size(), file);
    const PixelFormat f = format_of(v["format"]);
    const uint16_t w = v["width"], h = v["height"];
    TEST_ASSERT_EQUAL_UINT32_MESSAGE(v["stride"].as<uint32_t>(), row_stride(f, w), file);
    const uint32_t crc = testutil::hex32(v["crc32"]);
    Compression c;
    TEST_ASSERT_TRUE(parse_compression_name(v["compression"], c));
    std::vector<uint8_t> expect = data;
    if (c != Compression::None) expect = vec(v["of"].as<const char*>());
    TEST_ASSERT_EQUAL_size_t_MESSAGE(payload_size(f, w, h), expect.size(), file);
    TEST_ASSERT_EQUAL_HEX32_MESSAGE(crc, Crc32::compute(expect.data(), expect.size()), file);
    for (size_t piece : pieces) {
      GuardedFb fb(w, h, f);
      uint32_t got_crc = 0;
      const FrameError e = decode_payload(data, c, f, fb, Rect{0, 0, w, h}, piece, false,
                                          v["deflate_window_bits"] | 15, &got_crc);
      TEST_ASSERT_EQUAL_STRING_MESSAGE("none", frame_error_name(e), file);
      TEST_ASSERT_EQUAL_HEX32_MESSAGE(crc, got_crc, file);
      TEST_ASSERT_TRUE_MESSAGE(fb.bytes() == expect, file);
      fb.check_guards();
    }
    ++g_vectors_checked;
  }
  TEST_ASSERT_TRUE(g_vectors_checked >= 44);
}

// Windowed inflate: decode a deflate vector into a region that is not whole
// framebuffer rows (so tinfl must use the ring buffer), at every window size
// down to the stream's own.
static void test_inflate_windowed_into_region() {
  const char* cases[][2] = {{"128x64.rgb565.deflate", "128x64.rgb565.bin"},
                            {"128x64.rgb565.w9.deflate", "128x64.rgb565.bin"},
                            {"128x64.rgb565.zlib9.deflate", "128x64.rgb565.bin"},
                            {"128x64.mono1.deflate", "128x64.mono1.bin"},
                            {"13x5.gray4.deflate", "13x5.gray4.bin"}};
  for (auto& cs : cases) {
    const auto z = vec(cs[0]);
    const auto raw = vec(cs[1]);
    JsonObject meta;
    for (JsonObject v : testutil::manifest()["vectors"].as<JsonArray>())
      if (std::strcmp(v["file"], cs[0]) == 0) meta = v;
    const PixelFormat f = format_of(meta["format"]);
    const uint16_t w = meta["width"], h = meta["height"];
    const uint8_t min_bits = meta["deflate_window_bits"] | 15;
    // Framebuffer twice as wide: the region is the left half, so rows are
    // not contiguous.
    const uint16_t fbw = static_cast<uint16_t>(w * 2);
    for (uint8_t bits = min_bits; bits <= 15; ++bits) {
      GuardedFb fb(fbw, h, f, 0x00);
      uint32_t crc = 0;
      const FrameError e = decode_payload(z, Compression::Deflate, f, fb, Rect{0, 0, w, h}, 97,
                                          true, bits, &crc);
      TEST_ASSERT_EQUAL_STRING_MESSAGE("none", frame_error_name(e), cs[0]);
      TEST_ASSERT_EQUAL_HEX32(Crc32::compute(raw.data(), raw.size()), crc);
      const uint32_t st = row_stride(f, w), fst = row_stride(f, fbw);
      for (uint16_t y = 0; y < h; ++y)
        TEST_ASSERT_EQUAL_MEMORY(raw.data() + y * st, fb.view.data + y * fst, st);
      fb.check_guards();
    }
  }
}

static void test_inflate_window_too_small_for_stream() {
  // A 15-bit stream decoded with a 512-byte ring buffer must fail cleanly
  // (tinfl rejects the zlib header's window), not corrupt memory.
  const auto z = vec("128x64.rgb565.deflate");
  GuardedFb fb(256, 64, PixelFormat::RGB565, 0);
  const FrameError e =
      decode_payload(z, Compression::Deflate, PixelFormat::RGB565, fb, Rect{0, 0, 128, 64}, 512,
                     true, 9, nullptr);
  TEST_ASSERT_NOT_EQUAL(FrameError::None, e);
  fb.check_guards();
}

static void test_inflate_without_window_buffer() {
  const auto z = vec("128x64.rgb565.deflate");
  GuardedFb fb(256, 64, PixelFormat::RGB565, 0);
  const FrameError e = decode_payload(z, Compression::Deflate, PixelFormat::RGB565, fb,
                                      Rect{0, 0, 128, 64}, 512, false, 15, nullptr);
  TEST_ASSERT_EQUAL(FrameError::NoMemory, e);
}

static void test_inflate_corrupt_and_truncated() {
  auto z = vec("128x64.mono1.deflate");
  {  // truncated stream
    std::vector<uint8_t> t(z.begin(), z.end() - 10);
    GuardedFb fb(128, 64, PixelFormat::MONO1);
    const FrameError e =
        decode_payload(t, Compression::Deflate, PixelFormat::MONO1, fb, Rect{0, 0, 128, 64}, 16,
                       false, 15, nullptr);
    TEST_ASSERT_NOT_EQUAL(FrameError::None, e);
  }
  {  // trailing garbage after the zlib stream
    std::vector<uint8_t> t = z;
    t.push_back(0x00);
    GuardedFb fb(128, 64, PixelFormat::MONO1);
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(t, Compression::Deflate, PixelFormat::MONO1, fb,
                                     Rect{0, 0, 128, 64}, 1000, false, 15, nullptr));
  }
  {  // bad Adler-32
    std::vector<uint8_t> t = z;
    t.back() ^= 0x01;
    GuardedFb fb(128, 64, PixelFormat::MONO1);
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(t, Compression::Deflate, PixelFormat::MONO1, fb,
                                     Rect{0, 0, 128, 64}, 1000, false, 15, nullptr));
  }
  {  // output longer than the region: decode a 128x64 stream into 128x32
    GuardedFb fb(128, 32, PixelFormat::MONO1);
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(z, Compression::Deflate, PixelFormat::MONO1, fb,
                                     Rect{0, 0, 128, 32}, 1000, false, 15, nullptr));
    fb.check_guards();
  }
  {  // output longer than the region, windowed path
    GuardedFb fb(256, 32, PixelFormat::MONO1);
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(z, Compression::Deflate, PixelFormat::MONO1, fb,
                                     Rect{0, 0, 128, 32}, 1000, true, 15, nullptr));
    fb.check_guards();
  }
  {  // random corruption never writes outside the buffer
    std::mt19937 rng(1234);
    for (int i = 0; i < 2000; ++i) {
      std::vector<uint8_t> t = z;
      const int flips = 1 + static_cast<int>(rng() % 4);
      for (int k = 0; k < flips; ++k) t[rng() % t.size()] ^= static_cast<uint8_t>(1u << (rng() % 8));
      GuardedFb fb(128, 64, PixelFormat::MONO1);
      (void)decode_payload(t, Compression::Deflate, PixelFormat::MONO1, fb, Rect{0, 0, 128, 64},
                           1 + rng() % 50, false, 15, nullptr);
      fb.check_guards();
    }
  }
}

static void test_rle_edge_cases() {
  GuardedFb fb(4, 1, PixelFormat::RGB565, 0);  // 8 bytes = 4 elements
  {
    // no-op packet 128, repeat of 4 elements of 0x1234
    const std::vector<uint8_t> d = {0x80, 0xFD, 0x12, 0x34};
    TEST_ASSERT_EQUAL(FrameError::None, decode_payload(d, Compression::Rle, PixelFormat::RGB565,
                                                       fb, Rect{0, 0, 4, 1}, 1, false, 15,
                                                       nullptr));
    const uint8_t want[8] = {0x12, 0x34, 0x12, 0x34, 0x12, 0x34, 0x12, 0x34};
    TEST_ASSERT_EQUAL_MEMORY(want, fb.view.data, 8);
  }
  {  // repeat past the end
    const std::vector<uint8_t> d = {0xFC, 0x12, 0x34};  // 5 elements
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(d, Compression::Rle, PixelFormat::RGB565, fb,
                                     Rect{0, 0, 4, 1}, 2, false, 15, nullptr));
  }
  {  // literal past the end
    const std::vector<uint8_t> d = {0x04, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10};
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(d, Compression::Rle, PixelFormat::RGB565, fb,
                                     Rect{0, 0, 4, 1}, 3, false, 15, nullptr));
  }
  {  // input ends inside a literal
    const std::vector<uint8_t> d = {0x03, 1, 2, 3};
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(d, Compression::Rle, PixelFormat::RGB565, fb,
                                     Rect{0, 0, 4, 1}, 1, false, 15, nullptr));
  }
  {  // input ends inside a repeat's element
    const std::vector<uint8_t> d = {0xFD, 0x12};
    TEST_ASSERT_EQUAL(FrameError::DecodeError,
                      decode_payload(d, Compression::Rle, PixelFormat::RGB565, fb,
                                     Rect{0, 0, 4, 1}, 1, false, 15, nullptr));
  }
  {  // short output
    const std::vector<uint8_t> d = {0xFF, 0x12, 0x34};
    TEST_ASSERT_EQUAL(FrameError::LengthMismatch,
                      decode_payload(d, Compression::Rle, PixelFormat::RGB565, fb,
                                     Rect{0, 0, 4, 1}, 1, false, 15, nullptr));
  }
  fb.check_guards();
}

// ---- Header parsing --------------------------------------------------------

static FrameHeader sample_header() {
  FrameHeader h;
  h.type = FrameType::Region;
  h.flags = frame_flags::kFirst | frame_flags::kLast;
  h.format = PixelFormat::RGB565;
  h.compression = Compression::None;
  h.frame_id = 9;
  h.x = 16;
  h.y = 8;
  h.w = 32;
  h.h = 16;
  h.payload_length = 32 * 16 * 2;
  h.crc32 = 0x12345678;
  return h;
}

static void test_header_worked_example_bytes() {
  // §15.3 first keyframe chunk header, byte for byte.
  const auto m = vec("push.keyframe.rgb565.none.00.bin");
  FrameHeader h;
  TEST_ASSERT_EQUAL(FrameError::None, parse_frame_header(m.data(), m.size(), h));
  TEST_ASSERT_EQUAL(FrameType::Keyframe, h.type);
  TEST_ASSERT_TRUE(h.first());
  TEST_ASSERT_FALSE(h.last());
  TEST_ASSERT_EQUAL(PixelFormat::RGB565, h.format);
  TEST_ASSERT_EQUAL(Compression::None, h.compression);
  TEST_ASSERT_EQUAL_UINT32(1, h.frame_id);
  TEST_ASSERT_EQUAL_UINT16(128, h.w);
  TEST_ASSERT_EQUAL_UINT16(64, h.h);
  TEST_ASSERT_EQUAL_UINT32(16384, h.payload_length);
  TEST_ASSERT_EQUAL_HEX32(0x138d3605, h.crc32);
  uint8_t enc[kFrameHeaderLen];
  encode_frame_header(h, enc);
  TEST_ASSERT_EQUAL_MEMORY(m.data(), enc, kFrameHeaderLen);
  const auto last = vec("push.keyframe.rgb565.none.04.bin");
  TEST_ASSERT_EQUAL(FrameError::None, parse_frame_header(last.data(), last.size(), h));
  TEST_ASSERT_EQUAL_UINT32(16240, h.chunk_offset);
  TEST_ASSERT_TRUE(h.last());
  TEST_ASSERT_EQUAL_size_t(144, last.size() - h.header_len);
  const auto mono = vec("push.keyframe.mono1.deflate.00.bin");
  TEST_ASSERT_EQUAL(FrameError::None, parse_frame_header(mono.data(), mono.size(), h));
  TEST_ASSERT_TRUE(h.full_refresh());
}

static void test_header_rejections() {
  uint8_t m[64];
  FrameHeader h;
  const FrameHeader base = sample_header();
  auto fresh = [&]() {
    std::memset(m, 0, sizeof m);
    encode_frame_header(base, m);
  };
  for (size_t len = 0; len < kFrameHeaderLen; ++len) {
    fresh();
    TEST_ASSERT_EQUAL(FrameError::Truncated, parse_frame_header(m, len, h));
  }
  TEST_ASSERT_EQUAL(FrameError::Truncated, parse_frame_header(nullptr, 40, h));
  struct Case {
    size_t off;
    uint8_t val;
    FrameError want;
  } cases[] = {
      {0, 'Q', FrameError::BadMagic},      {3, 'G', FrameError::BadMagic},
      {4, 0, FrameError::BadVersion},      {4, 2, FrameError::BadVersion},
      {5, 35, FrameError::BadHeaderLen},   {5, 0, FrameError::BadHeaderLen},
      {5, 200, FrameError::Truncated},     {6, 0, FrameError::BadType},
      {6, 3, FrameError::BadType},         {7, 0x08, FrameError::BadFlags},
      {7, 0x80, FrameError::BadFlags},     {8, 0, FrameError::BadFormat},
      {8, 7, FrameError::BadFormat},       {8, 0x40, FrameError::BadFormat},
      {9, 3, FrameError::BadCompression},  {10, 1, FrameError::BadReserved},
      {11, 1, FrameError::BadReserved},    {20, 0, FrameError::None /* w lo */},
  };
  for (const auto& c : cases) {
    fresh();
    m[c.off] = c.val;
    if (c.off == 20) {
      m[21] = 0;  // w = 0
      TEST_ASSERT_EQUAL(FrameError::BadGeometry, parse_frame_header(m, 64, h));
      continue;
    }
    TEST_ASSERT_EQUAL_STRING(frame_error_name(c.want), frame_error_name(parse_frame_header(m, 64, h)));
  }
  fresh();
  m[12] = m[13] = m[14] = m[15] = 0;
  TEST_ASSERT_EQUAL(FrameError::BadFrameId, parse_frame_header(m, 64, h));
  // header_len > 36 is accepted and the extra bytes skipped
  fresh();
  m[5] = 40;
  TEST_ASSERT_EQUAL(FrameError::None, parse_frame_header(m, 40, h));
  TEST_ASSERT_EQUAL_UINT8(40, h.header_len);
}

static void test_geometry_rejections() {
  FrameHeader h = sample_header();
  TEST_ASSERT_EQUAL(FrameError::None, validate_frame_geometry(h, 128, 64));
  h.x = 100;  // 100 + 32 > 128
  TEST_ASSERT_EQUAL(FrameError::OutOfBounds, validate_frame_geometry(h, 128, 64));
  h = sample_header();
  h.y = 60;
  TEST_ASSERT_EQUAL(FrameError::OutOfBounds, validate_frame_geometry(h, 128, 64));
  h = sample_header();
  h.x = 0xFFFF;
  h.w = 0xFFFF;  // would wrap in 16 bits
  TEST_ASSERT_EQUAL(FrameError::OutOfBounds, validate_frame_geometry(h, 128, 64));
  h = sample_header();
  h.payload_length += 1;
  TEST_ASSERT_EQUAL(FrameError::BadPayloadLength, validate_frame_geometry(h, 128, 64));
  h = sample_header();
  h.compression = Compression::Rle;
  h.payload_length = 0;
  TEST_ASSERT_EQUAL(FrameError::BadPayloadLength, validate_frame_geometry(h, 128, 64));
  h.payload_length = 0xFFFFFFFFu;
  TEST_ASSERT_EQUAL(FrameError::BadPayloadLength, validate_frame_geometry(h, 128, 64));
  // keyframes must be the full native frame at 0,0
  h = sample_header();
  h.type = FrameType::Keyframe;
  TEST_ASSERT_EQUAL(FrameError::BadGeometry, validate_frame_geometry(h, 128, 64));
  // MONO1 alignment
  h = sample_header();
  h.format = PixelFormat::MONO1;
  h.x = 3;
  h.w = 8;
  h.payload_length = 16;
  TEST_ASSERT_EQUAL(FrameError::Misaligned, validate_frame_geometry(h, 128, 64));
  h.x = 8;
  h.w = 13;
  h.payload_length = 2 * 16;
  TEST_ASSERT_EQUAL(FrameError::Misaligned, validate_frame_geometry(h, 128, 64));
  // w not a multiple of 8 is fine when the region reaches the right edge (13x5)
  h.x = 8;
  h.y = 0;
  h.w = 5;
  h.h = 5;
  h.payload_length = 5;
  TEST_ASSERT_EQUAL(FrameError::None, validate_frame_geometry(h, 13, 5));
  // GRAY4: x multiple of 2
  h = sample_header();
  h.format = PixelFormat::GRAY4;
  h.x = 1;
  h.w = 2;
  h.payload_length = 16;
  TEST_ASSERT_EQUAL(FrameError::Misaligned, validate_frame_geometry(h, 128, 64));
}

// ---- Push sequences ---------------------------------------------------------

struct Sequence {
  std::vector<std::string> files;
  std::string applies_to;
  std::string of;
};

static std::map<std::string, Sequence> sequences() {
  std::map<std::string, Sequence> s;
  for (JsonObject v : testutil::manifest()["vectors"].as<JsonArray>()) {
    if (v["sequence"].isNull()) continue;
    Sequence& q = s[v["sequence"].as<std::string>()];
    const size_t idx = v["index"];
    if (q.files.size() <= idx) q.files.resize(idx + 1);
    q.files[idx] = v["file"].as<std::string>();
    TEST_ASSERT_EQUAL_size_t(v["count"].as<size_t>(), v["count"] | 0u);
    if (!v["applies_to"].isNull()) q.applies_to = v["applies_to"].as<std::string>();
    if (!v["of"].isNull()) q.of = v["of"].as<std::string>();
  }
  return s;
}

static AssemblyResult run_sequence(FrameAssembler& a, const Sequence& q) {
  AssemblyResult r;
  for (size_t i = 0; i < q.files.size(); ++i) {
    const auto m = vec(q.files[i]);
    TEST_ASSERT_FALSE(m.empty());
    r = a.on_message(m.data(), m.size());
    if (i + 1 < q.files.size())
      TEST_ASSERT_EQUAL_MESSAGE(AssemblyResult::Kind::InProgress, r.kind, q.files[i].c_str());
  }
  return r;
}

static void test_push_keyframe_sequences() {
  const auto all = sequences();
  TEST_ASSERT_TRUE(all.size() >= 5);
  int keyframes = 0;
  for (const auto& kv : all) {
    if (!kv.second.applies_to.empty()) continue;
    const auto first = vec(kv.second.files[0]);
    FrameHeader h;
    TEST_ASSERT_EQUAL(FrameError::None, parse_frame_header(first.data(), first.size(), h));
    GuardedFb fb(128, 64, h.format);
    FrameAssembler a(g_decoder);
    g_decoder.set_window_buffer(nullptr, 0);
    a.set_target(fb.view, AssemblerLimits{});
    const AssemblyResult r = run_sequence(a, kv.second);
    TEST_ASSERT_EQUAL_MESSAGE(AssemblyResult::Kind::Complete, r.kind, kv.first.c_str());
    TEST_ASSERT_EQUAL_UINT32(h.frame_id, r.frame_id);
    if (!kv.second.of.empty()) TEST_ASSERT_TRUE(fb.bytes() == vec(kv.second.of));
    TEST_ASSERT_EQUAL_HEX32(h.crc32, Crc32::compute(fb.view.data, fb.view.size));
    fb.check_guards();
    ++keyframes;
  }
  TEST_ASSERT_EQUAL(3, keyframes);
}

static void test_push_region_sequences() {
  const auto all = sequences();
  int regions = 0;
  for (const auto& kv : all) {
    if (kv.second.applies_to.empty()) continue;
    const Sequence& base = all.at(kv.second.applies_to);
    const auto first = vec(base.files[0]);
    FrameHeader kh;
    TEST_ASSERT_EQUAL(FrameError::None, parse_frame_header(first.data(), first.size(), kh));
    GuardedFb fb(128, 64, kh.format);
    FrameAssembler a(g_decoder);
    a.set_target(fb.view, AssemblerLimits{});
    TEST_ASSERT_EQUAL(AssemblyResult::Kind::Complete, run_sequence(a, base).kind);
    const std::vector<uint8_t> before = fb.bytes();
    const AssemblyResult r = run_sequence(a, kv.second);
    TEST_ASSERT_EQUAL_MESSAGE(AssemblyResult::Kind::Complete, r.kind, kv.first.c_str());
    const FrameHeader& rh = a.header();
    TEST_ASSERT_EQUAL(FrameType::Region, rh.type);
    // Outside the region nothing changed.
    const uint32_t st = row_stride(rh.format, 128);
    const uint32_t bpp = bits_per_pixel(rh.format);
    const uint32_t x0 = rh.x * bpp / 8, x1 = (rh.x + rh.w) * bpp / 8;
    for (uint32_t y = 0; y < 64; ++y)
      for (uint32_t b = 0; b < st; ++b) {
        const bool inside = y >= rh.y && y < rh.y + rh.h && b >= x0 && b < x1;
        if (!inside) TEST_ASSERT_EQUAL_HEX8(before[y * st + b], fb.view.data[y * st + b]);
      }
    if (rh.format == PixelFormat::RGB565) {
      // §15.3: the box is recoloured 0xF402.
      for (uint32_t y = rh.y; y < rh.y + rh.h; ++y)
        for (uint32_t x = rh.x; x < rh.x + rh.w; ++x)
          TEST_ASSERT_EQUAL_HEX16(0xF402, rgb565_read_be(fb.view.data + y * st + 2 * x));
    } else {
      // MONO1: the region restores the box: the result is the 128x64 image.
      TEST_ASSERT_TRUE(fb.bytes() == vec("128x64.mono1.bin"));
    }
    fb.check_guards();
    ++regions;
  }
  TEST_ASSERT_EQUAL(2, regions);
}

// ---- Assembler robustness -----------------------------------------------

static std::vector<std::vector<uint8_t>> keyframe_msgs() {
  std::vector<std::vector<uint8_t>> v;
  for (int i = 0; i < 5; ++i) {
    char name[64];
    std::snprintf(name, sizeof name, "push.keyframe.rgb565.none.%02d.bin", i);
    v.push_back(vec(name));
  }
  return v;
}

static void test_assembler_chunk_errors() {
  const auto msgs = keyframe_msgs();
  GuardedFb fb(128, 64, PixelFormat::RGB565);
  FrameAssembler a(g_decoder);
  a.set_target(fb.view, AssemblerLimits{});

  // Continuation without FIRST.
  AssemblyResult r = a.on_message(msgs[1].data(), msgs[1].size());
  TEST_ASSERT_EQUAL(AssemblyResult::Kind::Failed, r.kind);
  TEST_ASSERT_EQUAL(FrameError::ChunkNotFirst, r.error);
  // Further chunks of that same failed frame are ignored, not re-reported.
  r = a.on_message(msgs[2].data(), msgs[2].size());
  TEST_ASSERT_EQUAL(AssemblyResult::Kind::Ignored, r.kind);

  // Gap: skip chunk 1.
  TEST_ASSERT_EQUAL(AssemblyResult::Kind::InProgress, a.on_message(msgs[0].data(), msgs[0].size()).kind);
  r = a.on_message(msgs[2].data(), msgs[2].size());
  TEST_ASSERT_EQUAL(FrameError::ChunkGap, r.error);
  TEST_ASSERT_EQUAL_STRING("bad_header", frame_error_ack_code(r.error));

  // Overlap / out of order: repeat chunk 1 after 1.
  a.on_message(msgs[0].data(), msgs[0].size());
  a.on_message(msgs[1].data(), msgs[1].size());
  r = a.on_message(msgs[1].data(), msgs[1].size());
  TEST_ASSERT_EQUAL(FrameError::ChunkGap, r.error);

  // Header of a continuation differs from the first chunk.
  a.on_message(msgs[0].data(), msgs[0].size());
  auto bad = msgs[1];
  bad[32] ^= 1;  // crc32 field
  r = a.on_message(bad.data(), bad.size());
  TEST_ASSERT_EQUAL(FrameError::ChunkMismatch, r.error);

  // Data beyond payload_length: a LAST chunk with extra bytes.
  for (int i = 0; i < 4; ++i) a.on_message(msgs[i].data(), msgs[i].size());
  auto longer = msgs[4];
  longer.push_back(0);
  r = a.on_message(longer.data(), longer.size());
  TEST_ASSERT_EQUAL(FrameError::ChunkOverflow, r.error);

  // LAST before payload_length reached.
  a.on_message(msgs[0].data(), msgs[0].size());
  auto early = msgs[1];
  early[7] = frame_flags::kLast;
  r = a.on_message(early.data(), early.size());
  TEST_ASSERT_EQUAL(FrameError::Incomplete, r.error);

  // CRC mismatch: flip a pixel in the last chunk.
  for (int i = 0; i < 4; ++i) a.on_message(msgs[i].data(), msgs[i].size());
  auto flipped = msgs[4];
  flipped[100] ^= 0xFF;
  r = a.on_message(flipped.data(), flipped.size());
  TEST_ASSERT_EQUAL(FrameError::CrcMismatch, r.error);
  TEST_ASSERT_EQUAL_STRING("crc_mismatch", frame_error_ack_code(r.error));

  // A new FIRST while a frame is unfinished aborts the old one and starts.
  a.on_message(msgs[0].data(), msgs[0].size());
  r = a.on_message(msgs[0].data(), msgs[0].size());
  TEST_ASSERT_TRUE(r.aborted_previous);
  TEST_ASSERT_EQUAL_UINT32(1, r.aborted_frame_id);
  TEST_ASSERT_EQUAL(AssemblyResult::Kind::InProgress, r.kind);
  for (int i = 1; i < 5; ++i) r = a.on_message(msgs[i].data(), msgs[i].size());
  TEST_ASSERT_EQUAL(AssemblyResult::Kind::Complete, r.kind);
  TEST_ASSERT_TRUE(fb.bytes() == vec("128x64.rgb565.bin"));

  // Unreadable message while a frame is in progress loses that frame.
  a.on_message(msgs[0].data(), msgs[0].size());
  const uint8_t junk[10] = {0};
  r = a.on_message(junk, sizeof junk);
  TEST_ASSERT_EQUAL(FrameError::Truncated, r.error);
  TEST_ASSERT_EQUAL_UINT32(1, r.frame_id);
  TEST_ASSERT_FALSE(a.active());
  fb.check_guards();
}

static void test_assembler_wrong_format_and_size() {
  const auto msgs = keyframe_msgs();
  {
    GuardedFb fb(128, 64, PixelFormat::MONO1);
    FrameAssembler a(g_decoder);
    a.set_target(fb.view, AssemblerLimits{});
    AssemblyResult r = a.on_message(msgs[0].data(), msgs[0].size());
    TEST_ASSERT_EQUAL(FrameError::WrongFormat, r.error);
    TEST_ASSERT_EQUAL_STRING("unsupported", frame_error_ack_code(r.error));
  }
  {
    GuardedFb fb(800, 480, PixelFormat::RGB565);
    FrameAssembler a(g_decoder);
    a.set_target(fb.view, AssemblerLimits{});
    AssemblyResult r = a.on_message(msgs[0].data(), msgs[0].size());
    TEST_ASSERT_EQUAL(FrameError::BadGeometry, r.error);  // keyframe must be native size
  }
  {  // region updates refused when the device does not accept them
    GuardedFb fb(128, 64, PixelFormat::RGB565);
    FrameAssembler a(g_decoder);
    AssemblerLimits lim;
    lim.allow_regions = false;
    a.set_target(fb.view, lim);
    const auto reg = vec("push.region.rgb565.rle.00.bin");
    TEST_ASSERT_EQUAL(FrameError::BadType, a.on_message(reg.data(), reg.size()).error);
  }
}

static void test_assembler_fuzz() {
  // Mutate valid messages at random; the assembler must never write outside
  // the framebuffer or crash (ASan/UBSan watch the rest).
  std::vector<std::vector<uint8_t>> pool = keyframe_msgs();
  pool.push_back(vec("push.region.rgb565.rle.00.bin"));
  for (int i = 0; i < 4; ++i) {
    char name[64];
    std::snprintf(name, sizeof name, "push.keyframe.rgb565.deflate.%02d.bin", i);
    pool.push_back(vec(name));
  }
  GuardedFb fb(128, 64, PixelFormat::RGB565);
  FrameAssembler a(g_decoder);
  g_decoder.set_window_buffer(g_window, sizeof g_window);
  a.set_target(fb.view, AssemblerLimits{});
  std::mt19937 rng(42);
  for (int i = 0; i < 20000; ++i) {
    std::vector<uint8_t> m = pool[rng() % pool.size()];
    const int mode = static_cast<int>(rng() % 4);
    if (mode == 0) {
      m[rng() % std::min<size_t>(m.size(), kFrameHeaderLen)] = static_cast<uint8_t>(rng());
    } else if (mode == 1) {
      m[rng() % m.size()] ^= static_cast<uint8_t>(1u << (rng() % 8));
    } else if (mode == 2) {
      m.resize(rng() % (m.size() + 1));
    }  // mode 3: unmodified (keeps sequences progressing)
    (void)a.on_message(m.data(), m.size());
  }
  fb.check_guards();
  g_decoder.set_window_buffer(nullptr, 0);
}

static void test_pull_body_path() {
  // The pull path builds a header from HTTP headers and feeds the body in
  // small reads, as from a TCP stream.
  const auto z = vec("128x64.mono1.deflate");
  const auto raw = vec("128x64.mono1.bin");
  GuardedFb fb(128, 64, PixelFormat::MONO1);
  FrameAssembler a(g_decoder);
  a.set_target(fb.view, AssemblerLimits{});
  FrameHeader h;
  h.type = FrameType::Keyframe;
  h.flags = frame_flags::kFirst | frame_flags::kLast;
  h.format = PixelFormat::MONO1;
  h.compression = Compression::Deflate;
  h.frame_id = 42;
  h.w = 128;
  h.h = 64;
  h.payload_length = static_cast<uint32_t>(z.size());
  h.crc32 = 0x7a404106;
  TEST_ASSERT_EQUAL(FrameError::None, a.begin_frame(h));
  for (size_t off = 0; off < z.size(); off += 5)
    TEST_ASSERT_EQUAL(FrameError::None, a.feed_payload(z.data() + off, std::min<size_t>(5, z.size() - off)));
  TEST_ASSERT_EQUAL(FrameError::None, a.finish_frame());
  TEST_ASSERT_TRUE(fb.bytes() == raw);
  // Body longer than Content-Length claims.
  TEST_ASSERT_EQUAL(FrameError::None, a.begin_frame(h));
  TEST_ASSERT_EQUAL(FrameError::None, a.feed_payload(z.data(), z.size()));
  const uint8_t extra = 0;
  TEST_ASSERT_EQUAL(FrameError::ChunkOverflow, a.feed_payload(&extra, 1));
  TEST_ASSERT_FALSE(a.active());
  // Body cut short.
  TEST_ASSERT_EQUAL(FrameError::None, a.begin_frame(h));
  TEST_ASSERT_EQUAL(FrameError::None, a.feed_payload(z.data(), z.size() - 3));
  TEST_ASSERT_EQUAL(FrameError::Incomplete, a.finish_frame());
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_crc_check_value);
  RUN_TEST(test_formats);
  RUN_TEST(test_rgb565_byte_order);
  RUN_TEST(test_mono1_bit_order);
  RUN_TEST(test_every_standalone_vector);
  RUN_TEST(test_inflate_windowed_into_region);
  RUN_TEST(test_inflate_window_too_small_for_stream);
  RUN_TEST(test_inflate_without_window_buffer);
  RUN_TEST(test_inflate_corrupt_and_truncated);
  RUN_TEST(test_rle_edge_cases);
  RUN_TEST(test_header_worked_example_bytes);
  RUN_TEST(test_header_rejections);
  RUN_TEST(test_geometry_rejections);
  RUN_TEST(test_push_keyframe_sequences);
  RUN_TEST(test_push_region_sequences);
  RUN_TEST(test_assembler_chunk_errors);
  RUN_TEST(test_assembler_wrong_format_and_size);
  RUN_TEST(test_assembler_fuzz);
  RUN_TEST(test_pull_body_path);
  return UNITY_END();
}
