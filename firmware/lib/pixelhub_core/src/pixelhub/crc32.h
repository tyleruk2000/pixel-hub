// CRC-32 (IEEE 802.3 / zlib): reflected polynomial 0xEDB88320, initial value
// and final XOR 0xFFFFFFFF. display-protocol.md §6.4. Check: "123456789" ->
// 0xCBF43926. A 1 KiB table in flash; the ESP32-S3 ROM crc32_le is not used
// because its init/final-XOR convention has not been verified (see
// docs/firmware-libraries.md).
#pragma once

#include <cstddef>
#include <cstdint>

namespace pixelhub {

class Crc32 {
 public:
  void reset() { state_ = 0xFFFFFFFFu; }
  void update(const uint8_t* data, size_t len);
  uint32_t value() const { return state_ ^ 0xFFFFFFFFu; }

  static uint32_t compute(const uint8_t* data, size_t len) {
    Crc32 c;
    c.update(data, len);
    return c.value();
  }

 private:
  uint32_t state_ = 0xFFFFFFFFu;
};

}  // namespace pixelhub
