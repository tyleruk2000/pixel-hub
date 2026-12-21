// Built-in 5×7 bitmap font for the device's own screens (ASCII 0x20–0x7E).
// Each glyph is 5 column bytes, bit 0 = top row. Characters outside the
// range draw as '?'.
#pragma once

#include <cstdint>

namespace pixelhub {

constexpr int kGlyphW = 5;
constexpr int kGlyphH = 7;
constexpr int kGlyphAdvance = 6;  // 1 column of spacing

const uint8_t* glyph5x7(char c);

}  // namespace pixelhub
