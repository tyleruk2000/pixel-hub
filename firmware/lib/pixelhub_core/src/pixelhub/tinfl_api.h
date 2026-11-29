// Private: where tinfl_decompress comes from.
//  - ESP32 targets: the chip ROM (esp_rom/include/<target>/rom/miniz.h,
//    addresses in <target>.rom.ld), so inflating costs no flash.
//  - Host tests: miniz (MIT), fetched by PlatformIO for the native env only.
// Only payload_decoder.cpp includes this.
#pragma once

#if defined(ESP_PLATFORM)
#include "sdkconfig.h"
#if defined(CONFIG_IDF_TARGET_ESP32S3)
#include "esp32s3/rom/miniz.h"
#elif defined(CONFIG_IDF_TARGET_ESP32)
#include "esp32/rom/miniz.h"
#else
#error "PixelHub: no ROM tinfl mapping for this ESP32 target yet"
#endif
#else
#include "miniz.h"
#endif
