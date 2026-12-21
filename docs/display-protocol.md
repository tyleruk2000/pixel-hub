# PixelHub Display Protocol v1

Status: draft for implementation (D1) · 2026-11-29 · realises
[universal-displays.md](universal-displays.md)

This is how a network display (an ESP32 board, or the Python virtual device)
pairs with a PixelHub server, receives frames, and sends status and input. A
firmware engineer and a server engineer should be able to implement it
independently from this page, the JSON Schemas in
[`protocol/v1/schemas/`](../protocol/v1/schemas/) and the test vectors in
[`protocol/v1/vectors/`](../protocol/v1/vectors/README.md), and interoperate.

The key words MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are used as in RFC
2119. "Default" marks a value the server or firmware may change in a later
release without a protocol version change; every other number is part of v1.

### Changes since the first draft (2026-11-29)

Settled with the first firmware (firmware/PROTOCOL-NOTES.md N1–N13); still v1
because nothing has been released:

- §2 `battery` means "reports battery fields"; the CrowPanel example says `false`.
- §2 `firmware_version` accepts full SemVer (pre-release and build together).
- §3.4 a `pending` answer never extends the pairing deadline; after `410`
  wait 60 s and register again; battery devices pause after 3 expired codes.
- §5.1 which frame headers are required; the ETag length counts its quotes
  (≤ 66); `429` handling for pull devices.
- §5.4 the wake starts with `GET info` and posts input **before** `GET frame`;
  the backoff exponent starts at 0.
- §5.6 sleeping lasts until the offline rule applies.
- §8 tolerant `payload_length` bound; §8.3 direct inflation needs no window.
- §9.1 input is applied before the reply; quick re-poll via
  `X-PixelHub-Next-Poll`; `refresh` forces a full frame.
- §9.2 default gesture mapping.
- §10 command ids are remembered across sleep; `restart` in pull mode.
- §11 `GET info` is checked every wake and is not rate-limited per device.
- §1.5 http-only devices skip `tls=1` servers.
- §5.3, §6.6, §6.8 notes on Next-Poll margin, region boxes and heartbeat.

