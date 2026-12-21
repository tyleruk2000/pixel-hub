#include "pixelhub/screens.h"

#include <cstdio>
#include <cstring>

#include "pixelhub/font5x7.h"

namespace pixelhub {

Canvas::Canvas(const FramebufferView& fb, uint16_t orientation)
    : fb_(fb), orient_(orientation % 90 == 0 && orientation < 360 ? orientation : 0) {
  const bool swap = orient_ == 90 || orient_ == 270;
  uw_ = swap ? fb.height : fb.width;
  uh_ = swap ? fb.width : fb.height;
}

void Canvas::to_native(int xu, int yu, int& xn, int& yn) const {
  const int W = fb_.width, H = fb_.height;
  switch (orient_) {
    case 90: xn = yu; yn = H - 1 - xu; break;
    case 180: xn = W - 1 - xu; yn = H - 1 - yu; break;
    case 270: xn = W - 1 - yu; yn = xu; break;
    default: xn = xu; yn = yu; break;
  }
}

void Canvas::pixel(int x, int y, bool black) {
  if (inv_) black = !black;
  if (x < 0 || y < 0 || x >= uw_ || y >= uh_ || !fb_.valid()) return;
  int xn, yn;
  to_native(x, y, xn, yn);
  const uint32_t stride = fb_.stride();
  uint8_t* row = fb_.data + static_cast<size_t>(yn) * stride;
  switch (fb_.format) {
    case PixelFormat::MONO1: mono1_set(fb_.data, stride, xn, yn, !black); break;
    case PixelFormat::GRAY2: {
      uint8_t& b = row[xn / 4];
      const int shift = 6 - 2 * (xn % 4);
      b = static_cast<uint8_t>((b & ~(0x3 << shift)) | ((black ? 0 : 3) << shift));
      break;
    }
    case PixelFormat::GRAY4: {
      uint8_t& b = row[xn / 2];
      const int shift = (xn % 2) ? 0 : 4;
      b = static_cast<uint8_t>((b & ~(0xF << shift)) | ((black ? 0 : 0xF) << shift));
      break;
    }
    case PixelFormat::GRAY8: row[xn] = black ? 0 : 255; break;
    case PixelFormat::RGB565: rgb565_write_be(row + 2 * xn, black ? 0x0000 : 0xFFFF); break;
    case PixelFormat::RGB888: std::memset(row + 3 * xn, black ? 0 : 255, 3); break;
    case PixelFormat::Invalid: break;
  }
}

void Canvas::clear(bool white) {
  if (!fb_.valid()) return;
  const size_t n = static_cast<size_t>(payload_size(fb_.format, fb_.width, fb_.height));
  if (inv_) white = !white;
  std::memset(fb_.data, white ? 0xFF : 0x00, n);  // 0xFF is white in every v1 format
}

void Canvas::fill_rect(int x, int y, int w, int h, bool black) {
  for (int j = 0; j < h; ++j)
    for (int i = 0; i < w; ++i) pixel(x + i, y + j, black);
}

void Canvas::frame_rect(int x, int y, int w, int h, int t) {
  fill_rect(x, y, w, t, true);
  fill_rect(x, y + h - t, w, t, true);
  fill_rect(x, y, t, h, true);
  fill_rect(x + w - t, y, t, h, true);
}

int Canvas::text(int x, int y, const char* s, int scale) {
  if (s == nullptr) return x;
  if (scale < 1) scale = 1;
  for (; *s; ++s) {
    const uint8_t* g = glyph5x7(*s);
    for (int col = 0; col < kGlyphW; ++col)
      for (int row = 0; row < kGlyphH; ++row)
        if (g[col] & (1u << row)) fill_rect(x + col * scale, y + row * scale, scale, scale, true);
    x += kGlyphAdvance * scale;
  }
  return x;
}

int Canvas::text_width(const char* s, int scale) {
  const int n = s ? static_cast<int>(std::strlen(s)) : 0;
  return n == 0 ? 0 : (n * kGlyphAdvance - 1) * scale;
}

int Canvas::fit_scale(const char* s, int w, int max_scale) {
  for (int sc = max_scale; sc > 1; --sc)
    if (text_width(s, sc) <= w) return sc;
  return 1;
}

Rect upright_rect_to_native(const Rect& r, uint16_t o, uint16_t W, uint16_t H) {
  // Map the two corners, then normalise.
  auto map = [&](int xu, int yu, int& xn, int& yn) {
    switch (o) {
      case 90: xn = yu; yn = H - 1 - xu; break;
      case 180: xn = W - 1 - xu; yn = H - 1 - yu; break;
      case 270: xn = W - 1 - yu; yn = xu; break;
      default: xn = xu; yn = yu; break;
    }
  };
  int x0, y0, x1, y1;
  map(r.x, r.y, x0, y0);
  map(r.x + r.w - 1, r.y + r.h - 1, x1, y1);
  Rect n;
  n.x = static_cast<uint16_t>(x0 < x1 ? x0 : x1);
  n.y = static_cast<uint16_t>(y0 < y1 ? y0 : y1);
  n.w = static_cast<uint16_t>((x0 < x1 ? x1 - x0 : x0 - x1) + 1);
  n.h = static_cast<uint16_t>((y0 < y1 ? y1 - y0 : y0 - y1) + 1);
  return n;
}

int wrap_text(const char* text, int max_chars, void (*emit)(const char*, void*), void* ctx) {
  if (text == nullptr || max_chars < 1) return 0;
  char line[128];
  if (max_chars > static_cast<int>(sizeof line) - 1) max_chars = sizeof line - 1;
  int lines = 0;
  const char* p = text;
  while (*p) {
    while (*p == ' ') ++p;
    if (!*p) break;
    int len = 0, last_space = -1;
    while (p[len] && p[len] != '\n' && len < max_chars) {
      if (p[len] == ' ') last_space = len;
      ++len;
    }
    int take = len;
    if (p[len] && p[len] != '\n' && p[len] != ' ' && last_space > 0) take = last_space;
    std::memcpy(line, p, static_cast<size_t>(take));
    line[take] = '\0';
    emit(line, ctx);
    ++lines;
    p += take;
    if (*p == '\n') ++p;
  }
  return lines;
}

// ---- Screens -------------------------------------------------------------------

namespace {
struct LineCtx {
  Canvas* c;
  int y;
  int scale;
  int x;
};
void draw_line(const char* line, void* p) {
  auto* ctx = static_cast<LineCtx*>(p);
  ctx->c->text(ctx->x, ctx->y, line, ctx->scale);
  ctx->y += (kGlyphH + 3) * ctx->scale;
}
int max_chars(int width, int scale) { return (width + scale) / (kGlyphAdvance * scale); }
}  // namespace

Canvas Screens::canvas() {
  Canvas c(display_.framebuffer(), orientation_);
  c.set_inverted(led_);
  return c;
}

bool Screens::compact() const {
  FramebufferView fb = const_cast<DisplayDriver&>(display_).framebuffer();
  const bool swap = orientation_ == 90 || orientation_ == 270;
  return (swap ? fb.width : fb.height) < 120;
}

void Screens::finish() {
  display_.present(RefreshMode::Full);
  ++shown_;
}

void Screens::show_provisioning(const char* ap_name, const char* ap_ip) {
  Canvas c = canvas();
  c.clear();
  if (compact()) {  // e.g. 128x64: three short lines
    const int w = c.width() - 4;
    c.text(2, 2, "Wi-Fi setup", Canvas::fit_scale("Wi-Fi setup", w, 2));
    c.text(2, 24, ap_name ? ap_name : "", Canvas::fit_scale(ap_name, w, 1));
    c.text(2, 36, ap_ip ? ap_ip : "192.168.4.1", 1);
    finish();
    return;
  }
  const int m = 16, w = c.width() - 2 * m;
  int y = m;
  c.text(m, y, "PixelHub", Canvas::fit_scale("PixelHub", w, 5));
  y += 8 * 5 + 8;
  char l1[64], l2[64];
  std::snprintf(l1, sizeof l1, "1. Join Wi-Fi %s", ap_name ? ap_name : "");
  std::snprintf(l2, sizeof l2, "2. Open http://%s", ap_ip ? ap_ip : "192.168.4.1");
  const int s = Canvas::fit_scale(l1, w, 3) < Canvas::fit_scale(l2, w, 3) ? Canvas::fit_scale(l1, w, 3)
                                                                         : Canvas::fit_scale(l2, w, 3);
  c.text(m, y, l1, s);
  y += (kGlyphH + 4) * s;
  c.text(m, y, l2, s);
  y += (kGlyphH + 4) * s + 8;
  LineCtx ctx{&c, y, 2, m};
  wrap_text("Enter your Wi-Fi and, if asked, the PixelHub address.", max_chars(w, 2), draw_line, &ctx);
  finish();
}

void Screens::show_pairing_code(const char* code, const char* server) {
  Canvas c = canvas();
  c.clear();
  if (compact()) {
    c.text(2, 2, "Pair", 1);
    const int cs = Canvas::fit_scale(code, c.width() - 4, 6);
    c.text((c.width() - Canvas::text_width(code, cs)) / 2, (c.height() - kGlyphH * cs) / 2, code, cs);
    const char* hint = "PixelHub > Devices";
    c.text(2, c.height() - kGlyphH - 2, hint, 1);
    finish();
    return;
  }
  const int m = 16, w = c.width() - 2 * m;
  const char* title = "Pairing code";
  c.text(m, m, title, 3);
  const int cs = Canvas::fit_scale(code, w, 12);
  const int cw = Canvas::text_width(code, cs);
  const int cy = m + 10 * 3 + 6;
  c.text((c.width() - cw) / 2, cy, code, cs);
  int y = cy + kGlyphH * cs + 12;
  LineCtx ctx{&c, y, 2, m};
  wrap_text("Enter this code in PixelHub > Devices.", max_chars(w, 2), draw_line, &ctx);
  if (server != nullptr && server[0]) {
    char line[96];
    std::snprintf(line, sizeof line, "Server: %s", server);
    wrap_text(line, max_chars(w, 2), draw_line, &ctx);
  }
  finish();
}

void Screens::show_message(const char* title, const char* detail) {
  Canvas c = canvas();
  c.clear();
  if (compact()) {
    const int ts = Canvas::fit_scale(title, c.width() - 4, 2);
    c.text(2, 2, title, ts);
    LineCtx ctx{&c, 2 + (kGlyphH + 3) * ts, 1, 2};
    if (detail != nullptr) wrap_text(detail, max_chars(c.width() - 4, 1), draw_line, &ctx);
    finish();
    return;
  }
  const int m = 16, w = c.width() - 2 * m;
  const int ts = Canvas::fit_scale(title, w, 4);
  c.text(m, m, title, ts);
  LineCtx ctx{&c, m + (kGlyphH + 5) * ts, 2, m};
  if (detail != nullptr) wrap_text(detail, max_chars(w, 2), draw_line, &ctx);
  finish();
}

void Screens::show_identify(const char* name) {
  Canvas c = canvas();
  c.clear();
  // Test pattern: border and a checker strip, plus the device name.
  c.frame_rect(0, 0, c.width(), c.height(), 6);
  for (int x = 12; x + 16 <= c.width() - 12; x += 32) c.fill_rect(x, 12, 16, 16, true);
  const char* n = (name && name[0]) ? name : "PixelHub display";
  const int s = Canvas::fit_scale(n, c.width() - 32, 6);
  c.text(16, (c.height() - kGlyphH * s) / 2, n, s);
  finish();
}

void Screens::show_offline_marker() {
  // 4×4 red square in the upright top-right corner (light ink on mono panels).
  const FramebufferView fb = display_.framebuffer();
  const bool swap = orientation_ == 90 || orientation_ == 270;
  const int uw = swap ? fb.height : fb.width;
  Rect n = upright_rect_to_native(Rect{static_cast<uint16_t>(uw - 5), 1, 4, 4}, orientation_, fb.width,
                                  fb.height);
  const uint8_t ppb = pixels_per_byte(fb.format);
  if (ppb > 1) {  // byte-align for sub-byte formats
    n.x = static_cast<uint16_t>(n.x - n.x % ppb);
    n.w = static_cast<uint16_t>((n.w + ppb - 1) / ppb * ppb);
    if (n.x + n.w > fb.width) n.w = static_cast<uint16_t>(fb.width - n.x);
  }
  FramebufferView pv;
  pv.data = patch_;
  pv.width = n.w;
  pv.height = n.h;
  pv.format = fb.format;
  pv.size = patch_size_;
  if (!pv.valid()) return;
  const size_t bytes = static_cast<size_t>(payload_size(fb.format, n.w, n.h));
  if (fb.format == PixelFormat::RGB565) {
    for (size_t i = 0; i + 1 < bytes; i += 2) rgb565_write_be(patch_ + i, 0xF800);
  } else if (fb.format == PixelFormat::RGB888) {
    for (size_t i = 0; i + 2 < bytes; i += 3) {
      patch_[i] = 0xFF;
      patch_[i + 1] = 0;
      patch_[i + 2] = 0;
    }
  } else {
    std::memset(patch_, led_ ? 0xFF : 0x00, bytes);
  }
  display_.present_patch(patch_, n, RefreshMode::Partial);
}

void Screens::show_offline_notice(const char* text) {
  const FramebufferView fb = display_.framebuffer();
  if (!fb.valid() || text == nullptr) return;
  if (compact()) {
    show_offline_marker();
    return;
  }
  const int scale = 2;
  const bool swap = orientation_ == 90 || orientation_ == 270;
  const int uw = swap ? fb.height : fb.width, uh = swap ? fb.width : fb.height;
  int pw = Canvas::text_width(text, scale) + 12;
  const int ph = kGlyphH * scale + 10;
  if (pw > uw - 8) pw = uw - 8;
  Rect up{static_cast<uint16_t>(uw - pw - 4), static_cast<uint16_t>(uh - ph - 4),
          static_cast<uint16_t>(pw), static_cast<uint16_t>(ph)};
  Rect n = upright_rect_to_native(up, orientation_, fb.width, fb.height);
  // Byte-align for sub-byte formats (§6.4 rule, also GxEPD2's).
  const uint8_t ppb = pixels_per_byte(fb.format);
  if (ppb > 1) {
    const uint16_t x0 = static_cast<uint16_t>(n.x - n.x % ppb);
    uint32_t x1 = static_cast<uint32_t>(n.x) + n.w;
    x1 = (x1 + ppb - 1) / ppb * ppb;
    if (x1 > fb.width) x1 = fb.width;
    n.x = x0;
    n.w = static_cast<uint16_t>(x1 - x0);
  }
  FramebufferView pv;
  pv.data = patch_;
  pv.width = n.w;
  pv.height = n.h;
  pv.format = fb.format;
  pv.size = patch_size_;
  if (!pv.valid()) return;  // patch buffer too small: skip the notice
  Canvas c(pv, orientation_);
  c.set_inverted(led_);
  c.clear();
  c.frame_rect(0, 0, c.width(), c.height(), 1);
  c.text(6, 5, text, scale);
  display_.present_patch(patch_, n, RefreshMode::Partial);
}

}  // namespace pixelhub
