# Hardware catalogue

One YAML file per board, validated by [`schema.json`](schema.json). The file
name is the board's `id`, which is also the `model` a device reports in its
[capabilities](../../docs/display-protocol.md#2-capabilities).

Every fact in an entry has a source in its `evidence` list. Anything nobody has
confirmed is written `unknown`, never guessed. Retail listings are recorded
under `purchase_listings` as claims, not evidence.

Library, provisioning, WebSocket and browser-flashing findings that apply to
all boards are in [docs/firmware-libraries.md](../../docs/firmware-libraries.md).

## Status

| Status | Meaning |
|---|---|
| `fully_tested` | The project's firmware has been run on this board by a maintainer, against the protocol conformance checklist, and a report is linked |
| `experimental` | A reference board with a firmware target being built; nobody has reported it working yet |
| `community` | Someone outside the project reports it working with a published configuration; not checked by maintainers |
| `planned` | Researched; no firmware target yet |
| `unsupported` | Known not to work, or deliberately out of scope (the entry says why) |

No board has been run by this project: everything here is `experimental` or
`planned`.

## Boards

| Board | Status | Transport | Why |
|---|---|---|---|
| [Elecrow CrowPanel 5.79" e-paper](elecrow-crowpanel-579-epaper.yaml) | experimental | pull | First e-paper board (D2) |
| [Elecrow CrowPanel 5.0" HMI (DIS07050H)](elecrow-crowpanel-50-hmi.yaml) | experimental | push + pull | First LCD + touch board (D3) |
| [Waveshare ESP32-S3-RGB-Matrix](waveshare-esp32-s3-rgb-matrix.yaml) | experimental | push | HUB75 (D4); fixed wiring, octal PSRAM |
| [ESP32-S3-DevKitC-1 + HUB75 wiring](generic-esp32-s3-devkitc-hub75.yaml) | experimental | push | HUB75 (D4); same pins and firmware env as the Waveshare board |
| [Elecrow CrowPanel Advance 5.0"](elecrow-crowpanel-advance-50-hmi.yaml) | planned | push + pull | Different board from DIS07050H; revision-dependent backlight |
| [Adafruit MatrixPortal S3](adafruit-matrixportal-s3.yaml) | experimental | push | Compiles. Flashing replaces the UF2 bootloader layout. HUB75 library warns of Wi-Fi problems |
| [ESP32 Trinity](brian-lough-esp32-trinity.yaml) | planned | push | Original ESP32, not S3 |
| [LilyGO T-Display-S3 AMOLED](lilygo-t-display-s3-amoled.yaml) | experimental | push + pull | 1.91-inch QSPI V2.0 only |
| [ESP32-S3-DevKitC-1 + SSD1306](generic-esp32-s3-devkitc-ssd1306.yaml) | experimental | push + pull | N16R8 v1.1 with Adafruit #326 |
| [M5Stack CoreS3](m5stack-cores3.yaml) | planned | push | |
| [M5Stack M5Paper](m5stack-m5paper.yaml) | planned | pull | Original ESP32; 16-grey e-paper (GRAY4) |

Not yet researched: Waveshare ESP32-S3 e-paper and AMOLED boards.

## What matters for firmware

- **CrowPanel 5.79":** two SSD1683 controllers behind one 792×272 panel with an
  8-column seam that Elecrow's driver skips by addressing an 800-wide buffer;
  GxEPD2's `GxEPD2_579_GDEY0579T93` handles the split and takes a 792-wide
  buffer. GPIO7 switches panel power. No battery ADC. CH340C with auto-reset.
- **CrowPanel 5.0" (DIS07050H):** ESP32-S3-WROOM-1-N4R8 (4 MB flash, 8 MB octal
  PSRAM), 16-bit RGB parallel, pixel clock on GPIO0 (the BOOT strap), GT911
  whose reset/interrupt go through a PCA9557 on V3.0, backlight enable on GPIO2.
  768,000 bytes per full frame. The Amazon listing owned for it claims an LX6
  CPU, which contradicts Elecrow's documentation.
- **HUB75 on ESP32-S3:** 64 KiB of DMA buffer for 128×64 at 8-bit depth (double
  with double buffering); octal PSRAM can hold it; the E line is required for
  64×64 panels.

## Contributing a board report

Open an issue or pull request titled `Board report: <id>` with:

1. The board's exact name, revision printed on the PCB, and module marking (photo).
2. Firmware version and PlatformIO environment, or your own configuration.
3. Which protocol checks passed (the device checklist in
   [display-protocol.md §14.2](../../docs/display-protocol.md#142-device-checklist)),
   and anything that did not work.
4. Measurements if you have them: deep-sleep current, wake-cycle time, frames
   per second over Wi-Fi, free heap after connect.
5. For a new board: a YAML file following `schema.json`, with a source URL for
   every fact and `unknown` for everything else.

A maintainer moves a board to `community` on a credible report with a
reproducible configuration, and to `fully_tested` only after running it
themselves. Check a new entry with any JSON Schema 2020-12 validator, e.g.
`uv run --no-project --with pyyaml --with jsonschema python -c "…"` loading
the YAML and `schema.json`.
