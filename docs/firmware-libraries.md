# Firmware libraries and flashing

Status: research notes for D1–D4 · checked 2026-11-29 · nothing here has been
run on hardware by this project

What the ESP32 firmware (`firmware/`, PlatformIO, C++) can build on, with
licences, and what each choice means for the
[display protocol](display-protocol.md). Board facts are in the
[hardware catalogue](../hardware/catalogue/README.md). "Version seen" is the
newest tag or `library.properties`/`library.json` on the default branch on the
check date; registry versions were not checked separately.

## Licences and distribution

PixelHub is MIT. Firmware binaries the project publishes link these libraries,
so their licences apply to the binaries:

- **GPL-3.0 (GxEPD2)** — a binary that includes GxEPD2 must be distributed
  under GPL-3.0 terms, with its complete corresponding source. Keep the e-paper
  firmware's source public and say so on the release; or write a small
  MIT-licensed SSD1683 driver instead (the CrowPanel 5.79" needs only init,
  write RAM for two controllers, refresh and sleep; Elecrow's own example
  driver shows the command sequence).
- **LGPL-2.1 (arduinoWebSockets)** — static linking into firmware requires
  letting users relink with a modified library (ship object files or full
  source). Simpler: use ESP-IDF's `esp_websocket_client` (Apache-2.0), or
  publish the full firmware source. (A summary of obligations, not legal advice.)
- Everything else below is MIT, BSD or Apache-2.0.

## Display libraries

