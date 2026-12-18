// Bus-independent checks for the two experimental OLED profiles.
#include <unity.h>

#include <algorithm>
#include <array>
#include <vector>

#include "../../src/boards/oled/panels.h"

using namespace board::panels;
using pixelhub::Rect;

void setUp() {}
void tearDown() {}

static void test_oled_first_and_last_pixels() {
  Pages pages;
  uint8_t image[1024] = {};
  image[0] = 0x81;
  image[sizeof image - 1] = 1;
  TEST_ASSERT_TRUE(pages.update(image, {0, 0, 128, 64}, 16));
  TEST_ASSERT_EQUAL_HEX8(1, pages.data[0]);
  TEST_ASSERT_EQUAL_HEX8(1, pages.data[7]);
  TEST_ASSERT_EQUAL_HEX8(0x80, pages.data[1023]);
  TEST_ASSERT_EQUAL(
      3, std::count_if(std::begin(pages.data), std::end(pages.data), [](uint8_t b) { return b != 0; }));
}

static void test_oled_patch_crosses_page_without_erasing_neighbours() {
  Pages pages;
  std::fill_n(pages.data, 1024, 0xff);
  const uint8_t patch[] = {0x80, 0x01};
  TEST_ASSERT_TRUE(pages.update(patch, {8, 7, 8, 2}, 1));
  TEST_ASSERT_EQUAL_HEX8(0xff, pages.data[8]);
  TEST_ASSERT_EQUAL_HEX8(0x7f, pages.data[9]);
  TEST_ASSERT_EQUAL_HEX8(0xfe, pages.data[128 + 8]);
  TEST_ASSERT_EQUAL_HEX8(0xff, pages.data[128 + 15]);
  TEST_ASSERT_EQUAL_HEX8(0xff, pages.data[16]);
  TEST_ASSERT_EQUAL_HEX8(0xff, pages.data[128 + 7]);
}

static void test_bad_windows_do_not_reach_either_panel() {
  Pages pages;
  uint8_t p[16] = {};
  TEST_ASSERT_FALSE(pages.update(p, {2, 0, 8, 1}, 1));
  TEST_ASSERT_FALSE(pages.update(p, {0, 0, 11, 1}, 2));
  TEST_ASSERT_FALSE(pages.update(p, {0, 0, 16, 1}, 1));
  TEST_ASSERT_FALSE(pages.update(p, {0, 63, 8, 2}, 1));
  TEST_ASSERT_FALSE(pages.update(p, {128, 0, 8, 1}, 1));
  TEST_ASSERT_FALSE(pages.update(nullptr, {0, 0, 8, 1}, 1));
  for (auto r : {Rect{0, 0, 0, 1}, Rect{0, 0, 1, 0}, Rect{0, 535, 1, 2}, Rect{239, 0, 2, 1},
                 Rect{65535, 65535, 2, 3}}) {
    TEST_ASSERT_FALSE(within(r, 240, 536));
  }
}

static void test_amoled_rgb565_windows_and_partial_rows() {
  const Rect region{238, 534, 2, 2};
  const uint8_t rows[] = {0xf8, 0, 0x07, 0xe0, 0, 0, 0, 0x1f, 0xff, 0xff};
  std::vector<uint8_t> sent;
  const auto emit = [&](const Rect& r, const uint8_t* buffer, size_t bytes) {
    TEST_ASSERT_EQUAL(238, r.x);
    TEST_ASSERT_EQUAL(534, r.y);
    TEST_ASSERT_EQUAL(2, r.w);
    TEST_ASSERT_EQUAL(2, r.h);
    sent.assign(buffer, buffer + bytes);
    return true;
  };
  uint8_t dma[8];
  TEST_ASSERT_TRUE(blit(rows, region, 6, dma, sizeof dma, emit));
  const uint8_t expected[] = {0xf8, 0, 0x07, 0xe0, 0, 0x1f, 0xff, 0xff};
  TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, sent.data(), sizeof expected);
  const auto limits = address_range(region.y, region.h);
  const uint8_t want[] = {0x02, 0x16, 0x02, 0x17};
  TEST_ASSERT_EQUAL_UINT8_ARRAY(want, limits.data(), sizeof want);
  TEST_ASSERT_FALSE(blit(rows, region, 3, dma, sizeof dma, emit));
  TEST_ASSERT_FALSE(blit(rows, region, 6, dma, 2, emit));
}

static void test_amoled_full_frame_is_bounded_and_transfer_errors_stop_blit() {
  std::vector<uint8_t> frame(240 * 536 * 2, 0xaa);
  uint8_t dma[3840];
  size_t count = 0;
  auto emit = [&](const Rect& r, const uint8_t*, size_t bytes) {
    TEST_ASSERT_EQUAL(count, static_cast<size_t>(r.y) * 480);
    TEST_ASSERT_LESS_OR_EQUAL(sizeof dma, bytes);
    TEST_ASSERT_EQUAL(r.w * r.h * 2u, bytes);
    count += bytes;
    return true;
  };
  TEST_ASSERT_TRUE(blit(frame.data(), {0, 0, 240, 536}, 480, dma, sizeof dma, emit));
  TEST_ASSERT_EQUAL(frame.size(), count);
  int attempts = 0;
  TEST_ASSERT_FALSE(blit(frame.data(), {0, 0, 240, 536}, 480, dma, sizeof dma,
                         [&](const Rect&, const uint8_t*, size_t) { return ++attempts < 2; }));
  TEST_ASSERT_EQUAL(2, attempts);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_oled_first_and_last_pixels);
  RUN_TEST(test_oled_patch_crosses_page_without_erasing_neighbours);
  RUN_TEST(test_bad_windows_do_not_reach_either_panel);
  RUN_TEST(test_amoled_rgb565_windows_and_partial_rows);
  RUN_TEST(test_amoled_full_frame_is_bounded_and_transfer_errors_stop_blit);
  return UNITY_END();
}
