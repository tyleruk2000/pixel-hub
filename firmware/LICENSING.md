# Firmware licensing

A summary for users and contributors, not legal advice.

## Source

| Part | Licence |
|---|---|
| `lib/pixelhub_core/` (protocol codec, decoders, JSON, state machines, screens, font) | MIT, as the rest of PixelHub |
| `lib/pixelhub_platform/` (ESP32 glue) | MIT |
| `src/app.cpp`, `src/main.cpp`, `src/board.h` | MIT |
| `src/boards/crowpanel_579_epaper/` | MIT as written, but it links GxEPD2 (GPL-3.0): see below |
| `src/boards/crowpanel_50_hmi/` | MIT (links LovyanGFX, MIT AND BSD-2-Clause) |
| `src/boards/oled/` | MIT, uses Arduino Wire and ESP-IDF SPI. [LilyGO reference notice](src/boards/oled/THIRD_PARTY.md) |
| `src/boards/hub75/` | MIT (links ESP32-HUB75-MatrixPanel-DMA, MIT) |
| `web-flasher/`, `scripts/build_flasher_site.py` | MIT; the assembled site vendors ESP Web Tools (Apache-2.0) |
| `test/`, `scripts/` | MIT |

The 5×7 font in `pixelhub_core/src/pixelhub/font5x7.cpp` was typed in for
this project in the shape of the common public-domain 5×7 character-LCD
glyphs; it is not copied from a licensed source file.

No third-party source is vendored in this directory. Every dependency is a
PlatformIO package pinned to an exact version in `platformio.ini`.

## What each firmware binary contains

| Dependency | Version | Licence | In which build |
|---|---|---|---|
| Arduino core for ESP32 (`framework-arduinoespressif32`, via `platformio/espressif32` 7.1.3) | 2.0.17 (package 4.20017.260907) | LGPL-2.1-or-later (core); ESP-IDF 4.4 parts Apache-2.0 | all ESP32 builds |
| ArduinoJson (`bblanchon/ArduinoJson`) | 7.4.3 | MIT | all |
| WiFiManager (`tzapu/WiFiManager`) | 2.0.17 | MIT | all ESP32 builds |
| GxEPD2 (`zinggjm/GxEPD2`) | 1.6.9 | **GPL-3.0** | `crowpanel-579-epaper` only |
| LovyanGFX (`lovyan03/LovyanGFX`) | 1.3.0 | MIT AND BSD-2-Clause (`library.json`; `license.txt`: FreeBSD for LovyanGFX, plus the MIT/BSD notices of the Adafruit_ILI9341, Adafruit_GFX and TFT_eSPI code it derives from) | `crowpanel-50-hmi` only |
| `esp_websocket_client` (ESP-IDF 4.4, inside the Arduino core) | as bundled | Apache-2.0 | push boards (`crowpanel-50-hmi`, HUB75 envs) |
| ESP32-HUB75-MatrixPanel-DMA (registry `mrfaptastic/ESP32 HUB75 LED MATRIX PANEL DMA Display`) | 3.1.0 | MIT (`LICENSE.txt`) | `esp32s3-hub75`, `esp32s3-hub75-octal`, `matrixportal-s3-hub75`; built with `NO_GFX`, so Adafruit GFX is not linked |
| miniz `tinfl` | chip ROM | (ROM code; not linked from source) | ESP32-S3 builds call the ROM copy |
| miniz 3.0.2 (`richgel999/miniz`) | 3.0.2 | MIT | host tests only, never in firmware |
| Unity (`throwtheswitch/Unity`) | 2.6.1 | MIT | host tests only |

GxEPD2 lists Adafruit GFX as a dependency; this firmware uses only GxEPD2's
raw panel class, which does not include it, so Adafruit GFX and BusIO are
excluded (`lib_ignore`) and are not in the binary.

## The CrowPanel 5.79" e-paper binary is GPL-3.0

The project decision: keep the firmware core MIT, and let this one board's
build link GxEPD2 (GPL-3.0). Consequences:

- The `crowpanel-579-epaper` binary (and its merged image) is a combined work
  under **GPL-3.0**. Whoever distributes it must offer the complete
  corresponding source under GPL-3.0. That source is this public repository
  at the commit the binary was built from, plus the pinned PlatformIO
  packages it names; release notes must say so and link the commit.
- The MIT files keep their MIT licence; you may reuse them under MIT outside
  this build. MIT is GPL-compatible, which is what makes the combination
  possible.
- The Arduino core's LGPL-2.1 terms (allowing relinking with a modified
  library) are satisfied by the same complete source.
- GxEPD2 is used only in `src/boards/crowpanel_579_epaper/board.cpp`, behind
  the `DisplayDriver` interface in `pixelhub_core/platform_api.h`. An
  MIT-licensed SSD1683 driver (init, write RAM for both controllers, full
  and partial refresh, deep sleep: see Elecrow's example driver for the
  command sequence) can replace it without changes elsewhere, which would
  make this board's binary MIT + LGPL like the others.
- Do not copy GxEPD2 source into this repository.

## The CrowPanel 5.0" HMI binary stays MIT-compatible

`crowpanel-50-hmi` links LovyanGFX 1.3.0, whose `license.txt` contains only
FreeBSD (2-clause BSD) and MIT texts (checked: no GPL text in it). Of its
bundled fonts only the GLCD 5×7 font (from Adafruit GFX, BSD) is linked;
the IPA and efont font files, which carry other licences, are not in the
binary (checked with `nm` on the build). The binary is therefore PixelHub
(MIT), ArduinoJson and WiFiManager (MIT), LovyanGFX (MIT/BSD), plus the
Arduino core (LGPL-2.1, Apache-2.0 ESP-IDF). Ship the BSD/MIT notices from
LovyanGFX's `license.txt` with it; the LGPL part is satisfied by this public
source. No GPL code is linked.

## HUB75 binaries are MIT-compatible

The three HUB75 envs link ESP32-HUB75-MatrixPanel-DMA 3.1.0 (MIT, its
`LICENSE.txt`) built with `NO_GFX`, plus the MIT libraries and the
LGPL-2.1/Apache-2.0 Arduino core above: no GPL code. Ship the library's MIT
notice with the binary.

## Web flasher

The flasher page and its build script are MIT. The assembled site
(`firmware/dist/flasher/`, GitHub Pages) also contains ESP Web Tools 10.5.2
(Apache-2.0; it bundles esptool-js, Apache-2.0, and other npm packages under
their own licences), copied unchanged from the npm tarball with its
`LICENSE`, and the firmware images with their licence files (see
`licenses/` on the site). The e-paper image there is GPL-3.0 as described
above; the page links the source commit it was built from.
