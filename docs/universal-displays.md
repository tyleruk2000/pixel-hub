# Universal display support

Status: proposal accepted for implementation · 2026-11-29

PixelHub grows from "a Pi driving one LED matrix" to "one server driving many
displays": a locally wired HUB75 panel, ESP32 screens on the network (e-paper,
LCD, HUB75, later OLED/AMOLED) and browsers. The server stays Python. Apps are
written once.

## Does it fit?

Yes, and mostly by generalising what exists rather than adding a second system.

| Already built | Becomes |
|---|---|
| Render sessions keyed by app + size, shared and reference-counted | Keyed by app + size + **render profile**; one session can feed many devices |
| One "main display" with settings and a scheduler | One of several **display targets**, each with capabilities, settings and an assignment |
| Anonymous read-only `/ws/display` for browsers | Unchanged. Devices get a separate, authenticated device API |
| `DisplayAdapter` for HUB75 and the emulator | Network devices are another adapter: an encoder plus a transport |
| App `state()` separate from pixels | Feeds browser dashboards and high-resolution layouts |
| Provider cache shared by apps | Unchanged: devices never call external APIs or hold credentials |
| Planned "multiple display profiles" (Phase 5) | Replaced by this device model |

### Where the brief is adjusted

- **Rendering profiles are the real work.** Today's apps draw 128×64 bitmap
  screens. An 800×480 LCD or a 792×272 e-paper panel needs different layouts,
  not a stretched matrix. Each app declares the profiles it supports. Where an
  app has no layout for a profile, the server falls back to its matrix screen,
  integer-scaled and centred (thresholded for monochrome) — usable, never
  claimed as native. Native e-paper and colour layouts are then added app by
  app, starting with clock and weather.
- **Thin firmware, no LVGL at first.** Rendering stays on the server, so the
  firmware shows frames and returns touch events. LVGL would duplicate UI on
  the device. It is revisited only if local interaction proves too slow.
- **Large frames need more than "send the framebuffer".** 800×480 RGB565 is
  750 KiB. The protocol carries region updates and optional compression from
  version 1, and the server rate-limits per device.
- **No hardware is available in development.** Firmware is compile-checked and
  the protocol is exercised by a Python virtual device. Every board stays
  "Experimental" in the catalogue until someone reports it working.
- **OTA updates, OLED/AMOLED and further boards come last**, after one board of
  each transport style works.
- **Docker** is offered for the central server on a NAS or home server. It is
  not used for a Pi that drives a panel directly.

## Model

**Capabilities** — what a display is. Advertised by the device (or declared for
local and virtual displays): id, model, firmware version, technology
(`led_matrix`, `eink`, `lcd`, `oled`, `amoled`, `browser`), native size,
orientations, colour class (`rgb`, `gray`, `mono`), pixel formats, maximum
frame rate, minimum refresh interval, touch, brightness control, partial
refresh, battery, deep sleep, compression formats, free memory.

**Display target** — a display PixelHub manages: capabilities + settings
(name, group, orientation, brightness, refresh interval) + assignment (follow
the main schedule, a fixed app, or a playlist) + status (online, sleeping,
offline, last frame, battery, signal).

**Render profile** — how to draw for a class of display: `matrix` (bitmap
fonts, pixel-exact), `eink` (monochrome, large type, static, refresh-aware),
`colour` (high resolution, scalable type), `browser` (native web components
from `state()`). Chosen from capabilities; apps read `ctx.profile` and
`ctx.capabilities` rather than testing for hardware models.

**Output pipeline** — app renders RGB → orientation → pixel-format encoder
(`RGB888`, `RGB565`, `GRAY8`, `MONO1` with threshold or dither) → optional
compression → transport. Encoders are pure functions with golden tests.

## Display protocol (v1, specified in `docs/display-protocol.md`)

Plain HTTP and WebSocket under `/api/device/v1`.

- **Pairing.** A new device registers with its capabilities and receives a
  pairing code, which it shows on its own screen. It appears as *pending* in
  the Devices section until someone enters its code and approves it
  in the management UI. Approval issues a per-device token, revocable at any time. Device tokens
  can fetch that device's frames and config and post its status and input —
  nothing else.
- **Pull** (e-paper, battery): `GET frame` with `If-None-Match`; `304` when
  unchanged; the response tells the device how long to sleep. Status is posted
  in the same wake cycle.
- **Push** (LED, LCD): one WebSocket; binary frames with a fixed header (frame
  id, format, region, compression, length, checksum), heartbeats, latest-frame
  wins under backpressure, per-device frame-rate cap.
- **Input**: touch and button events flow back as small JSON messages and reach
  apps as named actions.
- Byte order, row stride, bit order and orientation are fixed by the spec and
  covered by compatibility tests shared between server and firmware.

## Firmware (`firmware/`, PlatformIO, C++)

One shared core — Wi-Fi provisioning by access point and captive portal,
persistent settings, server discovery by mDNS with manual fallback, pairing,
pull and push clients, backoff, watchdog, power management — and one small
board profile per device for display, touch, backlight and battery. One binary
per board, never a universal image.

First boards, in order: Elecrow CrowPanel 5.79" e-paper (pull), Elecrow
CrowPanel 5" LCD (push + touch), an ESP32-S3 HUB75 controller (push).

## Emulator

The matrix emulator becomes a device emulator with profiles for the reference
hardware, monochrome conversion, refresh-interval and disconnection simulation
and touch input. A Python virtual device speaks the real device protocol and is
what the test suite and CI use.

## Order of work (Beads epics D1–D6)

1. **D1** Capabilities, display targets, per-target scheduling, encoders,
   protocol and pairing, Devices section, virtual device, emulator profiles.
2. **D2** E-paper profile and the CrowPanel 5.79" firmware.
3. **D3** Colour profile, push streaming with region updates, touch, CrowPanel
   5" LCD firmware.
4. **D4** ESP32 HUB75 firmware.
5. **D5** OLED/AMOLED and further boards.
6. **D6** Release binaries, flashing guide, catalogue, diagnostics, signed OTA.

Existing Raspberry Pi, browser and LED matrix behaviour must keep passing its
tests at every step.
