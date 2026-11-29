# Display firmware (ESP32)

> **Status: compiles and passes host tests; not yet verified on hardware.**
> The `crowpanel-579-epaper` and `crowpanel-50-hmi` builds link and their
> logic is unit-tested on a PC against the protocol vectors, but nobody has
> run either on a CrowPanel yet. Pin assignments, panel timings and power
> handling, button wake, partial refresh after deep sleep, backlight PWM,
> touch and the WebSocket client come from the boards' documentation and the
> libraries' source, not from a test on the board. Both catalogue entries
> stay `experimental` until someone reports them working.

The firmware in [`firmware/`](../firmware/) is the device side of the
[display protocol](display-protocol.md): it joins Wi-Fi, finds the PixelHub
server, pairs, then fetches and shows frames. All rendering happens on the
server. One binary per board.

| Board | PlatformIO env | Transport | State |
|---|---|---|---|
| [Elecrow CrowPanel 5.79" e-paper](../hardware/catalogue/elecrow-crowpanel-579-epaper.yaml) (DIS08792E) | `crowpanel-579-epaper` | pull | compiles, host-tested |
| [Elecrow CrowPanel 5.0" HMI](../hardware/catalogue/elecrow-crowpanel-50-hmi.yaml) (DIS07050H, V1.0–V3.0) | `crowpanel-50-hmi` | push (pull fallback) | compiles, host-tested |

## Layout

```
firmware/
  platformio.ini            shared base, one env per board, `native` for host tests
  lib/pixelhub_core/        hardware-independent, MIT, no Arduino includes
  lib/pixelhub_platform/    ESP32 glue: Wi-Fi/portal, NVS, mDNS, HTTP, sleep, watchdog
  src/main.cpp, app.cpp     the shared app loop
  src/boards/<board>/       one board profile (display driver, pins, capabilities, buttons)
  test/                     Unity host tests (read protocol/v1 directly)
  scripts/                  merge_bin (post-build), sanitizer link flags, JSON schema check
  LICENSING.md              what each binary contains, and why the e-paper build is GPL-3.0
  PROTOCOL-NOTES.md         ambiguities found in the spec, and what the firmware does
```

`pixelhub_core` holds everything that can be tested on a PC: frame header
parsing and validation, CRC-32, chunk reassembly into a caller-provided
framebuffer with bounds checks, region updates, MONO1/RGB565 helpers, the
PackBits and zlib decoders (streaming, in any piece size), the JSON messages
(ArduinoJson with a fixed 24 KiB arena), the pairing flow, the pull wake
cycle, the push session state machine, backoff/sleep/refresh/token rules,
and the local screens with a built-in 5×7 font. Everything it needs from the
outside (clock, RNG, HTTP, display, settings, UI) is an interface in
`platform_api.h` / `device_api.h`.

## Building

Requirements: Python 3 and [PlatformIO Core](https://platformio.org/) 6.2.

```sh
uv tool install platformio==6.2.0     # or: pipx install platformio==6.2.0
cd firmware
pio run -e crowpanel-579-epaper       # firmware.bin and crowpanel-579-epaper.merged.bin
pio run -e crowpanel-50-hmi           # firmware.bin and crowpanel-50-hmi.merged.bin
pio test -e native                    # host tests with ASan/UBSan
uv run --no-project --with jsonschema python scripts/validate_json_out.py
```

The first build downloads the ESP32 toolchain and libraries (several hundred
MB into `~/.platformio`). Versions are pinned: `platformio/espressif32`
7.1.3, which brings the Arduino core 2.0.17 (ESP-IDF 4.4); GxEPD2 1.6.9
(e-paper); LovyanGFX 1.3.0 (LCD); ArduinoJson 7.4.3; WiFiManager 2.0.17.

Build output as of this version (`pio run`, release mode). Static numbers
only; heap and PSRAM use at run time have not been measured.

| | `crowpanel-579-epaper` | `crowpanel-50-hmi` |
|---|---:|---:|
| Static RAM (`.dram0.data` + `.bss`), of 327,680 B | 156,676 B | 208,720 B |
| Flash (app), of app slot | 982,909 B of 3,342,336 (`default_8MB.csv`) | 1,195,105 B of 3,145,728 (`huge_app.csv`, no OTA) |
| Merged image | 1,188,160 B | 1,261,088 B |
| RTC memory kept through deep sleep | 2,656 B | 2,656 B (unused: no deep sleep) |
| PSRAM | none | 768,000 B framebuffer, allocated once by LovyanGFX's `Bus_RGB` at start |

Biggest static buffers: e-paper framebuffer 26,928 B; JSON arena 24 KiB;
JSON body scratch 16 KiB; `tinfl` state about 11 KB; on the LCD also the
32 KiB deflate window, 15 KiB WebSocket message buffer and 24 KiB notice
patch. `tinfl_decompress` is the chip ROM copy (`0x40000828`), so inflating
costs no flash. The LCD build has one full-frame buffer (the panel's own, in
PSRAM); nothing else of frame size is allocated.

CI (`.github/workflows/firmware.yml`) runs the host tests, validates the
JSON the device builds against `protocol/v1/schemas`, builds every board env,
and uploads `bootloader.bin`, `partitions.bin`, `boot_app0.bin`,
`firmware.bin`, `firmware.elf` and `<env>.merged.bin` with SHA-256 sums.

## Host tests

`pio test -e native` builds the core for the PC with `-Wall -Wextra -Werror`
(plus `-Wshadow -Wconversion` for the core library) and runs it under
AddressSanitizer and UndefinedBehaviorSanitizer. The tests read
`protocol/v1/vectors/manifest.json`, the vector files and
`protocol/v1/examples/` from the repository at run time, so there are no
copies to drift. They cover:

- every standalone vector (all formats, `none`/`rle`/`deflate`, the
  window-9 and level-9 streams), decoded whole and in pieces of 1, 3, 7, 64
  and 1000 bytes, compared byte for byte and by CRC;
- the `push.*` sequences: chunked keyframes, a deflate stream split across
  messages, region updates for RGB565 (`rle`) and MONO1 (applied on top of
  their keyframes; outside the region nothing changes), the full-refresh flag,
  and the worked example's header bytes;
- rejection of truncated headers, wrong magic/version, `header_len` < 36,
  bad type/flags/format/compression/reserved, out-of-range and misaligned
  regions, chunk gaps, overlaps, overflow, early `LAST`, header mismatch, CRC
  mismatch, corrupt or truncated deflate, Adler-32 errors, RLE overruns; and
  20,000 random message mutations plus 2,000 corrupted deflate streams with
  guard bytes around the framebuffer;
- every JSON example the device parses or builds, strict field validation,
  nesting and size limits, fuzzed JSON;
- push mode against a scripted server that honours credits: keyframes,
  region updates presented as rectangles, deflate into regions that are not
  whole rows (through the 32 KiB window; without it the frame is acked
  `out_of_memory`), reconnect mid-frame and resume with a keyframe, the
  one-time stale signal 15 s after a disconnect, oversized messages
  (`too_large`), input queued while offline and sent after `welcome`,
  brightness from config and command;
- the gesture recogniser with synthetic touch traces: tap, long press
  (fires while held), swipes in four directions and at the 48 px threshold,
  slow swipes, drags that are neither, raw `touch` phases capped at 30
  `move`/s;
- the pairing flow (approve, reject, 410, expiry, 429, unreachable), the pull
  cycle against a scripted fake server (304, partial and forced full refresh,
  minimum refresh interval, token revoked, the 3-in-10-minutes rule for
  unparseable 401s, server down with backoff and a single offline notice,
  server changed, config version change, commands, input, bad frames, and
  429 on every endpoint),
  the push session against the push vectors (acks, commands, close codes,
  backoff reset, dead-connection timeout), and the screens and orientation
  mapping.

69 tests in four suites (`test_codec`, `test_json`, `test_logic`,
`test_push`). They do not test the ESP32 glue (`pixelhub_platform`, the
board profiles): Wi-Fi, NVS, mDNS, HTTPClient, the WebSocket client,
GxEPD2, LovyanGFX, GT911, PWM and sleep only run on a board.

## Flashing over USB

Both CrowPanels have a CH340C USB-UART bridge (the 5.0" HMI V1.0 needs BOOT +
RESET before every upload; V2.0/V3.0 switch automatically). The 5.79" has a CH340C USB-UART bridge on its USB-C port. Linux and
macOS usually include a driver; Windows may need the CH340 driver from the
chip vendor (WCH). The board's DTR/RTS transistors put the ESP32-S3 into
download mode automatically.

```sh
cd firmware
pio run -e crowpanel-579-epaper -t upload            # builds and flashes
pio device monitor -b 115200                          # serial log
```

Or with esptool and the merged image (one file at offset 0x0; the ESP32-S3
bootloader lives at 0x0):

```sh
esptool.py --chip esp32s3 --baud 921600 write_flash 0x0 crowpanel-579-epaper.merged.bin
```

If automatic download mode does not work: hold **BOOT**, press and release
**RST**, release **BOOT**, then flash; press **RST** afterwards to start the
firmware. To return the board to Elecrow's demo, flash the files in
Elecrow's `factory_firmware/` folder.

Flashing from a browser (ESP Web Tools with the merged image) is planned for
a later release; see [firmware-libraries.md](firmware-libraries.md#flashing-from-a-browser)
for the constraints (HTTPS page, Chrome/Edge/Firefox desktop).

## First start

1. **Provisioning.** With no Wi-Fi stored, the panel shows
   "1. Join Wi-Fi PixelHub-XXXX / 2. Open http://192.168.4.1" (XXXX from
   the board's MAC). Join that open network with a phone; the captive portal
   opens (or browse to `http://192.168.4.1`). Choose your Wi-Fi, enter the
   password and, optionally, the PixelHub server URL (`http://host:port`,
   e.g. `http://192.168.1.20:8080`). The portal closes after 5 minutes without
   a result and the board sleeps; press MENU to try again.
2. **Finding the server.** Without a URL the firmware looks for
   `_pixelhub._tcp` over mDNS and takes the first server that speaks v1. mDNS
   does not cross VLANs or routed subnets, and not from a Docker container on
   a bridge network: enter the URL in the portal then. It checks
   `GET /api/device/v1/info` before using a server.
3. **Pairing.** The panel shows a large code such as **K7Q-M4R**. In
   PixelHub open Devices, type the code, name the display and approve. The
   board polls every 5 s (±20 %) and shows the first frame as soon as it is
   approved. A code is valid for 10 minutes (server default); after three
   expired codes in a row the board shows "Pairing paused" and sleeps until a
   button press.
4. **Normal operation.** Each wake: `GET info` (same server?), `GET config`
   when it changed, run commands, send pending button presses, `GET frame`
   with `If-None-Match`, show it, `POST status`, deep sleep for the server's
   `X-PixelHub-Next-Poll` (at least 5 s, at most a day).

Serial output (115200 baud) logs each boot, the pairing outcome and each
cycle, e.g. `[pixelhub] cycle ok displayed 1 sleep 60 s`.

## Buttons (CrowPanel 5.79" e-paper)

| Button (GPIO) | Short press | Hold 5 s right after power-on, reset or wake |
|---|---|---|
| MENU (IO2) | wakes the board; sent as `button menu press` | **factory reset** |
| EXIT (IO1) | wakes; `button back press` | **re-open the Wi-Fi portal** (keeps the pairing) |
| Dial up (IO6) | wakes; `button up press` | — |
| Dial down (IO4) | wakes; `button down press` | — |
| Dial press (IO5) | wakes; `button confirm press` | — |

Presses wake the board from deep sleep (ext1, any button low) and are posted
with `POST input` in that wake, before the frame is fetched, so a server that
reacts immediately shows the result at once. The server maps buttons to
actions (`up` → previous, `down` → next, `confirm` → select, `back` → back,
`menu` → home). Presses while the board is awake (pairing, portal) are not
reported. Long presses are not detected. RST and BOOT are not inputs.

Whether all five GPIOs wake the board from deep sleep has not been tried
(Elecrow's own firmware wakes on IO2 only); the firmware enables internal RTC
pull-ups on them during sleep.

**Factory reset** (hold MENU for 5 s): the panel says "Factory reset", the
board tells the server it is leaving (`POST unpair`, best effort), erases its
settings (server URL, token, config) and the stored Wi-Fi, and restarts into
provisioning. Also remove the device in PixelHub if the server was not
reachable.

## Screens and the offline notice

The board draws three kinds of screen itself, in its own 5×7 font, upright
for the configured `orientation`: provisioning instructions, the pairing
code, and short status messages ("Searching for PixelHub", "Server changed",
"Pairing rejected", ...). Frames from the server always arrive in the panel's
native orientation (792 × 272, as GxEPD2 rotation 0) and are never rotated.

When the server is unreachable the board keeps the last image (e-paper holds
it without power), retries at most twice per wake (2 s, 4 s, ±20 %), then
sleeps 60 s, 120 s, 240 s, … up to the poll interval. It does not refresh the
panel or restart. After three failed wakes and at least 30 minutes without
contact it draws one small box in the bottom-right corner, "Server
unreachable - last update 12:04", once; the next successful wake replaces it
with a fresh frame. A network error or 5xx never erases the pairing; only a
`401` with `token_revoked`/`token_unknown` does (or three unparseable `401`s
over at least 10 minutes, for captive portals and proxies).

## E-paper refresh

- The server's `X-PixelHub-Refresh: full` is always obeyed.
- Otherwise partial, except: the first frame after power-on or reset, and
  after `full_refresh_every` partial refreshes (config; 20 if null) the board
  does a full refresh to clear ghosting. The value 20 is a starting point to
  tune on hardware.
- Two refreshes are at least `min_refresh_interval_s` (5 s, a firmware
  policy) apart.
- Frame data goes straight from the HTTP body through the decoder into one
  26,928-byte MONO1 framebuffer, which is exactly GxEPD2's bitmap layout and
  the SSD1683 RAM layout (1 = white, MSB = leftmost pixel); no conversion or
  second buffer. GxEPD2 handles the two cascaded SSD1683 controllers and the
  seam between them.

## Power and deep sleep

No current has been measured; none is claimed here.

- Between wakes the ESP32-S3 is in deep sleep with a timer and the buttons
  as wake sources; Wi-Fi is off.
- The panel controller is put into its deep-sleep mode (GxEPD2
  `hibernate()`) before the ESP32 sleeps. By default the panel supply switch
  (GPIO7) and the panel's RST and CS lines are held high through deep sleep,
  so the controller keeps its RAM and the next frame can be a partial
  refresh (GxEPD2 documents this "power kept" mode). Building with
  `-DPIXELHUB_EPD_KEEP_POWER_IN_SLEEP=0` switches the panel off instead:
  probably less sleep current (unmeasured), but every refresh after a sleep is
  then a full refresh with its flashing.
- The board has a Li-ion connector and charger but no battery voltage
  measurement, so status reports battery fields as `null`, and the
  capabilities say `"battery": false`.
- A wake with no change is: Wi-Fi join (fast path with the last BSSID and
  channel), `GET info`, `GET frame` → 304, `POST status`. How long that takes
  on this board is not known yet.
- The provisioning portal times out after 5 minutes so a board on battery
  does not stay in AP mode.

## Security

- The device token is stored in NVS in plain flash. Anyone with the board
  can read it; revoke lost boards in PixelHub. ESP32-S3 flash encryption
  would protect it at rest; it is not enabled by this build (it is a
  one-way eFuse decision per board).
- The token is sent only in the `Authorization` header, never in a URL, and
  only after `GET info` at the stored address reports the server_id the
  board was paired with.
- Plain HTTP: anyone on the LAN can read the token and frames
  ([§13](display-protocol.md#13-security-considerations)). This version does
  not speak https.
- Every value from the network is validated before use: tokens, ids, ETags
  and codes by pattern, JSON by field and size, frames by header, region,
  decoded length and CRC.

## Troubleshooting

| Symptom | Check |
|---|---|
| Nothing on the panel after flashing | Serial log at 115200. Without any line, re-flash in manual download mode (BOOT + RST). |
| Portal does not appear | Join `PixelHub-XXXX` and open `http://192.168.4.1` by hand. Hold EXIT for 5 s while pressing RST to force it. |
| "Searching for PixelHub" | mDNS not reaching the board (VLAN, Docker bridge, AP isolation): enter the URL in the portal (hold EXIT 5 s at power-on). |
| "Pairing is closed" | Open pairing in PixelHub → Devices. |
| "Pairing failed: collected by another client" | Someone else fetched the token (§13.2). Remove the device in PixelHub; the board shows a new code after a minute. |
| "Server changed" | The server at the stored address has another server_id (reinstalled?). Factory reset and pair again. |
| Image never updates, log shows `frame_rejected` | The server sent a frame the board refused (size, format, CRC). The reason is in the next status report's `errors`. |
| Ghosting builds up | Lower `full_refresh_every` in the display settings. |

## CrowPanel 5.0" HMI (push and touch)

**Revisions.** One env covers V1.0, V2.0 and V3.0 (same pins and panel).
At boot the firmware looks for V3.0's PCA9557 I/O expander at I2C 0x18; if
present it runs Elecrow's GT911 reset sequence through it, otherwise it
probes the GT911 directly (V1/V2). If no GT911 answers at 0x5D or 0x14 (for
instance a unit with the resistive layer that the V3.0 schematic also
carries), the capabilities say `touch: null` and the screen just shows
frames. Check the module marking on arrival: the Amazon listing claims an
LX6 CPU, which this firmware (ESP32-S3) would not run on.

**Display.** LovyanGFX's `Bus_RGB`/`Panel_RGB` drive the 16-bit RGB panel
with Elecrow's V3.0 timings (12 MHz pixel clock). Its one PSRAM framebuffer
(800 × 480 × 2 = 768,000 B) is the decode target: frames go from the
WebSocket straight into it. LovyanGFX keeps RGB565 high byte first in memory
(its `swap565` layout; `Bus_RGB.inl` maps the first byte to the R/G-high data
lines), which is exactly protocol RGB565, so there is no conversion. After a
frame or region the changed lines are written back from the CPU cache so the
LCD DMA sees them. There is no back buffer, so a frame that is still arriving
may show partly (§6.5 allows this); credits are 1.

**Push.** After pairing the board uses push unless config says `pull`.
Before each connection it checks `GET info` (same `server_id`) and, the first
time, `GET config`. The WebSocket (ESP-IDF `esp_websocket_client`, inside the
Arduino core) sends the token in the upgrade's `Authorization` header with
subprotocol `pixelhub.device.v1`; messages up to 15,360 B are reassembled in
one static buffer and decoded in the client's task. It acks every frame after
it is shown, answers commands, sends status every `status_interval_s`,
treats 3 × `heartbeat_s` without traffic as a dead connection, and reconnects
with the §6.9 backoff (1001: 1–5 s; 4003: ≥ 60 s; 4001: unpair; 4004: pull).
The client cannot report why a handshake failed, so after every failed
handshake it calls `GET config` once to catch a revoked token
([PROTOCOL-NOTES](../firmware/PROTOCOL-NOTES.md) N14). In pull mode it stays
awake (no deep sleep) and polls.

**Offline.** 15 s after the connection drops, the last frame stays on screen
but a box "Offline - last update HH:MM" is drawn over its bottom-right corner
and the backlight dims to a third; the first frame after reconnecting (always
a keyframe) replaces it and restores the brightness. The board never presents
a stale frame as live.

**Touch.** The GT911 is polled every 10 ms; the first contact goes through
the gesture recogniser in `pixelhub_core` (tap ≤ 300 ms and ≤ 16 px, long
press ≥ 600 ms, swipe ≥ 48 px, all in native coordinates) and becomes
`input` events; with `config.input.raw_touch` raw `touch` phases are sent as
well. Events made while disconnected are queued (≤ 32) and sent after the
next `welcome`.

**Backlight.** GPIO2 drives the EN pin of the MT9201 LED driver, whose
datasheet allows 20 kHz–1 MHz PWM on EN for dimming; the firmware uses 25 kHz
PWM for `brightness` (config) and `set_brightness`. Not tried on the board;
build with `-DPIXELHUB_BACKLIGHT_PWM=0` for on/off (any value > 0 = on).
There is no screen-off schedule in config (N15); `brightness: 0` turns the
backlight off.

**Local actions** (no usable buttons: BOOT is the pixel clock). Touch and
hold the screen right after power-on: 5 s opens the Wi-Fi portal, 15 s does a
factory reset. There is no on-screen feedback during the hold.

**Not done:** no local brightness gesture; status `rssi`/heap only (no
battery); https; OTA.

## Adding a board

1. Add the catalogue entry (`hardware/catalogue/<id>.yaml`) with sources.
2. Create `firmware/src/boards/<board>/` implementing `src/board.h`: a
   `DisplayDriver`, the capabilities from facts, buttons and wake GPIOs.
3. Add `[env:<board>]` extending `esp32s3_base` with
   `build_src_filter = +<*> -<boards/> +<boards/<board>/>` and its libraries
   pinned; add it to the CI matrix.

## Licensing

The firmware source is MIT. The `crowpanel-579-epaper` binary links GxEPD2
(GPL-3.0) and is therefore distributed under GPL-3.0, with this repository as
its complete source. The `crowpanel-50-hmi` binary links LovyanGFX
(MIT/BSD-2-Clause) and no GPL code, so it stays MIT plus the LGPL/Apache
Arduino core. Details and the full dependency list:
[firmware/LICENSING.md](../firmware/LICENSING.md).
