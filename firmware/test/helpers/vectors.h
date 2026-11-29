// Host-test helpers: load protocol/v1/vectors and examples straight from the
// repository (single source of truth: nothing is copied into firmware/).
#pragma once

#include "pixelhub/json.h"

#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

namespace testutil {

inline std::vector<uint8_t> read_file(const std::string& path) {
  std::vector<uint8_t> out;
  FILE* f = std::fopen(path.c_str(), "rb");
  if (f == nullptr) return out;
  uint8_t buf[4096];
  size_t n;
  while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) out.insert(out.end(), buf, buf + n);
  std::fclose(f);
  return out;
}

inline std::string read_text(const std::string& path) {
  const std::vector<uint8_t> b = read_file(path);
  return std::string(b.begin(), b.end());
}

inline std::string vector_path(const std::string& name) {
  return std::string(PIXELHUB_VECTORS_DIR) + "/" + name;
}
inline std::string example_path(const std::string& name) {
  return std::string(PIXELHUB_EXAMPLES_DIR) + "/" + name;
}

inline std::vector<uint8_t> vec(const std::string& name) { return read_file(vector_path(name)); }
inline std::string example(const std::string& name) { return read_text(example_path(name)); }

// manifest.json, parsed once.
inline JsonDocument& manifest() {
  static JsonDocument doc;
  static bool loaded = false;
  if (!loaded) {
    const std::string text = read_text(vector_path("manifest.json"));
    if (deserializeJson(doc, text) != DeserializationError::Ok) {
      std::fprintf(stderr, "cannot parse manifest.json at %s\n", PIXELHUB_VECTORS_DIR);
      std::abort();
    }
    loaded = true;
  }
  return doc;
}

inline uint32_t hex32(const char* s) { return static_cast<uint32_t>(std::strtoul(s, nullptr, 16)); }

}  // namespace testutil