| Library | Use | ESP32-S3 | Licence | PlatformIO | Version seen | Notes |
|---|---|---|---|---|---|---|
| [GxEPD2](https://github.com/ZinggJM/GxEPD2) | E-paper (SSD1683 on the CrowPanel 5.79") | Yes (Arduino, hardware SPI) | GPL-3.0 | `zinggjm/GxEPD2` | 1.6.9 | Class `GxEPD2_579_GDEY0579T93` (792×272, two SSD1683, partial and fast partial update). Buffer: 1 = white, MSB first: same as protocol MONO1. Needs Adafruit GFX |
| [LovyanGFX](https://github.com/lovyan03/LovyanGFX) | RGB-parallel and SPI LCD, touch (GT911) | Yes (`Bus_RGB`, `Panel_RGB` for LCD_CAM) | MIT AND BSD-2-Clause | `lovyan03/LovyanGFX` | 1.3.0 | Used by Elecrow's CrowPanel 5.0" examples. RGB framebuffer in PSRAM stored as `swap565_t`: protocol RGB565 (big-endian) copies straight in. No bounce-buffer option in `Bus_RGB` |
| ESP-IDF [`esp_lcd`](https://github.com/espressif/esp-idf/tree/master/components/esp_lcd) | RGB/SPI/i80 panels without Arduino | Yes | Apache-2.0 | part of ESP-IDF | IDF v6.1.1 | RGB panel driver supports bounce buffers in internal RAM (`bounce_buffer_size_px`), which help when PSRAM is busy with Wi-Fi. Its framebuffer is native little-endian RGB565: swap bytes per pixel |
| [ESP32-HUB75-MatrixPanel-DMA](https://github.com/mrcodetastic/ESP32-HUB75-MatrixPanel-DMA) | HUB75 | Yes (LCD_CAM + GDMA); DMA buffers in PSRAM only with octal PSRAM (`-DSPIRAM_DMA_BUFFER`) | MIT | `mrcodetastic/ESP32 HUB75 LED MATRIX PANEL DMA Display` | 3.1.3 | Default colour depth 8 bits. 128×64 (2 × 64×64): 32 row pairs × 128 px × 8 planes × 2 B = 65,536 B per buffer, 131,072 B double-buffered. 64×64 panels need the E pin. README warns of Wi-Fi problems on the Adafruit MatrixPortal S3 |
| [LVGL](https://github.com/lvgl/lvgl) | Device-side UI | Yes | MIT | `lvgl/lvgl` | 9.6.0 | **Not used in v1** (universal-displays.md: thin firmware). Elecrow's examples pin 8.3.3 / 9.1.0. Revisit only if local interaction is too slow |

## Wi-Fi provisioning

The firmware needs: join an access point from a phone, enter the PixelHub URL
manually when mDNS fails, store both in NVS, and re-enter provisioning on a
long button press.

| Option | Licence | Version seen | Fits? |
|---|---|---|---|
| [WiFiManager](https://github.com/tzapu/WiFiManager) (tzapu) | MIT | 2.0.17 | Access point + captive portal, custom parameters (a "PixelHub URL" field). Arduino only. Simplest path |
| [IotWebConf](https://github.com/prampec/IotWebConf) | MIT | 3.2.2 tag (3.2.1 in `library.properties`) | Portal plus a config page that stays available; last commit 2025-03. More than needed |
| ESP-IDF `wifi_provisioning` (BLE or SoftAP, phone app or `esp_prov`) | Apache-2.0 | in ESP-IDF up to v5.5; removed from ESP-IDF master/v6.0, continued as `network_provisioning` in [idf-extra-components](https://github.com/espressif/idf-extra-components/tree/master/network_provisioning) | Needs Espressif's phone app or a custom one; no free-form URL field without custom endpoints. Better for a product than for a hobby build |

Recommendation: WiFiManager for v1 (captive portal with an extra URL field and
the mDNS results as hints). Its blocking portal must time out (e.g. 5 min) on
battery devices and sleep, or an e-paper device without Wi-Fi will drain its
battery.

## WebSocket and HTTP clients

| Client | Licence | Custom headers on the upgrade | Max message | Notes |
|---|---|---|---|---|
| ESP-IDF [`esp_websocket_client`](https://github.com/espressif/esp-protocols/tree/master/components/esp_websocket_client) | Apache-2.0 | Yes: `headers` config field (CRLF-terminated lines), `esp_websocket_client_append_header()`, `esp_websocket_client_set_headers()` | Large payloads are delivered in `buffer_size` pieces with `payload_offset`/`payload_len` | Component 1.8.0 (needs IDF ≥ 5.0). Subprotocol via `subprotocol`. Pings every `ping_interval_sec` (default 10 s); `pingpong_timeout_sec` disconnect |
| [arduinoWebSockets](https://github.com/links2004/arduinoWebSockets) (links2004) | LGPL-2.1 | Yes: `setAuthorization(const char*)` writes `Authorization: <string>` verbatim; `setExtraHeaders()` | Whole frame buffered; frames above `WEBSOCKETS_MAX_DATA_SIZE` (default 15 × 1024) close with 1009 | 2.7.2 tag / 2.7.3 on master. Sends `Origin: file://` by default. `enableHeartbeat(ping, timeout, count)` |
| [ArduinoWebsockets](https://github.com/gilmaimon/ArduinoWebsockets) (gilmaimon) | GPL-3.0 | not checked | not checked | 0.5.4, last commit 2024-06. Not recommended (licence, activity) |
| ESP-IDF `esp_http_client` | Apache-2.0 | Yes (`esp_http_client_set_header`) | Streams the body (`esp_http_client_read`) | For pull mode: `If-None-Match`, `Range`, custom response headers |

These findings set protocol §6: the token goes in the upgrade's
`Authorization` header (no first-message auth), and frames are split into
self-describing messages of at most `max_message_bytes` (default 15360 fits
arduinoWebSockets' default) instead of relying on WebSocket fragmentation.

For deflate, ESP32 and ESP32-S3 ROMs include miniz's `tinfl_decompress`
(`esp_rom/include/miniz.h`), and CRC-32 can use the ROM's `crc32_le`
(check against the vectors' CRC-32: the ROM function's initial-value
convention was not verified here).

## Flashing from a browser

The owner wants flashing "via the web". It is feasible with limits.

**Tools.** [ESP Web Tools](https://github.com/esphome/esp-web-tools)
(Apache-2.0, 10.5.x; `<esp-web-install-button manifest="…">`) is built on Espressif's
[esptool-js](https://github.com/espressif/esptool-js) (Apache-2.0, 0.7.1).
Both use the Web Serial API.

**Manifest.**

```json
{
  "name": "PixelHub CrowPanel 5.79",
  "version": "0.1.0",
  "new_install_prompt_erase": true,
  "builds": [
    { "chipFamily": "ESP32-S3", "parts": [{ "path": "crowpanel-579-epaper.merged.bin", "offset": 0 }] }
  ]
}
```

`chipFamily` values include `ESP32`, `ESP32-S2`, `ESP32-S3`, `ESP32-C3` and
others; a build may set `"serialType": "uart"` or `"cdc"` to ship different
images for USB-UART bridges and native USB.

**Merged binaries for ESP32-S3.** The ESP32-S3 second-stage bootloader lives
at **0x0** (esptool's `esp32s3` target: `BOOTLOADER_FLASH_OFFSET = 0x0`; the
original ESP32 and ESP32-S2 use 0x1000). Build one merged image per board with
`esptool merge_bin -o <board>.merged.bin --chip esp32s3 0x0 bootloader.bin
0x8000 partitions.bin 0xe000 boot_app0.bin 0x10000 firmware.bin` (offsets as
PlatformIO's Arduino build lays them out; confirm from the build log) and
flash it at offset 0. Note that the ESP Web Tools README's own example lists
the S3 bootloader at 4096; with a merged image at 0 that question does not
arise. The ESP Web Tools site also advises flash mode `dio` for merged images
(override `qio`/`qout`).

**Browser constraints.**

- Web Serial exists only in secure contexts: `https://` pages, or
  `http://localhost`. ESP Web Tools states it needs HTTPS. A PixelHub server
  reached as `http://pixelhub.local:8080` is **not** a secure context, so the
  management UI cannot flash from that origin. Options: a static flasher page
  on HTTPS (for example GitHub Pages with the release binaries), PixelHub
  behind an HTTPS reverse proxy, or the UI opened on the server machine as
  `http://localhost:8080`.
- Browser support: ESP Web Tools' page lists Google Chrome, Microsoft Edge,
  Mozilla Firefox and Chrome on Android, and not iOS. None has been tried by
  this project yet.
- USB-UART bridges (CH340C on the Elecrow boards) use the host's serial
  driver, which some systems need installed; native USB (USB-Serial/JTAG) uses
  the standard CDC class.

**Reference boards.**

| Board | USB | Download mode |
|---|---|---|
| CrowPanel 5.79" e-paper | CH340C | Automatic (DTR/RTS → EN/IO0 transistors); fallback BOOT + RST |
| CrowPanel 5.0" HMI (DIS07050H) | CH340C | V2.0/V3.0 automatic; V1.0 needs BOOT + RESET each time |
| CrowPanel Advance 5.0" | USB-UART (chip not identified) | unknown |
| Waveshare ESP32-S3-RGB-Matrix | Native USB | BOOT + RST |
| Adafruit MatrixPortal S3 | Native USB | BOOT + RESET |
| ESP32-S3-DevKitC-1 | Both ports | BOOT + RESET |
| ESP32 Trinity | CH340C | unknown |

Native USB boards: if the running firmware has reconfigured the USB port,
automatic entry into the ROM bootloader may not work (expected, not tested);
the BOOT + RESET buttons do not depend on firmware.

## Sources

- GxEPD2 `src/gdey/GxEPD2_579_GDEY0579T93.h`, `src/GxEPD2_BW.h`, `LICENSE`, `library.properties` at `de82887`.
- LovyanGFX `src/lgfx/v1/platforms/esp32s3/Bus_RGB.inl`, `Panel_RGB.inl`, `src/lgfx/v1/misc/colortype.hpp`, `library.json` at `dd228d1`.
- ESP32-HUB75-MatrixPanel-DMA README, `src/ESP32-HUB75-MatrixPanel-I2S-DMA.h/.cpp`, `library.json`, `LICENSE.txt` at `4f0cb20`.
- LVGL `library.json` (9.6.0, MIT); Elecrow repos for the versions they pin.
- arduinoWebSockets `src/WebSockets.h`, `src/WebSockets.cpp`, `src/WebSocketsClient.cpp`, `LICENSE` at `1c77130`.
- esp-protocols `components/esp_websocket_client/include/esp_websocket_client.h`, `idf_component.yml` at `84c2909`.
- ESP-IDF `components/esp_rom/include/miniz.h`, `components/esp_rom/esp32s3/ld/esp32s3.rom.ld`, `components/esp_rom/esp32/ld/esp32.rom.ld`, `components/esp_lcd/rgb/include/esp_lcd_panel_rgb.h` (master); `components/wifi_provisioning` present on `release/v5.5`, absent on `master` and `release/v6.0`.
- WiFiManager, IotWebConf, ArduinoWebsockets: `LICENSE`, `library.properties`, tags.
- ESP Web Tools README and site (<https://esphome.github.io/esp-web-tools/>), `package.json` (10.5.3); esptool-js `package.json` (0.7.1); esptool `esptool/targets/esp32s3.py`.

## Corrections and findings from the first firmware build (2026-11-29)

Checked while building `firmware/` (`crowpanel-579-epaper`) with PlatformIO
6.2.0 on Linux. These are build-time and source facts; none was tried on a
board.

- **Arduino core version.** `platformio/espressif32` 7.1.3 (registry,
  published 2026-09-11) installs `framework-arduinoespressif32`
  4.20017.260907, which is **Arduino core 2.0.17 on ESP-IDF 4.4**
  (`esp_arduino_version.h`), not core 3.x. APIs differ from IDF 5 (for
  example `esp_task_wdt_init(timeout_s, panic)`). The 8.0.0 platform
  (2026-10-19) was not tried.
- **WebSocket client is already in the core.** That core's ESP-IDF 4.4 SDK
  ships `esp_websocket_client` (header and `libesp_websocket_client.a`), with
  `headers`, `subprotocol`, `ping_interval_sec`, `pingpong_timeout_sec` and
  `buffer_size` in its config struct; `esp_websocket_client_append_header()`
  is **not** in this version (use the `headers` string). So push mode needs
  neither an extra component nor the LGPL arduinoWebSockets.
- **ROM tinfl links.** With `#include "esp32s3/rom/miniz.h"`, the firmware's
  `tinfl_decompress` resolves to `0x40000828` (absolute, from
  `esp32s3.rom.ld`), so no inflate code is in flash. The ROM header is
  configured with a 32-bit bit buffer; `sizeof(tinfl_decompressor)` fits the
  firmware's 11,264-byte slot (static_assert, on target and host).
- **ROM `crc32_le` not used.** Its convention is still unverified; the
  firmware uses a 1 KiB table CRC-32 that is checked against every vector.
- **GxEPD2 without Adafruit GFX.** GxEPD2 1.6.9's `library.properties`
  depends on Adafruit GFX, and PlatformIO resolves that to the newest
  version (2.0.0 on the check date) even when another is pinned. The raw panel
  class `GxEPD2_579_GDEY0579T93` (constructor `(cs, dc, rst, busy)`; no
  GxEPD2_BW wrapper) does not include it, so the firmware excludes GFX and
  BusIO with `lib_ignore`. Its own full-screen buffer is therefore not
  allocated either: the protocol MONO1 framebuffer is passed to
  `writeImage()` directly.
- **GxEPD2 init details.** `init(…, initial=true)` makes the first
  `writeImage()` clear the screen with an extra full refresh; the firmware
  always passes `initial=false` and decides full/partial itself. `init()`
  always pulses RST. `refresh(x, y, w, h)` on this panel runs a partial
  update over the whole screen. `GxEPD2_BW::display()` follows every refresh
  with `writeImageAgain()` so the controller's previous-image RAM matches the
  screen; the firmware does the same.
- **ext1 wake on several buttons.** IDF 4.4 for ESP32-S3 has
  `ESP_EXT1_WAKEUP_ANY_LOW`, so all five active-low CrowPanel buttons (IO1,
  IO2, IO4, IO5, IO6) can be one wake source.
- **WiFiManager 2.0.17** compiles and links against core 2.0.17 (no compiler
  warnings were printed in this build).
- **Merged image offsets** from the build's own `FLASH_EXTRA_IMAGES`:
  bootloader 0x0, partitions 0x8000, `boot_app0.bin` 0xe000, app 0x10000
  (`default_8MB.csv`). `esptool merge_bin --flash_mode dio` produced a
  1,047,520-byte image.

## Findings from the CrowPanel 5.0" HMI build (2026-11-29)

Build-time and source facts from `crowpanel-50-hmi`; nothing tried on a
board.

- **LovyanGFX 1.3.0** (registry, 2026-11-06; `library.json`: MIT AND
  BSD-2-Clause; `license.txt` holds only FreeBSD/BSD and MIT texts) builds
  with Arduino core 2.0.17. Its ESP32-S3 `Bus_RGB` allocates one contiguous
  PSRAM framebuffer of `width × 2 × height` bytes (768,000 for 800×480),
  returned by `getDMABuffer()`, which GDMA scans in a loop; the line pitch is
  `(width + 3) & ~3` pixels, i.e. exactly the protocol stride for 800 px.
  `rgb565sig_tbl` sends the first byte of each pixel on `pin_data[8..15]`
  (G3–R4), so memory holds RGB565 high byte first: protocol RGB565 copies in
  unchanged (confirms the earlier `swap565_t` reading).
- **No cache write-back in LovyanGFX's Bus_RGB.** The firmware calls
  `Cache_WriteBack_Addr` over the changed lines after each frame or region.
  Whether that is needed and sufficient is unverified.
- **Elecrow's V3.0 example is not on upstream LovyanGFX.** It builds with a
  LovyanGFX copied into Elecrow's repo (`file://../Arduino/libraries/LovyanGFX`)
  and calls `bus.getFrameBuffer(0/1)` and `bus.presentFrameBuffer()` (double
  buffering for LVGL); upstream 1.3.0's ESP32-S3 `Bus_RGB` has neither. The pin list and timings
  were taken from it; the API was not.
- **esp_websocket_client in ESP-IDF 4.4** passes the upgrade headers via the
  `headers` string and the subprotocol via `subprotocol`; frames bigger than
  `buffer_size` arrive as several events with `payload_offset`/`payload_len`;
  the close frame (opcode 8) arrives as a data event; the HTTP status of a
  refused upgrade is not reported (PROTOCOL-NOTES N14).
- **MT9201 backlight driver** (CrowPanel 5.0" U4): the datasheet text
  (Aerosemi, via <https://m.eeworld.com.cn/datasheet_new_part/MT9201,aerosemi,22616147.html>)
  specifies EN as enable and brightness input for 20 kHz–1 MHz PWM. The
  original PDF was not read; the firmware uses 25 kHz and has an on/off
  fallback flag.

## Findings from the HUB75 boards and the web flasher (2026-11-29)

- **ESP32-HUB75-MatrixPanel-DMA** is published in the PlatformIO registry
  as `mrfaptastic/ESP32 HUB75 LED MATRIX PANEL DMA Display` (not
  `mrcodetastic/...`). Versions 3.1.3 and 3.1.1 were days old on the check
  date; the firmware pins **3.1.0** (2026-10-10), whose `library.properties`
  lists `esp32,esp32s2,esp32s3` and whose `LICENSE.txt` is MIT. It builds
  with Arduino core 2.0.17 and `-DNO_GFX` (no Adafruit GFX).
- In 3.1.0, `HUB75_I2S_CFG::clk_speed` defines `HZ_10M = 8000000` and
  `HZ_15M = 16000000`; panel options go through the `HUB75_I2S_CFG`
  constructor (width, height, chain, pins, `shift_driver`, `line_driver`,
  double buffer, clock, latch blanking (0 = auto), clock phase, minimum
  refresh, colour depth). Line decoders such as SM5266P moved to a separate
  `line_driver` enum. Its ESP32-S3 default pins (`esp32s3-default-pins.hpp`)
  match the catalogue, with E = -1 (PixelHub sets 9).
- **Flash mode for merged images:** PlatformIO maps the octal memory types
  (`opi_opi`, `opi_qspi`) to esptool `--flash_mode dout`; the firmware's
  `merge_bin.py` now follows the platform and only replaces qio/qout by dio.
- **MatrixPortal S3** board definition (`adafruit_matrixportal_esp32s3`)
  adds Adafruit's `tinyuf2.bin` at 0x410000 and `ARDUINO_USB_CDC_ON_BOOT=1`;
  the PixelHub env uses `default_8MB.csv` and drops the tinyuf2 image.
- **Original ESP32** (Trinity): the PixelHub firmware does not link without shrinking
  its RAM use: `dram0_0_seg` overflows by 55,936 bytes with the current buffers.
- **ESP Web Tools 10.5.2** (npm, 2026-11-12, Apache-2.0; integrity
  `sha512-i5qsHv1b…` pinned in `build_flasher_site.py`) depends on
  esptool-js `^0.7.0` and `@improv-wifi/serial-sdk` 3.0.0. The button treats
  a browser as supported when `navigator.serial` or `navigator.usb` exists
  (WebUSB is used on Android) and as allowed when `isSecureContext`; slots
  `activate`, `unsupported`, `not-allowed`. Manifest part paths are resolved
  against the manifest URL. Options seen in the dialog code:
  `new_install_prompt_erase`, `new_install_skip_erase`,
  `new_install_improv_wait_time` (default 10 s after a fresh install).
- **Improv Wi-Fi serial** framing per `@improv-wifi/serial-sdk` 3.0.0
  (Apache-2.0): checksum = sum of all bytes before it & 0xFF; the client ends
  packets with `\n` and discards a line on `\n` before a full 9-byte header;
  RPC result data is `[command, total_len, (len, bytes)…]`. The protocol has
  no field for anything but SSID and password.
- **Pages actions** current majors (tags checked 2026-11-29):
  `actions/configure-pages@v6`, `actions/upload-pages-artifact@v5`,
  `actions/deploy-pages@v5`.