Contents: [1 Overview](#1-overview) · [2 Capabilities](#2-capabilities) ·
[3 Pairing](#3-pairing) · [4 Config](#4-config) · [5 Pull](#5-pull-model) ·
[6 Push](#6-push-model) · [7 Pixel formats](#7-pixel-formats) ·
[8 Compression](#8-compression) · [9 Input](#9-input-events) ·
[10 Commands](#10-commands) · [11 Discovery](#11-discovery) ·
[12 Limits and errors](#12-limits-validation-and-errors) ·
[13 Security](#13-security-considerations) · [14 Conformance](#14-conformance) ·
[15 Worked examples](#15-worked-examples)

---

## 1. Overview

### 1.1 Goals

- One server drives many displays; devices are thin: they show frames and send
  input. All rendering, scheduling and data fetching stay on the server.
- Works on an ESP32-S3 with Arduino or ESP-IDF libraries that exist today, over
  plain HTTP/1.1 and WebSocket on a home LAN.
- Battery e-paper: one short wake per refresh, no persistent connection.
- LCD and LED: a persistent stream with region updates, compression, and
  backpressure so a slow device never makes the server buffer frames.
- Every byte order, bit order, stride and orientation rule is fixed and tested
  by shared vectors.

### 1.2 Non-goals (v1)

- Firmware updates (OTA): reserved, see §10.3.
- Device-side UI rendering (LVGL screens driven by the server).
- Audio, sensors, multiple displays per device, daisy-chained devices.
- Strong security on an untrusted network without TLS (§13 states the limits).
- Talking to anything but a PixelHub server: devices never call external APIs.

### 1.3 Terminology

| Term | Meaning |
|---|---|
| Device | A network display running PixelHub firmware (or the virtual device) |
| Server | The PixelHub process; base URL e.g. `http://pixelhub.local:8080` |
| Native framebuffer | The device's pixels in the order its panel controller is written, `native_width × native_height`, top-left first (§7.1) |
| Frame | One complete image for a device, identified by a `frame_id` |
| Keyframe | A message carrying a full frame |
| Region update | A message carrying a rectangle of a frame; applies to the previous frame |
| Payload | The encoded pixels of a frame or region before compression |
| Pull / push | Device-initiated HTTP polling / server-initiated WebSocket streaming |
| Device token | The bearer secret a paired device presents (`phd1_…`) |
| Wake cycle | One pull-mode check-in: config, frame, status, sleep (§5.4) |

### 1.4 Versioning and negotiation

- The major version is in every path (`/api/device/v1/…`), in the WebSocket
  subprotocol (`pixelhub.device.v1`), in the binary header (`version = 1`)
  and in discovery (`pv=1`). A server MAY serve several versions side by side
  under `/api/device/v2/…`; each is a separate, complete protocol.
- A device lists the versions it speaks in `capabilities.transport.protocol_versions`
  and SHOULD use the highest one the server also lists in `GET info`
  (§11) or the mDNS `pv` record. A server that does not serve a version answers
  `404` for its paths.
- Within v1, changes are additive only. Receivers MUST ignore unknown JSON
  object members and unknown HTTP headers. Unknown **enum values** are handled
  as stated per field (generally: skip the item, or treat as `other`). Senders
  MUST NOT send values outside this spec's enums to a v1 peer unless the peer
  advertised them.
- Binary messages: a receiver MUST reject a header whose `version` is not 1 and
  MUST accept a `header_len` ≥ 36, skipping bytes it does not understand (room
  for additive fields).

### 1.5 Transport

| Aspect | Rule |
|---|---|
| HTTP | HTTP/1.1. Devices SHOULD use keep-alive within a wake cycle. Servers MUST NOT require HTTP/2 |
| WebSocket | RFC 6455 over the same host and port |
| TLS | Optional. Plain `http`/`ws` is the default on a LAN; a server behind `https`/`wss` (for example a reverse proxy) MUST work unchanged. Devices MAY support plain `http` only; such a device skips discovered servers whose TXT record says `tls=1`. Without TLS anyone on the network path can read tokens and frames (§13) |
| Media types | JSON bodies `application/json; charset=utf-8`; frames `application/octet-stream` |
| Time | All timestamps are RFC 3339 UTC with `Z`. Every server response carries an HTTP `Date` header |
| Base path | `/api/device/v1`. Paths below are relative to it |

Device endpoints are separate from the management API and from the anonymous
browser stream `/ws/display`, which is unchanged and is not part of this
protocol.

| Method and path | Auth | Purpose | § |
|---|---|---|---|
| `GET info` | none | Server identity and versions | 11 |
| `POST register` | none (rate-limited) | Start pairing | 3 |
| `GET pairing/{pairing_id}` | poll secret | Poll pairing; collect the token once | 3 |
| `POST capabilities` | device token | Refresh after cold boot | 3.7 |
| `GET config` | device token | Device settings | 4 |
| `GET frame` | device token | Current frame (pull) | 5 |
| `POST status` | device token | Telemetry | 5 |
| `POST input` | device token | Input events (pull devices) | 9 |
| `POST unpair` | device token | Device forgets itself (factory reset) | 3 |
| `GET ws` (upgrade) | device token | Push stream | 6 |

---

## 2. Capabilities

A device describes itself in a capabilities document, sent in `POST register`
and kept by the server. Schema:
[`capabilities.json`](../protocol/v1/schemas/capabilities.json); examples:
[`capabilities.eink.json`](../protocol/v1/examples/capabilities.eink.json),
[`capabilities.lcd.json`](../protocol/v1/examples/capabilities.lcd.json).

The fields are those listed in universal-displays.md, plus `buttons` and
`transport`, which the protocol needs for input names and negotiation. All
fields are required; use `null`, `false` or `[]` where a feature is absent.

| Field | Type | Unit / values | Limits | Meaning |
|---|---|---|---|---|
| `id` | string | `[A-Za-z0-9._-]` | 1–64 | Device-generated stable id, e.g. `esp32s3-` + factory MAC in hex. Untrusted (§3.6) |
| `model` | string | catalogue id | 1–64 | `hardware/catalogue/<model>.yaml` |
| `firmware_version` | string | SemVer 2.0: `MAJOR.MINOR.PATCH`, optional `-pre-release`, optional `+build` (pattern `^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$`) | ≤ 32 | |
| `technology` | enum | `led_matrix` `eink` `lcd` `oled` `amoled` `browser` | | |
| `native_width`, `native_height` | integer | pixels | 1–4096 | Native framebuffer size (§7.1) |
| `orientations` | integer[] | `0` `90` `180` `270` | 1–4 | Mountings the firmware can draw its *own* screens (pairing, errors) for. Frames always arrive native |
| `colour` | enum | `rgb` `gray` `mono` | | Colour class |
| `pixel_formats` | enum[] | §7 names | 1–16, unique | Formats the device can display, preferred first |
| `max_frame_rate` | number | frames/s | 0–120 | Hardware ceiling. E-paper: e.g. `0.5` |
| `min_refresh_interval_s` | number | seconds | 0–86400 | Shortest sensible time between two displayed frames; also the pull floor (§5.3) |
| `touch` | object or null | | | `{max_points 1–10, gestures: [tap, long_press, swipe]}`; coordinates are native (§9) |
| `buttons` | enum[] | `menu` `back` `up` `down` `left` `right` `confirm` `user1`–`user4` | ≤ 11 | Physical inputs the firmware reports |
| `brightness_control` | boolean | | | Backlight or LED brightness can be set. Binary controls advertise true and map 0 to off, 1–100 to on. |
| `partial_refresh` | boolean | | | E-paper partial refresh, or LCD/LED region blits |
| `battery` | boolean | | | The device measures a battery: its status reports `battery_mv`/`battery_pct`/`charging` with values. A board that can run on a battery but cannot measure it (the CrowPanel 5.79") says `false` and sends those fields as `null` |
| `deep_sleep` | boolean | | | Device sleeps between pull wakes |
| `compression` | enum[] | `none` `rle` `deflate` | 1–8 | Decoders available. `none` MUST be listed |
| `free_memory` | object | bytes | u32 | `{heap_bytes, psram_bytes, largest_block_bytes}` at registration |
| `transport.protocol_versions` | integer[] | | 1–8 | e.g. `[1]` |
| `transport.modes` | enum[] | `pull` `push` | 1–2 | Supported transports, preferred first |
| `transport.max_message_bytes` | integer | bytes | 1024–1048576 | Largest WebSocket message the device accepts (§6.5) |
| `transport.deflate_window_bits` | integer | log2 bytes | 9–15 | Largest deflate window the device can decode (§8.3) |
| `transport.range_requests` | boolean | | | Device may resume frame downloads with `Range` |

Validation: the server MUST reject (`422`, code `bad_capabilities`) a document
that fails the schema, lists no pixel format it can produce, or omits `none`
from `compression`. Unknown enum values inside the arrays are dropped before
validation; an array left empty is an error.

---

## 3. Pairing

### 3.1 Flow

```
device                                  server                         management UI
  | POST register {capabilities} ------->|  creates pending entry
  |<---------- 201 {pairing_id, code,   |
  |       poll_secret, expires_in_s}    |
  | shows code "K7Q-M4R" on its screen  |      Devices page lists "pending"
  | GET pairing/{id}  (poll secret) --->|                                 |
  |<----------- 200 {status: pending}   |<---- user types K7Q-M4R, names device, approves
  | GET pairing/{id} ------------------>|  issues token (stored hashed)
  |<---- 200 {status: approved, token}  |  marks token collected
  | stores token in NVS                 |
  | GET config (Bearer token) --------->|
```

### 3.2 Device states

| State | Entered when | Device shows | Leaves on |
|---|---|---|---|
| `NO_WIFI` | No credentials, or join fails 5 times | Provisioning portal hint (AP name) | Credentials saved |
| `NO_SERVER` | No server URL, or server unreachable | "Searching for PixelHub" / manual URL hint | URL known and `GET info` succeeds |
| `UNPAIRED` | No token in NVS | "Pairing…" | `POST register` succeeds |
| `REGISTERED` | Has `pairing_id` + poll secret (RAM only) | The code, large, plus server name | approved → `PAIRED`; expired/rejected → `UNPAIRED` |
| `PAIRED` | Token in NVS | Frames | token revoked (§3.5) → `UNPAIRED` |

The poll secret is not persisted: a reboot during `REGISTERED` starts again
with a new registration (the old one expires).

### 3.3 `POST register` (unauthenticated)

Request body: `{"capabilities": {…}}`
([schema](../protocol/v1/schemas/register-request.json)), at most 8 KiB.

Response `201`
([schema](../protocol/v1/schemas/register-response.json)):

| Field | Value |
|---|---|
| `pairing_id` | `pr_` + 16–32 base64url characters; opaque |
| `code` | 6 characters from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (no 0/O, 1/I: read off a small screen), shown `XXX-XXX`. 30 bits; it identifies, it is not a secret (§3.6) |
| `poll_secret` | 32 random bytes, base64url without padding (43 characters) |
| `expires_in_s` | Pending lifetime. Default 600 |
| `poll_interval_s` | Default 5 |
| `server_id` | `srv_` + 16 hex; stable per server installation |

The server MUST:

- generate `code`, `pairing_id` and `poll_secret` with a CSPRNG and store only
  a SHA-256 hash of the poll secret;
- keep at most 16 pending entries in total and 4 per source address (defaults);
  beyond that answer `429` code `pending_limit` with `Retry-After`;
- rate-limit `register` to 6 requests per minute per source address (default;
  token bucket); excess → `429` code `rate_limited`;
- never issue a code equal to another pending entry's code;
- never send anything to a pending device except pairing-status responses.

### 3.4 `GET pairing/{pairing_id}`

Header `Authorization: Bearer <poll_secret>`. Polled every `poll_interval_s`
(± 20 % jitter). Responses
([schema](../protocol/v1/schemas/pairing-status.json)):

| Status | Body | Device action |
|---|---|---|
| `200` | `{status: "pending", expires_in_s, poll_interval_s}` | Keep showing the code. The deadline is set by the register response; a later `expires_in_s` may only bring it earlier, never later (servers never extend a registration) |
| `200` | `{status: "approved", token, device_key, name, server_id}` | Store token, `server_id`, base URL in NVS (atomically: write all, then a "paired" flag); go `PAIRED` |
| `401` `bad_secret` | | Treat as expired |
| `403` `pairing_rejected` | | Show "Rejected" for 30 s, then `UNPAIRED` (after the backoff in §6.9) |
| `404` `pairing_expired` | | Register again |
| `410` `already_collected` | | Show "Pairing was collected by another client: remove this device in PixelHub and pair again" (§13.2) for 60 s, then register again (the new code replaces the message) |
| `429` | `Retry-After` | Wait |

A battery device SHOULD stop after 3 registrations in a row expired unapproved:
show "Pairing paused" and sleep until a button press (or at most 6 h), so a
device nobody pairs does not drain its battery.

The token is returned **exactly once**: the response that carries it marks the
entry collected; every later poll gets `410`. The server records the address
that collected it and shows it in the management UI.

Token format: `phd1_` + 43 base64url characters (32 CSPRNG bytes). The prefix
lets secret scanners recognise leaked tokens. The server stores only SHA-256 of
the token (as it does for management sessions). Tokens do not expire; they end on
revocation.

**Approval (management side, normative for the UI).** The user enters
the code shown on the device into the Devices page. The server matches it against pending entries. Selecting a pending row without the
code MUST NOT approve it. The user names the device and may choose to replace
an existing display target (moving its settings and assignment). Approval
requires the normal session and CSRF checks of the management API.

### 3.5 Revocation and unpairing

- Revoking a device in the UI deletes its token hash and closes its WebSocket
  with close code `4001`.
- Any device-token request with an unknown or revoked token gets `401` with
  code `token_revoked` (or `token_unknown`).
- A device MUST erase its token and return to `UNPAIRED` when it receives a
  `401` whose JSON body has one of those two codes, or a WebSocket close `4001`.
  A `401` without a parseable body (proxy, captive portal) counts only after 3
  consecutive occurrences across at least 10 minutes. 5xx, timeouts and network
  errors MUST NOT clear the token.
- `POST unpair` (body `{}`) lets a device being factory-reset delete itself;
  `204`. The device erases its token whatever the result.

### 3.6 Abuse and replay

| Concern | Handling |
|---|---|
| Fake devices flooding pending list | Pending cap, per-address cap, rate limit, 10-minute expiry, 8 KiB body cap |
| Look-alike pending entry (attacker registers "Kitchen display") | Approval requires the code shown on the physical device; names in a pending entry are labelled "reported by device" |
| Guessing a code to hijack an approval | The code is not used by the device to obtain anything; the poll secret is. Approval requires the code and a management session |
| Replaying a pairing poll | Token is delivered once; later polls get `410` |
| Spoofed `id` (`capabilities.id`) | `id` is a display hint and a duplicate warning only. The server keys devices by its own `device_key` and token. A new registration with the `id` of a paired device creates a new pending entry; it never inherits the old pairing |
| Stolen token | Revoke in the UI; the token grants only §9.4's scope |

---

### 3.7 Optional cold-boot capability refresh

After checking the paired server ID with `GET info` (§11), a device MAY
`POST capabilities` before fetching config or opening a new stream.
Send the device bearer token and the same full JSON envelope as registration
([schema](../protocol/v1/schemas/capabilities-update.json),
[example](../protocol/v1/examples/capabilities-update.json)). This lets
a touch probe, firmware update or new decoder take effect without losing
the display's assignments, credentials or app settings. Avoid sending this
on timer or input wakes.

On success the server returns `204` and `X-PixelHub-Config-Version`.
An identical report is a no-op. A change invalidates cached pull frames.
Fetch config again before resuming. A changed config receives a new version.
Old v1 servers may return `404` or `405`. Continue with normal config in
that case. Revocation follows §3.5.

A report must support protocol 1. Invalid documents return `422`.
An active stream blocks a change (`409 device_busy`). An unsupported saved
orientation, format, compression or transport returns `409 config_conflict`.
Correct the setting first. Changing the reported ID, model, technology,
colour class or native dimensions requires pairing again (`409 device_changed`).
The device token identifies the one record that can change. The reported
ID never grants access to another display.

HUB75 geometry, chain length, driver and timing belong to the selected
firmware build. Choose a matching image in the flasher. Wiring changes
that alter the native size require replacement pairing. A server setting
cannot safely change electrical drive parameters.

## 4. Config

PixelHub computes screen-off schedules on the server. A display following
main brightness receives 0 at the start of a zero-brightness night or
schedule interval and the current scheduled value at its end. Push displays
receive config changes immediately. Pull displays pick up the change on
their next wake. A fixed per-display brightness takes precedence.
`sleep.quiet` only changes polling. While disconnected, keep the last
received level until the next successful config update.

`GET config` with `Authorization: Bearer <token>` returns the device settings
the server controls ([schema](../protocol/v1/schemas/config.json),
[example](../protocol/v1/examples/config.eink.json)).

- Response headers: `ETag: "c<config_version>"`. The device sends
  `If-None-Match` with it; unchanged → `304`.
- `config_version` (u32 ≥ 1) increases on every change. Frame, `304` and
  status responses carry `X-PixelHub-Config-Version`; a device whose stored
  version differs fetches config before anything else. Push devices receive
  config as a WebSocket `config` message instead (§6.3).

| Field | Type | Meaning |
|---|---|---|
| `config_version` | u32 | See above |
| `name` | string ≤ 64 | User's name for the display, for the device's own screens |
| `mode` | `pull` / `push` | Transport to use, chosen from `capabilities.transport.modes` |
| `orientation` | 0/90/180/270 | Clockwise rotation of the mounted panel (§7.1). Frames already include it; firmware uses it for its own screens and touch is reported native regardless |
| `brightness` | 0–100 or null | null when `brightness_control` is false |
| `pixel_format` | §7 name | Chosen by the server from `capabilities.pixel_formats` |
| `compression` | `none` / `rle` / `deflate` | The best scheme the server will use; any single frame may still be `none` (§8) |
| `deflate_window_bits` | 9–15 | ≤ `capabilities.transport.deflate_window_bits` |
| `poll_interval_s` | 1–86400 | Pull: the longest sleep between wakes. Default 300 for e-paper |
| `status_interval_s` | 10–86400 | Push: how often to send status (PixelHub: 60). Pull devices send it every wake |
| `max_frame_rate` | number | Server's cap, ≤ the capability. Default `min(capability, 10)` |
| `max_bandwidth_bps` | integer | Server's send cap in bits/s; 0 = none (default) |
| `full_refresh_every` | integer or null | E-paper: partial refreshes between two full ones. Default 20; null for non-e-paper |
| `sleep.policy` | `awake` / `light_sleep` / `deep_sleep` | Between wakes (pull) |
| `sleep.quiet` | object or null | `{start "HH:MM", end "HH:MM", poll_interval_s}` in the server's time zone: a longer interval at night |
| `input.raw_touch` | boolean | Send raw `touch` phases as well as gestures (§9) |
| `time.server_time` | RFC 3339 | Server clock when the config was generated |
| `time.timezone` | IANA name or null | For a device-side clock, if any |
| `time.utc_offset_s` | integer | Current offset of that zone |
| `time.next_offset_change` | RFC 3339 or null | Next DST change, so a sleeping device keeps local time |
| `heartbeat_s` | 5–300 | Push heartbeat (§6.8). Default 20 |
| `commands` | array ≤ 8 | Pending commands for pull devices (§10) |

Devices SHOULD set their clock from `time.server_time` or the HTTP `Date`
header (1 s resolution; good enough for "updated 12:04" labels). SNTP is
optional and not required by the protocol.

---

## 5. Pull model

For e-paper and battery devices. One wake cycle, then sleep.

### 5.1 `GET frame`

Request headers: `Authorization: Bearer <token>`; `If-None-Match: <etag of
the frame on screen>` (omit after boot if nothing valid is shown).

`200` returns the current frame for this device: body = payload compressed as
`X-PixelHub-Compression` says. `304` returns no body. Both carry:

| Header | Value | On 304 |
|---|---|---|
| `ETag` | `"f-<16 hex>"`, opaque to the device: a quoted string of at most 66 characters including the quotes, printable ASCII, no `"` or `\` inside. The device returns it verbatim (`If-None-Match`, `etag_shown`). Server SHOULD use the first 8 bytes of SHA-256 over `format id ‖ width (u16 LE) ‖ height (u16 LE) ‖ uncompressed payload`, so a different compression never changes it | yes |
| `X-PixelHub-Frame-Id` | u32 decimal, 1–4294967295 | yes |
| `X-PixelHub-Next-Poll` | integer seconds until the next wake (§5.3) | yes |
| `X-PixelHub-Config-Version` | u32 | yes |
| `X-PixelHub-Format` | §7 name | |
| `X-PixelHub-Width`, `X-PixelHub-Height` | native pixels | |
| `X-PixelHub-Stride` | bytes per row (§7.2) | |
| `X-PixelHub-Compression` | `none` `rle` `deflate` | |
| `X-PixelHub-Uncompressed-Length` | `stride × height` | |
| `X-PixelHub-CRC32` | 8 lowercase hex digits, CRC-32 of the uncompressed payload (§6.4) | |
| `X-PixelHub-Refresh` | `full` or `partial` (e-paper hint, §5.2) | |
| `X-PixelHub-Rendered-At` | RFC 3339 UTC; for a "last updated" label | yes |
| `Content-Length` | always present; servers MUST NOT use chunked encoding for frames | |

Required on every `200`: `X-PixelHub-Format`, `-Width`, `-Height`, `-Stride`,
`-Compression`, `-Uncompressed-Length`, `-CRC32`, `-Frame-Id` and
`Content-Length`. A device MUST refuse a `200` that lacks any of them or whose
values disagree, and keep its image. The server also sends `ETag`,
`-Next-Poll`, `-Config-Version`, `-Refresh` and `-Rendered-At`, but a device
MUST tolerate their absence: without `ETag` it sends no `If-None-Match` next
time; a missing or invalid `-Next-Poll` means `poll_interval_s`; a missing or
unknown `-Refresh` means the device decides.

`429` (§12.2) on `GET frame`, `GET config`, `POST status` or `POST input` is
not a failed wake: a `Retry-After` of at most 10 s MAY be waited out once
within the wake; a longer one ends the wake, and the device sleeps for
`Retry-After` clamped to `[max(1, min_refresh_interval_s), 86400]`.

The server MUST NOT use HTTP `Content-Encoding` for frames (some ESP32 HTTP
clients would or would not decode it silently); compression is only the
explicit header. Width and height MUST equal the capabilities'
`native_width`/`native_height`; a device MUST reject anything else.

**Partial downloads.** A device that cannot hold the whole response or lost
the connection MAY send `Range: bytes=<n>-` with `If-Range: <etag>`. Servers
MUST support one byte range on `GET frame` (`206` with `Content-Range`); if
the frame has changed they answer `200` with the new frame, per RFC 9110.
Devices that stream straight into a framebuffer or decoder do not need ranges:
HTTP bodies are read as a stream.

### 5.2 E-paper refresh hint

`X-PixelHub-Refresh: full` → the device MUST do a full refresh. `partial` →
the device SHOULD do a partial refresh and MAY do a full one (its own ghosting
counter, low temperature, first frame after boot). The server sends `full`
on the first frame after pairing, every `full_refresh_every` frames, when more
than half the pixels changed, and on a `refresh` input action.

### 5.3 Next poll

`X-PixelHub-Next-Poll` is the server's wish: the seconds until the frame is
next expected to change (for a clock, the next minute boundary; for weather,
the next provider refresh), clamped to
`[max(1, capabilities.min_refresh_interval_s), poll_interval_s]`, using the
quiet-hours interval at night. A server MAY add a small margin (PixelHub adds
1 s) so the device wakes just after the new frame was rendered, not just before. The device clamps again to
`[max(1, min_refresh_interval_s), 86400]` and uses `poll_interval_s` if the
header is missing or invalid.

### 5.4 Wake cycle

1. Wake (timer, button or power-on). Join Wi-Fi (fast reconnect with stored
   BSSID/channel where the SDK allows).
2. `GET info` (unauthenticated): the same `server_id` as at pairing, else
   send nothing with the token (§11).
3. If `config_version` is unknown, or the last response said it changed:
   `GET config` (with `If-None-Match`).
4. Execute any `commands` in the config (§10).
5. Pending button presses since the last wake: `POST input` (§9). Before the
   frame, so the press shows in this wake.
6. `GET frame` with `If-None-Match`. On `200`: verify headers, length and
   CRC, display.
7. `POST status` (§5.5) with `frame_id_shown`, `etag_shown`, `commands_done`.
8. Sleep for Next-Poll seconds (from step 6).

Failure handling within a wake: retry a failed request at most twice (2 s, 4 s,
± 20 % jitter). If the cycle still fails, keep the current image and sleep
`min(poll_interval_s, 60 s × 2^k)` where k is the number of consecutive failed
wakes *before* this one (the first failure sleeps 60 s, then 120 s, 240 s …;
k capped at 6), then try again. Failing to join Wi-Fi counts as a failed wake.
A device MUST NOT stay awake retrying.

### 5.5 `POST status`

Body ([schema](../protocol/v1/schemas/status.json)) ≤ 4 KiB; response `204`
with `X-PixelHub-Config-Version`. Required: `firmware_version`, `uptime_s`,
`wake_reason`, `free_heap_bytes`. A reference client without a measurable
MCU heap sends `null` for `free_heap_bytes`. Never invent a signal strength
or battery level. Optional and nullable: `frame_id_shown`,
`etag_shown`, `boot_count`, `rssi_dbm` (−127…0), `battery_mv` (0–20000),
`battery_pct` (0–100), `charging`, `min_free_heap_bytes`, `free_psram_bytes`,
`commands_done` (≤ 8 `{id, result}`), `errors` (≤ 8 entries of `{uptime_s,
code [a-z0-9_]≤32, message ≤120}`, oldest dropped first). `wake_reason`:
`power_on` `timer` `button` `touch` `reset` `watchdog` `brownout` `panic` `ota`
`other` (unknown values → `other`). Battery fields are null when the hardware
cannot measure them (for example the CrowPanel 5.79" has no battery ADC).

### 5.6 Online, sleeping, offline (server side)

For each device the server keeps `last_contact` (any authenticated request or
WebSocket message) and, for pull devices, `expected_next = last frame
response time + Next-Poll sent`. With `grace = max(30 s, 10 % of the
interval)` (default):

| Status | Push device | Pull device |
|---|---|---|
| `online` | WebSocket open (or closed less than 60 s ago) | Contact in the last 60 s |
| `sleeping` | — | Otherwise, until it counts as offline (a late wake is still `sleeping`) |
| `offline` | No WebSocket for > 60 s | Missed 3 check-ins: `now > expected_next + 2 × interval + grace` |

`offline` raises a `display.disconnected` event once; recovery raises
`display.connected`.

---

## 6. Push model

For LCD, LED and other mains-powered displays.

### 6.1 Handshake

```
GET /api/device/v1/ws HTTP/1.1
Host: pixelhub.local:8080
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Version: 13
Sec-WebSocket-Key: …
Sec-WebSocket-Protocol: pixelhub.device.v1
Authorization: Bearer phd1_…
```

- The token MUST be sent in the `Authorization` header of the upgrade
  request. Both ESP32 client libraries in common use can do this:
  ESP-IDF `esp_websocket_client` (config field `headers`, or
  `esp_websocket_client_append_header`) and links2004 `arduinoWebSockets`
  (`setAuthorization(const char*)` sends the string verbatim after
  `Authorization: `; `setExtraHeaders`). So v1 defines **no** first-message
  authentication fallback.
- Tokens MUST NOT be accepted in query strings: URLs end up in access logs
  (uvicorn logs the request line), proxy logs and error reports, and stay valid
  until revoked.
- The server MUST select subprotocol `pixelhub.device.v1`; a request that
  does not offer it is refused (`400`, code `bad_subprotocol`).
- Bad or revoked token: the server SHOULD refuse the upgrade with an HTTP `401`
  JSON body (ASGI WebSocket denial response); where the stack can only refuse
  with `403`, it MAY. Because client libraries often report only "handshake
  failed", a device whose handshake fails with any 4xx MUST call `GET config`
  once to learn the real status before backing off (§3.5). If the library
  cannot distinguish HTTP statuses, make that single check after each failed
  upgrade, still observing the connection backoff in §6.9 and `Retry-After`.
- Device endpoints ignore cookies and do not check `Origin` (arduinoWebSockets
  sends `Origin: file://` by default). Browsers cannot attach an
  `Authorization` header to a WebSocket, so a web page cannot open this
  socket with a device's token.
- One socket per device: a new authenticated connection closes the older one
  with `4003`.

### 6.2 Session start

1. Device → text `hello` ([schema](../protocol/v1/schemas/ws-hello.json)):
   `protocol 1`, `firmware_version`, `last_frame_id` (or null),
   `config_version` (or null), `credits` (1–4, frames it can hold unacknowledged;
   1 unless it has a back buffer), `max_message_bytes` (≤ the capability).
   Within 10 s of the upgrade, else close `4000`.
2. Server → text `welcome` ([schema](../protocol/v1/schemas/ws-welcome.json)):
   effective `credits` and `max_message_bytes` (the minimum of both sides),
   `heartbeat_s`, `ack_timeout_s`, `server_id`, `session_id`.
3. Server → text `config` (§4) if the device's `config_version` differs.
4. Server → a keyframe, always, even if `last_frame_id` is current: the server
   cannot know what survived a reconnect. `last_frame_id` is diagnostics only.

### 6.3 Messages

Text messages are UTF-8 JSON objects with a `type`. Binary messages are frame
chunks (§6.4). A receiver MUST ignore text messages with an unknown `type`.

| `type` | Direction | Body | Schema |
|---|---|---|---|
| `hello` | D→S | §6.2 | ws-hello |
| `welcome` | S→D | §6.2 | ws-welcome |
| `config` | S→D | `{config: <config document>}`; on connect and on change | ws-config |
| `ack` | D→S | `{frame_id, result: shown/skipped/error, error?}` | ws-ack |
| `input` | D→S | `{events: […]}` (§9) | ws-input |
| `status` | D→S | `{status: <status document>}` every `status_interval_s` | ws-status |
| `command` | S→D | `{id, command, …params}` (§10) | ws-command |
| `command_result` | D→S | `{id, result: ok/unsupported/error, detail?}` | ws-command-result |
| `error` | S→D | `{code, detail}`, sent just before a protocol close | ws-error |

Push v1 does not transmit a render timestamp. A device MAY show the time
when it last displayed a complete, verified frame using its synchronized
clock. Label it as display time. If the clock is unknown show `--`.
Only pull responses supply the server's actual render time.

### 6.4 Binary frame header

Every binary message is a 36-byte header (all integers little-endian, no
padding) followed by data.

| Offset | Size | Field | Rules |
|---:|---:|---|---|
| 0 | 4 | `magic` | ASCII `PXHF` (`50 58 48 46`) |
| 4 | 1 | `version` | `1` |
| 5 | 1 | `header_len` | `36` in v1; receivers accept ≥ 36 and skip the extra |
| 6 | 1 | `type` | `1` keyframe, `2` region update; others → error `bad_header` |
| 7 | 1 | `flags` | bit 0 `FIRST` chunk, bit 1 `LAST` chunk, bit 2 `FULL_REFRESH` (e-paper hint, §5.2); bits 3–7 MUST be 0 |
| 8 | 1 | `format` | §7 id |
| 9 | 1 | `compression` | `0` none, `1` rle, `2` deflate |
| 10 | 2 | `reserved` | MUST be 0 |
| 12 | 4 | `frame_id` | u32 ≥ 1; increases by 1 per frame per device, wrapping 4294967295 → 1 |
| 16 | 2 | `x` | Region left, native pixels |
| 18 | 2 | `y` | Region top |
| 20 | 2 | `w` | Region width ≥ 1 |
| 22 | 2 | `h` | Region height ≥ 1 |
| 24 | 4 | `payload_length` | Bytes of compressed payload in the whole frame/region (all chunks) |
| 28 | 4 | `chunk_offset` | Offset of this message's data within that compressed payload |
| 32 | 4 | `crc32` | CRC-32 of the **uncompressed** region payload |
| 36 | n | data | `n = message length − header_len` bytes of compressed payload |

CRC-32 is the IEEE 802.3 / zlib CRC (reflected polynomial `0xEDB88320`,
initial value and final XOR `0xFFFFFFFF`); check value: CRC-32 of ASCII
`123456789` is `0xCBF43926`.

A keyframe has `x = y = 0`, `w = native_width`, `h = native_height`. A region
update replaces the rectangle in the device's current frame; its payload is
the rectangle alone with its own stride (§7.2). Regions MUST lie inside the
native framebuffer. For formats under 8 bits per pixel, `x` MUST be a multiple
of `8 / bits_per_pixel` and `w` MUST be too unless `x + w = native_width`, so
every region row starts and ends on a framebuffer byte boundary (GxEPD2's
`writeImage` has the same rule for MONO1). The frame produced by a region
update gets its own `frame_id`.

### 6.5 Chunking

- Every WebSocket message, text or binary, MUST be ≤ the effective
  `max_message_bytes`. The server MUST NOT use WebSocket-level fragmentation
  (continuation frames) for device messages; it splits frames into chunk
  messages instead. Reason: arduinoWebSockets buffers each WebSocket frame
  whole and disconnects (`1009`) above `WEBSOCKETS_MAX_DATA_SIZE` (default 15
  KiB); `esp_websocket_client` delivers large payloads in `buffer_size` pieces
  but still per WebSocket frame. Small, self-describing chunks work with both.
- Recommended `max_message_bytes`: 15360 for arduinoWebSockets defaults, up to
  65536 where the client allows. Minimum 1024.
- Chunks of one frame are sent in order, contiguous (`chunk_offset` of chunk k
  = sum of data lengths before it), with the same header fields except
  `flags` and `chunk_offset`. `FIRST` is set only on the first, `LAST` only on
  the last (a single-chunk frame has both). Chunks of different frames are
  never interleaved, and a started frame is always finished unless the socket
  closes.
- Example: 800×480 RGB565 uncompressed is 768,000 bytes; at
  `max_message_bytes = 15360` each chunk carries 15,324 bytes, so 51 messages
  (50 × 15,324 + 1 × 1,800).
- A device can decode each chunk as it arrives: with `none` it copies data to
  `framebuffer + row offset`; with `rle` or `deflate` it feeds a streaming
  decoder whose output goes to the framebuffer. It never needs the whole
  message set in memory. Devices without a spare buffer MAY tear while a frame
  streams in; devices with `credits ≥ 2` SHOULD decode into a back buffer.
- Receiver checks: a chunk whose header disagrees with the first chunk, a gap
  or overlap in `chunk_offset`, data beyond `payload_length`, or decoded output
  longer than `stride × h` → discard the frame, ack `error`/`bad_header` or
  `decode_error`. After `LAST`: total decoded length MUST equal `stride × h`
  and the CRC MUST match, else ack `error`/`crc_mismatch` and keep the
  previous image (for a region: the framebuffer is now suspect; the server
  answers any error ack with a keyframe).

### 6.6 Backpressure, latest wins

Credit-based, per device:

- The window starts at the effective `credits` (default 1). Sending a frame
  (all its chunks) costs one credit; each `ack` returns one. The server MUST
  NOT start a frame with zero credits.
- The device acks after the frame is displayed (`shown`), or discarded
  (`skipped`, e.g. superseded in a back buffer; `error` with a reason).
- While no credit is available, the server keeps **only the newest** pending
  render for the device ("latest wins"): older pending frames are dropped,
  never queued. Region updates are coalesced: the server keeps the union
  bounding box of all regions changed since the last frame it sent and, when a
  credit opens, sends one region update covering that box from the newest
  render, or a keyframe if the box exceeds 50 % of the screen (default) or the
  format or compression changed. (Equivalently, and tighter, a server MAY take
  the bounding box of the difference between the newest render and the last
  frame it sent: that is exactly what the device's framebuffer lacks. PixelHub
  does this.)
- Frame-rate cap: frames start at most every `1 / min(capabilities.max_frame_rate,
  config.max_frame_rate)` seconds. Bandwidth cap: if `max_bandwidth_bps > 0` the
  server paces bytes with a token bucket of one second's worth.
- If no ack arrives within `ack_timeout_s` (default 15) after the `LAST`
  chunk, the server sends `error` `ack_timeout` and closes with `4002`.
- E-paper in push mode: `max_frame_rate` and `min_refresh_interval_s` already
  throttle; the device acks only after the refresh ends.

### 6.7 Close codes

| Code | Sender | Meaning | Device action |
|---|---|---|---|
| 1000 | either | Normal | Reconnect with backoff |
| 1001 | server | Server shutting down / restarting | Reconnect, first delay U(1 s, 5 s) |
| 1009 | either | Message too big | Fix configuration; reconnect with backoff |
| 4000 | server | Protocol error (bad hello, malformed JSON, bad header from device) | Reconnect with backoff |
| 4001 | server | Token revoked | Erase token, `UNPAIRED` |
| 4002 | server | Ack timeout | Reconnect (gets a keyframe) |
| 4003 | server | Replaced by a newer connection with the same token | Wait ≥ 60 s before reconnecting |
| 4004 | server | Mode changed to pull | Switch to pull |

### 6.8 Heartbeat

- The server sends a WebSocket ping every `heartbeat_s` (default 20 s; a server
  whose WebSocket layer pings at one fixed interval for every connection
  reports that interval as `heartbeat_s`, as PixelHub does). The
  device MUST answer with pong (both libraries do this automatically). The
  server closes the socket if no pong or other message arrives within
  `heartbeat_s` after a ping.
- The device MUST treat 3 × `heartbeat_s` (default 60 s) without any message
  from the server as a dead connection: close and reconnect.
- Devices MAY send their own pings (`esp_websocket_client` does by default,
  `ping_interval_sec` 10 s); the server answers them.

### 6.9 Reconnect

Delay before attempt n (n = consecutive failures, from 0):
`min(60 s, 1 s × 2ⁿ) × U(0.5, 1.0)` (exponential backoff, "equal jitter").
n resets after 60 s of a healthy connection. Examples: 0.5–1 s, 1–2 s, 2–4 s,
… capped at 30–60 s. After 1001 the first delay is U(1, 5) s so a restarted
server is not hit by every device at once. On reconnect the session restarts
at §6.2 and the server sends a keyframe.

---

## 7. Pixel formats

### 7.1 Orientation and the native framebuffer

- Pixels are row-major, top-left first: offset 0 is pixel (0, 0); x grows to
  the right, y downward.
- **Native** means the order in which the firmware writes the panel controller
  at rotation 0 in its display library, with `native_width` pixels per row.
  The catalogue entry fixes it per board (CrowPanel 5.79": 792 wide × 272 high
  as `GxEPD2_579_GDEY0579T93` addresses it; CrowPanel 5.0": 800 × 480).
- The server renders upright at the logical size (native size, swapped for
  90/270) and turns the image into native orientation before encoding, exactly
  as the existing `to_panel`: a panel mounted `orientation` degrees clockwise
  receives the upright image rotated `orientation` degrees anticlockwise.
  Firmware never rotates frames.
- Touch coordinates are reported native; the server maps them to upright
  `(xu, yu)` from native `(xn, yn)` with native size `W × H`:
  0°: `(xn, yn)`; 90°: `(H−1−yn, xn)`; 180°: `(W−1−xn, H−1−yn)`;
  270°: `(yn, W−1−xn)`.

### 7.2 Formats

`stride = ceil(width × bits_per_pixel / 8)` bytes per row, rows packed with no
gap; payload length = `stride × height`. Padding bits at the end of a row MUST
be 0 and receivers MUST ignore them.

| Id | Name | bpp | Layout |
|---:|---|---:|---|
| 1 | `RGB888` | 24 | 3 bytes per pixel: R, G, B. Same as `/ws/display` |
| 2 | `RGB565` | 16 | 2 bytes per pixel, **big-endian**: `value = R5 << 11 \| G6 << 5 \| B5`; byte 0 = `RRRRRGGG`, byte 1 = `GGGBBBBB` |
| 3 | `GRAY8` | 8 | 1 byte per pixel, 0 = black, 255 = white |
| 4 | `GRAY4` | 4 | 2 pixels per byte, first pixel in the high nibble; 0 = black, 15 = white |
| 5 | `GRAY2` | 2 | 4 pixels per byte, first pixel in bits 7–6; 0 = black, 3 = white |
| 6 | `MONO1` | 1 | 8 pixels per byte, first pixel in bit 7 (MSB first); **1 = white, 0 = black** |
| 0x40–0x4F | reserved | | Multi-colour e-paper (black/white/red, black/white/yellow, 4-colour, 6-colour). Not specified in v1 |
| 0, others | invalid | | Receivers MUST reject |

Why these choices:

- **RGB565 big-endian.** LovyanGFX's ESP32-S3 RGB-parallel driver (used by
  Elecrow's own CrowPanel 5.0" examples) keeps its framebuffer as `swap565_t`
  (high byte first in memory) and remaps the data pins to match
  (`Bus_RGB.inl`, `rgb565sig_tbl`), and SPI/QSPI LCD and AMOLED controllers
  receive the high byte first on the wire. Both can take protocol RGB565 with a
  plain copy or DMA. Consumers that want native little-endian `uint16_t`
  (ESP-IDF `esp_lcd` RGB framebuffers, the HUB75 DMA library's `color565`
  API, LVGL without `RGB565_SWAPPED`) swap bytes per pixel; the HUB75 library
  converts each pixel into bitplanes anyway, so the swap is free there.
- **MONO1 1 = white, MSB first.** GxEPD2's buffer sets bit `7 − x % 8` of byte
  `x / 8 + y × w / 8` for white (`GxEPD2_BW.h`, `drawPixel`), and the SSD1683
  RAM uses 1 for white; Elecrow's driver also defines `WHITE 0xFF`. A MONO1
  row is the panel's RAM row: no conversion.
- **GRAY4/GRAY2** follow MONO1's MSB-first packing for consistency (for 16-level
  panels such as the M5Paper's IT8951; unverified against that controller).

### 7.3 Reference conversion (used by the vectors)

How the server turns RGB into a format (thresholds, dithering, gamma) is its
choice; only the wire meaning above is normative. The test vectors use:

- RGB565: truncation, `R5 = R >> 3`, `G6 = G >> 2`, `B5 = B >> 3` (as LovyanGFX
  and Adafruit GFX `color565`). Devices expanding to 8 bits SHOULD replicate
  high bits: `R = R5 << 3 | R5 >> 2`.
- Grey: BT.601 luma `(19595 R + 38470 G + 7471 B + 32768) >> 16`, which is
  exactly Pillow's `convert("L")`.
- GRAY4 = grey >> 4; GRAY2 = grey >> 6; MONO1 = 1 where grey ≥ 128.

---

## 8. Compression

The server picks the scheme per frame from those both sides support,
announced in config and recorded in each frame's header. It MUST send `none`
when a compressed payload would not be smaller, so a receiver MAY reject any
`payload_length` ≥ the uncompressed length when `compression ≠ none`. A more
tolerant receiver MAY accept up to `uncompressed + uncompressed / 8 + 64` bytes,
which bounds its work and covers PackBits' worst case. Some payload vectors
(`13x5.rgb888.rle`, `13x5.rgb565.rle`) are larger than their raw payload on
purpose: they are decoder tests, not frames a server would send.

### 8.1 `none` (id 0)

The payload as defined in §7.

### 8.2 `rle` (id 1): PackBits over pixels

A tiny fallback for devices without an inflater. PackBits (Apple TN1023) where
the unit is an **element**: one pixel for `RGB888` (3 bytes) and `RGB565`
(2 bytes), one byte for `GRAY8`, `GRAY4`, `GRAY2` and `MONO1` (packed rows,
padding included). Byte-wise PackBits would not compress RGB565 at all: a
flat colour alternates two different bytes.

Packets, each starting with a header byte `n`:

| `n` | Meaning |
|---|---|
| 0–127 | Literal: the next `n + 1` elements are copied |
| 129–255 | Repeat: the next one element, `257 − n` times (2–128) |
| 128 | No-op; encoders MUST NOT emit it, decoders MUST skip it |

Runs may cross row boundaries. A decoder MUST stop with an error if a packet
would write past `stride × h` or reads past the input. Reference encoder (used
for the vectors, not normative): runs of ≥ 2 equal elements become repeats,
everything else literals of ≤ 128.

### 8.3 `deflate` (id 2): zlib stream

A zlib stream (RFC 1950 wrapper around RFC 1951 deflate) of the whole
payload, split across chunks as any other payload.

- `CINFO` (window) MUST be ≤ `config.deflate_window_bits − 8`. Encoders MUST
  not reference data further back than `2^deflate_window_bits` bytes.
- Decoders SHOULD verify the Adler-32 trailer; the header CRC-32 is the
  authoritative check.
- ESP32 and ESP32-S3 have miniz's `tinfl_decompress` in ROM (ESP-IDF
  `components/esp_rom/include/miniz.h`; addresses in `esp32.rom.ld` and
  `esp32s3.rom.ld`), so inflating costs no flash. With
  `TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF` and the framebuffer (or region
  buffer) as output, no extra dictionary is needed; a decoder that streams
  into a smaller ring buffer needs `2^window_bits` bytes (32 KiB at 15) plus
  the `tinfl_decompressor` state (about 11 KB in miniz's default
  configuration; check `sizeof` on target).
- The window only matters to a decoder that keeps its own dictionary. A device
  that inflates straight into a buffer holding the whole frame or region needs
  none and MAY declare 15 whatever its RAM.
- Devices with less RAM declare `deflate_window_bits` 9–14; the server then
  compresses with that window (`zlib.compressobj(wbits=…)`).
- heatshrink was considered: smaller state, but no ROM copy, a non-standard
  format, and worse ratios than deflate for these images; not in v1.

### 8.4 Sizes for the reference displays

Uncompressed sizes are exact. Compressed sizes are illustrative, measured on a
synthetic dashboard (large clock, two lines of text, one outline box; Pillow
default font) on 2026-11-29 with the vector generator's PackBits and Python's
zlib at level 6. Real content will differ; gradients and photos compress far
less.

| Display | Format | none | rle | deflate |
|---|---|---:|---:|---:|
| CrowPanel 5.0" 800×480 | RGB565 | 768,000 | 43,847 | 18,798 |
| CrowPanel 5.79" 792×272 | MONO1 (stride 99) | 26,928 | 5,325 | 1,872 |
| HUB75 128×64 | RGB565 | 16,384 | 4,528 | 2,145 |
| HUB75 128×64 | RGB888 | 24,576 | 6,502 | 3,141 |

---

## 9. Input events

### 9.1 Transport

Push devices send `{"type":"input","events":[…]}` on the WebSocket; pull
devices `POST input` with `{"events":[…]}` (`204`). Schema:
[`input.json`](../protocol/v1/schemas/input.json). 1–32 events per message,
≤ 4 KiB. `t_ms` is the device uptime in milliseconds when the event happened
(u32, wraps). For a tap, swipe or long press use the initial touch-down
time, even when the gesture is recognized later. Raw touch events use their
individual sample times. The server uses this for ordering and duration only.

The server applies input before it answers, and MAY wait briefly for the app
to render its effect (PixelHub waits up to 1 s), so a pull device that posts
input before `GET frame` (§5.4) shows the result in the same wake. When input
is expected to change the frame, the `204` carries `X-PixelHub-Next-Poll`
(the shortest sleep the device allows); a device that posts input after its
frame SHOULD honour it, clamped as §5.3. If the next frame response still
shows the old frame, its `X-PixelHub-Next-Poll` is that shortest sleep too. A
`refresh` action makes the next `GET frame` answer `200` with
`X-PixelHub-Refresh: full` even if the device already shows the frame.

### 9.2 Events

| `kind` | Fields | Notes |
|---|---|---|
| `tap` | `x, y` | Recognised by the device (≤ 300 ms, ≤ 16 px movement: defaults) |
| `long_press` | `x, y` | ≥ 600 ms held (default) |
| `swipe` | `direction` (`left` `right` `up` `down`, native axes), `x, y` (start), `x_end, y_end` | ≥ 48 px travel (default) |
| `touch` | `phase` (`down` `move` `up`), `id` (0–9), `x, y` | Only when `config.input.raw_touch` is true; `move` at most 30 per second per contact (coalesce to the latest position) |
| `button` | `button` (§2 names), `action` (`press` `long_press` `release`) | Debounced by the device |
| `action` | `name` (`next` `previous` `select` `back` `home` `refresh`) | A named action the firmware maps itself (e.g. rotary dial) |

All coordinates are native framebuffer pixels (§7.1), `0 ≤ x < native_width`.
The server converts them to upright coordinates and to app actions. Default
mapping: `tap` → `select` (with its position), `long_press` → `back`, a swipe
whose upright travel is mostly horizontal → `next` (towards the left) or
`previous` (towards the right); vertical swipes have no action in v1. Buttons
(on `press`): `up` and `left` → `previous`, `down` and `right` → `next`,
`confirm` → `select`, `back` → `back`, `menu` → `home`. A display that steps
through a playlist moves along on `next`/`previous` itself; other actions go
to the app.

### 9.3 Rate limits

At most 10 input messages and 50 events per second per device (token bucket,
burst 2 s). Excess events are dropped server-side (`429` for HTTP); the socket
is not closed. Pull devices batch presses made while asleep into one message
on the next wake (oldest dropped beyond 32).

### 9.4 What a device token can do

Allowed: `POST capabilities`, `GET config`, `GET frame`, `POST status`, `POST input`,
`POST unpair`, `GET ws` — for its own device only. Input reaches apps only as
the named actions above, and the server MAY ignore input from a device (a
per-device setting).

Not allowed: any `/api/…` management endpoint, `/ws/events`, other devices'
frames or settings, app `state()`, choosing apps or changing settings
directly, secrets or provider data, backups, pairing approval. The server MUST
reject device tokens anywhere outside `/api/device/v1` (`401`) and MUST NOT
accept session cookies on `/api/device/v1`.

---

## 10. Commands

### 10.1 Delivery

Push: `{"type":"command","id":"c13","command":"set_brightness","value":40}`;
the device answers `command_result`. Pull: the same objects (without `type`)
appear in `config.commands`; the device runs them during the wake and reports
`commands_done` in the next status. Commands are idempotent per `id`: a device
remembers the ids it has run (at least the last 8, across deep sleep) and
never runs one twice. The server drops a command once it gets a result, or
after 24 h (default); dropping one from a pull device's list changes its config
(a new `config_version`). `id` is `[A-Za-z0-9_-]{1,32}`.

### 10.2 v1 commands

| `command` | Parameters | Device behaviour |
|---|---|---|
| `set_brightness` | `value` 0–100 | Apply now; also update the stored brightness until the next config |
| `restart` | — | Push: send `command_result` `ok`, close the socket normally, restart. Pull: finish the wake, report `ok` in that wake's `POST status`, then restart |
| `identify` | `duration_s` 1–600, `pattern` `flash` or `test_pattern` | Flash the backlight/LEDs, or draw a local test pattern with the device name, then restore the current frame. E-paper: draw once (no flashing) |
| `refetch_config` | — | `GET config` now |
| `ota` | reserved | MUST answer `unsupported`. Servers MUST NOT send it in v1 |

Unknown `command` → `unsupported`.

### 10.3 OTA (not in v1)

Requirements for a later version: the command only carries a reference; the
image is fetched over the authenticated device API; the image is signed with
a project key the firmware holds (ESP-IDF secure-boot v2 or app-level
signature check), not merely checksummed; it is written to the inactive OTA
slot, booted in pending-verify state, and rolled back automatically unless the
new firmware reaches the server and marks itself valid; downgrades are refused
unless explicitly allowed; the user starts updates in the UI. Boards with 4 MB
flash (CrowPanel 5.0") need a two-slot partition layout sized for it.

---

## 11. Discovery

- The server advertises DNS-SD over mDNS: service type `_pixelhub._tcp`,
  instance name `PixelHub on <hostname>`, its HTTP port, TXT records:

| Key | Example | Meaning |
|---|---|---|
| `txtvers` | `1` | TXT format version |
| `pv` | `1` | Device protocol versions served, comma-separated |
| `path` | `/api/device/v1` | Base path of the highest `pv` |
| `id` | `srv_8f3a2c71d94b4e06` | `server_id` |
| `tls` | `0` | `1` if the advertised port speaks TLS |

- `_pixelhub` is not registered with IANA (RFC 6335 allows unregistered names;
  ≤ 15 characters).
- `GET info` (public, [schema](../protocol/v1/schemas/info.json)) returns
  `server_id`, `name`, `version`, `protocol_versions`, `time`, `pairing_open`;
  devices call it to confirm a discovered or typed URL is a PixelHub server.
- Fallback: the device's provisioning portal accepts a base URL typed by the
  user (`http://host:port`). Firmware SHOULD offer the discovered servers as a
  list and the manual field always.
- mDNS works only within one multicast domain: not across VLANs or routed
  subnets, and not from a Docker container on a bridge network (use host
  networking, or the manual URL).
- Discovery confers no trust. A device MUST still pair (§3), and once paired
  MUST connect only to the stored base URL; if `GET info` there reports a
  different `server_id`, it MUST NOT send its token and SHOULD show "Server
  changed" (this detects a reinstalled server, not an active attacker: §13).
  A pull device checks at the start of every wake, a push device before every
  connection. Servers MUST NOT rate-limit `GET info` below one request per
  `min_refresh_interval_s` per address (PixelHub does not limit it).

---

## 12. Limits, validation and errors

### 12.1 Limits

| Item | Limit |
|---|---|
| HTTP request line + headers | 8 KiB |
| `POST register` and `POST capabilities` bodies | 8 KiB |
| `POST status`, `POST input` bodies | 4 KiB |
| Config document | 16 KiB |
| WebSocket text message, device → server | 4 KiB |
| WebSocket text message, server → device | min(16 KiB, `max_message_bytes`) |
| WebSocket binary message | ≤ effective `max_message_bytes` (1024 – 1048576) |
| Native size | 4096 × 4096; payload ≤ `stride × h` |
| JSON nesting depth | 8 |
| Strings | Lengths as in the schemas; U+0000–U+001F are rejected |
| Hello timeout | 10 s after upgrade |
| HTTP request timeout (server reading a request) | 15 s |
| Device HTTP timeouts (defaults) | connect 5 s, response 15 s, frame body 60 s |

### 12.2 Rate limits (per device token unless noted; defaults)

| Endpoint | Limit | Excess |
|---|---|---|
| `info` | none per device (servers MAY limit per address, §11) | `429` |
| `register` | 6/min per address; 16 pending total, 4 per address | `429` |
| `pairing/{id}` | 1 per `poll_interval_s` − 1 s | `429` |
| `capabilities` | 6/min | `429` |
| `config` | 12/min | `429` |
| `frame` | 60/min | `429` |
| `status` | 6/min | `429` |
| `input` | §9.3 | dropped / `429` |
| WebSocket connections | 6/min | upgrade refused `429` |

`429` carries `Retry-After` (seconds) and `retry_after_s` in the body.

### 12.3 Error model

Every non-2xx, non-304 response has a JSON body
([schema](../protocol/v1/schemas/error.json)): `{"detail": "human text ≤ 200",
"code": "machine_code", "retry_after_s"?}`. This extends the management API's
`{"detail": …}` with a stable `code`; devices act on `code`, never on
`detail`.

| Status | Codes |
|---|---|
| 400 | `bad_request`, `bad_json`, `bad_subprotocol` |
| 401 | `token_unknown`, `token_revoked`, `bad_secret`, `auth_required` |
| 403 | `pairing_rejected` |
| 404 | `pairing_expired`, `not_found` |
| 409 | `wrong_mode`: `GET ws` while the device's config mode is `pull` (`GET frame` is always answered, so a push device can fall back) |
| 410 | `already_collected` |
| 413 | `too_large` |
| 415 | `unsupported_media_type` |
| 422 | `bad_capabilities`, `bad_status`, `bad_input` |
| 429 | `rate_limited`, `pending_limit` |
| 503 | `unavailable` (server starting or shutting down) |

### 12.4 Malformed input

- Servers MUST validate every JSON body against the schema and the limits,
  answer the error above, and never let a device input crash a render session
  or another device's connection. A WebSocket protocol error closes with
  `4000` after an `error` message.
- Devices MUST treat everything from the network as untrusted: check header
  magic, version, `header_len`, type, format, compression, region bounds,
  chunk continuity, decoded length and CRC before showing a frame; bound every
  allocation by the limits above (never by a length field alone); stop
  decompression at `stride × h`; on any failure keep the current image, ack
  `error`, and carry on. JSON larger than the limit is discarded unread.

---

## 13. Security considerations

### 13.1 Threat model

Use a trusted LAN. Anyone who can reach the management API can start a
session without a password, manage displays, approve pairings with a valid
code and change integration settings. Isolate guests and untrusted devices
from the server. Protect the data directory, service credentials, device
tokens and displayed content.

| Access | Exposure |
|---|---|
| Passive observer of plain HTTP | Can read device tokens, poll secrets and frames. Provider credentials are never sent to display devices. Use HTTPS for confidential management traffic. |
| Active LAN client | Can request a management session independently of pairing. Can also impersonate devices with stolen tokens, race pairing polls, spoof discovery or forge responses. A device token alone grants only the scope in §9.4. |
| Off-LAN | Keep both the device and management APIs off the public internet. |

### 13.2 Plain HTTP

Without TLS the token is a bearer secret in clear text on every request. This
is a deliberate trade-off for v1: TLS on an ESP32 costs RAM for every
connection (mbedTLS buffers; not measured here) and certificate management is
a barrier on a home LAN. Consequences, stated plainly: anyone who can sniff
the LAN can impersonate a paired device and see its frames; pairing can be
raced (if the attacker collects the token first, the real device gets `410`
and says so, and the UI shows who collected it, so the user can revoke).
Wi-Fi WPA2/WPA3 protects against outsiders, not against other members of the
network. Keep server access on a trusted network, even when using TLS.

### 13.3 Optional TLS

`https`/`wss` (for example a reverse proxy with a local CA or a self-signed
certificate) works unchanged. Sketch for certificate pinning, trust on first
use: during pairing over `https`, the device records the SHA-256 of the
server certificate's SubjectPublicKeyInfo and stores it with the token; later
connections MUST present the same key, else the device refuses to send the
token and shows "Server certificate changed". Re-pairing replaces the pin. A
`pin_reset` flow and a server-published pin in `GET info` are left to a later
version.

### 13.4 Other rules

- No external API credentials, provider data or app `state()` are ever sent
  to devices: only pixels and the config fields above.
- Tokens and poll secrets are stored hashed on the server and are never
  logged; servers MUST redact `Authorization` headers in logs.
- Device NVS holds the token in plain flash unless flash encryption is enabled;
  physical access to a device yields its token (revoke lost devices).
- The device API never sends CORS headers; browsers cannot read it
  cross-origin.

---

## 14. Conformance

### 14.1 Test vectors

[`protocol/v1/vectors/`](../protocol/v1/vectors/README.md) holds canonical
inputs and outputs: three source images (8×4, an odd-width 13×5, 128×64) in
every format, `rle` and `deflate` encodings, and complete push messages
(chunked keyframes, a chunked deflate stream, region updates for RGB565 and
MONO1, the full-refresh flag). `manifest.json` gives SHA-256, geometry and
CRC-32. [`protocol/v1/examples/`](../protocol/v1/examples/) has one JSON
document per message type, valid against the schemas.
`scripts/gen_protocol_vectors.py` regenerates them;
`tests/protocol/test_vectors.py` checks they are reproducible and decodes each
one with independent code.

### 14.2 Device checklist

- [ ] Decodes every vector in its supported formats and compressions to the
      expected bytes (compile the vectors into a host-side unit test).
- [ ] Reassembles the `push.*` sequences, verifies CRC, applies region updates.
- [ ] Rejects: wrong magic/version, `header_len` < 36, region out of bounds,
      chunk gap, oversized `payload_length`, CRC mismatch; keeps the old image.
- [ ] Sends `Authorization` on HTTP and on the WebSocket upgrade; never in a URL.
- [ ] Erases the token only on §3.5 conditions.
- [ ] Acks every frame; never more frames in flight than its credits.
- [ ] Answers pings; reconnects with §6.9 backoff; treats 60 s silence as dead.
- [ ] Pull: honours `Next-Poll` within its clamps; never retries in a loop awake.
- [ ] Keeps every message ≤ its declared limits; bounded buffers everywhere.
- [ ] Reports touch in native coordinates.

### 14.3 Server checklist

- [ ] Encodes the vectors' source images to byte-identical payloads (for the
      reference conversions), and RGB565 big-endian, MONO1 1 = white.
- [ ] Produces headers byte-identical to the `push.*` vectors for the same
      inputs and chunk size.
- [ ] Never sends a message larger than the effective `max_message_bytes`;
      never uses WebSocket fragmentation; never interleaves frames.
- [ ] Credits and latest-wins: with a device that never acks, memory per
      device stays constant and at most `credits` frames are sent.
- [ ] Sends `none` when compression does not help; window ≤ negotiated.
- [ ] Pairing: caps, rate limits, expiry, code-entry approval, single token
      delivery, hashed secrets.
- [ ] Device tokens rejected outside `/api/device/v1`; cookies ignored there.
- [ ] Validates every JSON body against the schemas; malformed input never
      affects other devices.
- [ ] `sleeping`/`offline` per §5.6.

---

## 15. Worked examples

### 15.1 Pairing

```http
POST /api/device/v1/register HTTP/1.1
Host: 192.168.1.20:8080
Content-Type: application/json

{"capabilities": { …capabilities.eink.json… }}

HTTP/1.1 201 Created
Content-Type: application/json

{"pairing_id":"pr_4Jx9Qb2LmV7sTz1K","code":"K7Q-M4R",
 "poll_secret":"<43 chars>","expires_in_s":600,"poll_interval_s":5,
 "server_id":"srv_8f3a2c71d94b4e06"}
```

The e-paper shows **K7Q-M4R** and "Enter this code in PixelHub → Devices".

```http
GET /api/device/v1/pairing/pr_4Jx9Qb2LmV7sTz1K HTTP/1.1
Authorization: Bearer <poll_secret>

HTTP/1.1 200 OK
{"status":"pending","expires_in_s":595,"poll_interval_s":5}
```

The user types `K7Q-M4R`, names it "Hallway e-paper" and approves. Next poll:

```http
HTTP/1.1 200 OK
{"status":"approved","token":"phd1_<43 chars>","device_key":"dev_5c1e9a",
 "name":"Hallway e-paper","server_id":"srv_8f3a2c71d94b4e06"}
```

A repeated poll now gets `410 {"detail":"token already collected","code":"already_collected"}`.

### 15.2 Pull cycle with 304

```http
GET /api/device/v1/config HTTP/1.1
Authorization: Bearer phd1_…

HTTP/1.1 200 OK
ETag: "c3"
{ …config.eink.json… }

GET /api/device/v1/frame HTTP/1.1
Authorization: Bearer phd1_…

HTTP/1.1 200 OK
Content-Type: application/octet-stream
Content-Length: 1872
ETag: "f-3a7bd3e2360a3d29"
X-PixelHub-Frame-Id: 42
X-PixelHub-Format: MONO1
X-PixelHub-Width: 792
X-PixelHub-Height: 272
X-PixelHub-Stride: 99
X-PixelHub-Compression: deflate
X-PixelHub-Uncompressed-Length: 26928
X-PixelHub-CRC32: 1c0ffee5
X-PixelHub-Refresh: full
X-PixelHub-Rendered-At: 2026-11-29T12:00:00Z
X-PixelHub-Next-Poll: 60
X-PixelHub-Config-Version: 3

<1872 bytes>
```

(The CRC shown is illustrative.) The device inflates into its 26,928-byte
buffer, checks CRC, does a full refresh, posts status and sleeps 60 s:

```http
POST /api/device/v1/status HTTP/1.1
Authorization: Bearer phd1_…
Content-Type: application/json

{"frame_id_shown":42,"etag_shown":"\"f-3a7bd3e2360a3d29\"","firmware_version":"0.1.0",
 "uptime_s":4,"wake_reason":"timer","free_heap_bytes":201234,"battery_mv":null,
 "rssi_dbm":-61,"commands_done":[{"id":"c12","result":"ok"}]}

HTTP/1.1 204 No Content
X-PixelHub-Config-Version: 3
```

Next wake, nothing changed:

```http
GET /api/device/v1/frame HTTP/1.1
Authorization: Bearer phd1_…
If-None-Match: "f-3a7bd3e2360a3d29"

HTTP/1.1 304 Not Modified
ETag: "f-3a7bd3e2360a3d29"
X-PixelHub-Frame-Id: 42
X-PixelHub-Next-Poll: 300
X-PixelHub-Config-Version: 3
X-PixelHub-Rendered-At: 2026-11-29T12:00:00Z
```

### 15.3 Push session with a region update and backpressure

Device 128×64 RGB565, `max_message_bytes` 4096, `credits` 1 (vectors
`push.keyframe.rgb565.none.*` and `push.region.rgb565.rle.00`).

```
D→S  upgrade with Authorization + Sec-WebSocket-Protocol: pixelhub.device.v1
D→S  {"type":"hello","protocol":1,"firmware_version":"0.1.0","last_frame_id":null,
      "config_version":null,"credits":1,"max_message_bytes":4096}
S→D  {"type":"welcome",…,"credits":1,"max_message_bytes":4096,"heartbeat_s":20,"ack_timeout_s":15}
S→D  {"type":"config","config":{…"pixel_format":"RGB565","compression":"rle"…}}
S→D  binary 4096 B  header 50584846 01 24 01 01 02 00 0000 01000000 0000 0000 8000 4000 00400000 00000000 05368d13
                     (keyframe, FIRST, RGB565, none, frame 1, 0,0 128×64, payload 16384, offset 0)
S→D  binary 4096 B  … offset 4060
S→D  binary 4096 B  … offset 8120
S→D  binary 4096 B  … offset 12180
S→D  binary  180 B  flags 02 (LAST), offset 16240 (0x3f70), 144 data bytes
     credits now 0. The app renders frames 2, 3, 4 (only the box changes); the server keeps
     only the newest render and the union box (16,8 32×16).
D→S  {"type":"ack","frame_id":1,"result":"shown"}            credit back to 1
S→D  binary 48 B  header 50584846 01 24 02 03 02 01 0000 02000000 1000 0800 2000 1000 0c000000 00000000 3f79bb2c
                     (region, FIRST|LAST, RGB565, rle, frame 2, x16 y8 32×16, payload 12, offset 0)
                     data: 4 × (81 F4 02) = 4 repeat packets of 128 pixels of RGB565 0xF402 (orange F0 80 10)
D→S  {"type":"ack","frame_id":2,"result":"shown"}
     … 20 s idle: S→D ping, D→S pong …
```

(In a live session the coalesced update would carry the next `frame_id` in
sequence; the vector numbers it 2.)
