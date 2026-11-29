# Display firmware (ESP32)

> **Status: compiles and passes host tests; not yet verified on hardware.**
> The `crowpanel-579-epaper` build links and its logic is unit-tested on a PC
> against the protocol vectors, but nobody has run it on a CrowPanel yet.
> Pin assignments, panel power handling, button wake and partial refresh
> after deep sleep come from the board's documentation and the libraries'
> source, not from a test on the board. The catalogue entry stays
> `experimental` until someone reports it working.

The firmware in [`firmware/`](../firmware/) is the device side of the
[display protocol](display-protocol.md): it joins Wi-Fi, finds the PixelHub
server, pairs, then fetches and shows frames. All rendering happens on the
server. One binary per board.

| Board | PlatformIO env | Transport | State |
|---|---|---|---|
| [Elecrow CrowPanel 5.79" e-paper](../hardware/catalogue/elecrow-crowpanel-579-epaper.yaml) (DIS08792E) | `crowpanel-579-epaper` | pull | compiles, host-tested |
| [Elecrow CrowPanel 5.0" HMI](../hardware/catalogue/elecrow-crowpanel-50-hmi.yaml) | — | push + pull | next; not started |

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
pio test -e native                    # host tests with ASan/UBSan
uv run --no-project --with jsonschema python scripts/validate_json_out.py
```

The first build downloads the ESP32 toolchain and libraries (several hundred
MB into `~/.platformio`). Versions are pinned: `platformio/espressif32`
7.1.3, which brings the Arduino core 2.0.17 (ESP-IDF 4.4); GxEPD2 1.6.9;
ArduinoJson 7.4.3; WiFiManager 2.0.17.

Build output for `crowpanel-579-epaper` as of this version (from
`pio run`, release mode):

| | Used | Of |
|---|---:|---:|
| Static RAM (`.dram0.data` + `.bss`) | 156,628 B | 327,680 B |
| Flash (app) | 981,541 B | 3,342,336 B (app slot of `default_8MB.csv`) |
| RTC memory kept through deep sleep (`.rtc_noinit`) | 2,656 B | |

The biggest static buffers: framebuffer 26,928 B, JSON arena 24 KiB, JSON
body scratch 16 KiB, `tinfl` state about 11 KB. `tinfl_decompress` is the
chip ROM copy (it links to address `0x40000828`), so inflating costs no
flash. PSRAM is not used.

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
- the pairing flow (approve, reject, 410, expiry, 429, unreachable), the pull
  cycle against a scripted fake server (304, partial and forced full refresh,
  minimum refresh interval, token revoked, the 3-in-10-minutes rule for
  unparseable 401s, server down with backoff and a single offline notice,
  server changed, config version change, commands, input, bad frames, 429),
  the push session against the push vectors (acks, commands, close codes,
  backoff reset, dead-connection timeout), and the screens and orientation
  mapping.

They do not test the ESP32 glue (`pixelhub_platform`, the board profile):
Wi-Fi, NVS, mDNS, HTTPClient, GxEPD2 and sleep only run on the board.

## Flashing over USB

The CrowPanel 5.79" has a CH340C USB-UART bridge on its USB-C port. Linux and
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

## Buttons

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

## Push transport (for the next board)

`pixelhub_core/push_session.*` implements the device side of §6 (hello,
welcome, config, commands, chunk reassembly and region updates, acks,
heartbeat timeout, close codes, reconnect backoff) and is tested against the
push vectors, but no WebSocket client is linked yet and the e-paper board
does not use it. The planned client is ESP-IDF's `esp_websocket_client`
(Apache-2.0), which the Arduino core 2.0.17 used here already contains
(`headers` and `subprotocol` config fields: the token goes in the upgrade's
`Authorization` header). links2004/arduinoWebSockets (LGPL-2.1) is the
alternative.

The CrowPanel 5.0" LCD (800×480 RGB565, GT911 touch) will need from the
core: a `DisplayDriver` over LovyanGFX's RGB panel whose framebuffer
(PSRAM, byte-swapped RGB565 = protocol RGB565) is the decode target; a 32 KiB
window buffer for deflate into non-full-width regions
(`PayloadDecoder::set_window_buffer`); `present()` for regions (currently the
whole framebuffer is presented); touch-to-gesture recognition producing
`InputEvent`s in native coordinates; brightness on GPIO2; and the WebSocket
transport above. Its 4 MB flash has room for one app slot without OTA.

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
its complete source. Details and the full dependency list:
[firmware/LICENSING.md](../firmware/LICENSING.md).
