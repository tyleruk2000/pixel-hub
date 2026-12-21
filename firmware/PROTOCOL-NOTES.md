# Display protocol v1: notes from the firmware side

Issues found while implementing the device side of
[docs/display-protocol.md](../docs/display-protocol.md) (draft of
2026-11-29). The spec was not edited from here; each note says what the
firmware does now, so the spec owner can confirm or change it. Each note now
ends with the spec owner's **Resolution** (spec, schemas and server updated
accordingly; see "Changes since the first draft" in the spec). Ordered by how
much they matter.

## N1. `capabilities.eink.json` says `"battery": true` for a board that cannot measure a battery

The example is for `elecrow-crowpanel-579-epaper`, which has a Li-ion
connector and charger but no GPIO on the BAT net (catalogue entry), and §5.5
itself says its battery fields are null. §2 defines `battery` as
"Battery-powered (status reports battery fields)", which mixes two things: can
run from a battery, and reports battery fields.

- **Firmware:** sends `"battery": false` for this board and always sends
  `battery_mv`, `battery_pct`, `charging` as `null`.
- **Suggest:** define `battery` as "status reports battery fields" (what a
  server can act on), and set the example to `false`, or add a separate field
  if "may run on battery" is wanted.

**Resolution:** accepted. §2 now defines `battery` as "reports battery fields with values"; `capabilities.eink.json` and the status example say `false`/`null`; the server's e-paper profile too. Firmware: no change.

## N2. Input is posted after the frame in the wake cycle, so a button press shows its effect one poll later

§5.4 orders the wake as config → commands → `GET frame` → `POST status` →
`POST input`. A pull device woken by a button sends the press after it has
already fetched the frame, so the reaction appears only at the next wake (up
to `poll_interval_s`, 300 s by default).

- **Firmware:** posts pending input **before** `GET frame` (after commands).
  If the server renders synchronously, the press shows in the same wake.
- **Suggest:** allow (or prescribe) that order, and give the server a way to
  ask for a quick re-poll after input: for example `X-PixelHub-Next-Poll` on
  the `POST input` 204, which the device would then honour (clamped by
  `min_refresh_interval_s`). The firmware does not read headers from that
  response yet.

**Resolution:** accepted as the rule. §5.4 now orders the wake info → config → commands → `POST input` → `GET frame` → status. The server applies input before replying and waits up to 1 s for the app to render, so the press shows in the same wake; if the next frame is still the old one its `X-PixelHub-Next-Poll` is the shortest allowed sleep. The `POST input` 204 also carries `X-PixelHub-Next-Poll` when input is expected to change the frame (for devices that post input after the frame). A `refresh` action now forces a `200` with `X-PixelHub-Refresh: full`. Firmware: no change required (keep input before frame); optionally read `X-PixelHub-Next-Poll` from the input 204 and use it as the sleep if the frame step is skipped (e.g. `identify` hold).

## N3. Failed-wake backoff: is `k` 0 or 1 on the first failure?

§5.4: sleep `min(poll_interval_s, 60 s × 2^k)` "where k counts consecutive
failed wakes (k capped at 6)". The first failed wake could be k = 0 (60 s) or
k = 1 (120 s).

- **Firmware:** k = number of failed wakes *before* this one, so 60, 120, 240,
  … 3840 s, capped by `poll_interval_s`. Wi-Fi join failures use the same rule.

**Resolution:** accepted: k is the number of failed wakes before this one (60, 120, 240 … s), Wi-Fi join failures count. Spec §5.4 says so. Firmware: no change.

## N4. 410 `already_collected`: what does the device do after showing the message?

§3.4 says to show "Pairing was collected by another client: remove this
device in PixelHub and pair again" but not when (or whether) to register
again.

- **Firmware:** shows the message, waits 60 s, then registers again with a new
  code (which replaces the message).

**Resolution:** accepted: show the message for 60 s, then register again (§3.4). Firmware: no change.

## N5. Can a `pending` answer extend the pairing deadline?

Each pending response carries `expires_in_s`. A server that keeps returning
the same value would keep the device polling forever (on battery).

- **Firmware:** the deadline starts at the register response's
  `expires_in_s` and can only move earlier with later answers, never later.
  After 3 unapproved codes in a row it shows "Pairing paused" and sleeps until
  a button press (6 h timer as a fallback). Neither rule is in the spec.

**Resolution:** accepted: the deadline comes from the register response and later `expires_in_s` values can only bring it earlier; servers never extend (PixelHub's expiry is fixed at registration). The 3-codes pause is now a SHOULD for battery devices (§3.4). Firmware: no change.

## N6. `firmware_version` pattern does not accept full SemVer

§2 says SemVer, but `capabilities.json`, `status.json` and `ws-hello.json` use
`^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?$`, which rejects
`1.2.3-rc.1+abc` (pre-release and build metadata together).

- **Firmware:** follows the schema (its own version is `0.1.0`).
- **Suggest:** `^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$`.

**Resolution:** accepted: the pattern is now `^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$` in `capabilities.json`, `status.json`, `ws-hello.json` and the server. Firmware: widen its own validation of version strings to this pattern if it checks any (its own version is unaffected).

## N7. Which headers are required on a pull `200`?

§5.1 lists the `X-PixelHub-*` headers but does not say which are mandatory.

- **Firmware:** refuses a 200 frame (keeps the image, logs `frame_rejected`
  in the next status) unless `X-PixelHub-Format`, `-Width`, `-Height`,
  `-Stride`, `-Compression`, `-Uncompressed-Length`, `-CRC32`, `-Frame-Id` and
  `Content-Length` are all present and consistent. `ETag`, `-Next-Poll`,
  `-Refresh`, `-Rendered-At` and `-Config-Version` are optional (missing
  `ETag` means no `If-None-Match` next time; an unparseable `-Next-Poll` means
  `poll_interval_s`; an unknown `-Refresh` value means the device decides).
- **Suggest:** mark the first group MUST in the table.

**Resolution:** accepted exactly as the firmware does it: the nine headers are MUST on every 200 and a device refuses a frame without them; `ETag`, `-Next-Poll`, `-Config-Version`, `-Refresh`, `-Rendered-At` are always sent by the server but optional for the device, with the fallbacks you listed (§5.1). Firmware: no change.

## N8. ETag length: 64 with or without the quotes?

§5.1: ETag `"f-<16 hex>"`, "opaque to the device (≤ 64 chars)".
`status.json` `etag_shown` has `maxLength: 66`, which suggests 64 plus quotes.

- **Firmware:** accepts a quoted, printable ETag of up to 66 characters
  including the quotes, with no `"` or `\` inside, and sends it back verbatim.

**Resolution:** at most 66 characters including the quotes, printable ASCII, no `"` or `\` inside, returned verbatim (§5.1, matches `etag_shown` maxLength 66). Firmware: no change.

## N9. `GET info` on every wake

§11: once paired, a device "MUST NOT send its token" if `GET info` reports a
different `server_id`. Taken literally that needs `GET info` before every
token-bearing request, i.e. once per wake.

- **Firmware:** does `GET info` (unauthenticated) at the start of every wake;
  on a mismatch it shows "Server changed" once and sends nothing else. That is
  one extra request per wake; §12.2 lists no rate limit for `info`, so the
  server should not limit it below one per `min_refresh_interval_s`.

**Resolution:** accepted: pull devices check `GET info` at the start of every wake, push devices before every connection (§5.4, §11). `GET info` has no per-device rate limit and servers must allow at least one per `min_refresh_interval_s` per address (PixelHub does not limit it). Firmware: no change.

## N10. `payload_length` versus uncompressed length

§8 lets a receiver reject `payload_length ≥ uncompressed` when compressed.
The vectors `13x5.rgb888.rle` (196 > 195) and `13x5.rgb565.rle` (131 > 130)
are larger than their raw payloads; fine as standalone payloads, but a server
following "MUST send `none`" would never send them.

- **Firmware:** decodes them (they are in the host tests) and accepts a
  compressed `payload_length` up to `uncompressed + uncompressed/8 + 64`, so a
  server that misses the MUST still works; work per frame stays bounded.

**Resolution:** both behaviours are allowed: a receiver MAY reject compressed `payload_length ≥ uncompressed`, or accept up to `uncompressed + uncompressed/8 + 64` as the firmware does (§8). The vectors README now says those 13x5 rle files are decoder tests that a server never sends. Firmware: no change.

## N11. Status after a `restart` command in pull mode

§10.2 `restart`: "Send command_result ok, close the socket normally,
restart" is written for push.

- **Firmware (pull):** runs the cycle to the end, reports `ok` in that wake's
  `POST status`, then restarts. Executed command ids are also remembered
  across deep sleep (RTC memory) so a command still listed in the next config
  is not run twice.

**Resolution:** accepted: pull `restart` finishes the wake, reports `ok` in that wake's status, then restarts; devices remember at least the last 8 executed ids across deep sleep (§10). Server fix: a reported result now removes the command and bumps `config_version`, so the command leaves `config.commands` at the next wake. Firmware: no change.

## N12. 429 on `GET frame`

Not covered for pull devices beyond `Retry-After`.

- **Firmware:** `Retry-After` ≤ 10 s is waited out within the wake (once);
  longer values end the wake and the device sleeps for `Retry-After`
  (clamped to `[max(1, min_refresh_interval_s), 86400]`). It does not count as
  a failed wake (no backoff, no offline notice).

**Resolution:** accepted for every pull endpoint (`frame`, `config`, `status`, `input`): ≤ 10 s waited once within the wake, longer ends the wake with a sleep of `Retry-After` clamped to `[max(1, min_refresh_interval_s), 86400]`, not a failed wake (§5.1). Firmware: no change (it already does this; make sure `config`/`status`/`input` 429s follow the same rule).

## N13. Smaller points

- **`deflate_window_bits` with direct decoding.** A device that inflates into
  a whole-frame buffer needs no window, so it can declare 15. This firmware
  does; only region updates that are not whole rows (push) need a
  `2^window_bits` buffer.
- **Partial refresh after deep sleep** depends on the panel keeping power
  through MCU sleep. The device therefore forces a full refresh on the first
  frame after power-on or reset even when the server says `partial`; §5.2
  already allows this ("first frame after boot").
- **https.** The firmware speaks plain `http` only (v1 default). mDNS
  answers with `tls=1` are skipped. §1.5 "MUST work unchanged" is met by
  servers, not yet by this firmware.

**Resolution:** window: §8.3 now says a device inflating straight into a whole frame/region buffer needs no dictionary and MAY declare 15. Partial refresh after power-on: already allowed by §5.2. TLS: §1.5 now lets devices support plain http only and skip `tls=1` servers. Firmware: no change.

---

# New notes from the CrowPanel 5.0" (push + touch) work

## N14. A device may not be able to see why a WebSocket upgrade failed

**Resolution.** §6.1 permits one config check after an upgrade with unknown status. Keep the normal connection backoff. The ESP client already follows this rule.

§6.1 says a device whose handshake fails with a 4xx MUST call `GET config`
once. The `esp_websocket_client` in ESP-IDF 4.4 (the one in Arduino core
2.0.17) reports only "disconnected"; it does not expose the HTTP status of a
refused upgrade, so 401, 409, 429 and a network error look the same.

- **Firmware:** treats every handshake that did not reach "connected" as a
  possible 4xx: one `GET config` after each failed attempt (spaced by the
  §6.9 backoff, so at most about 5 in the first 15 s, then fewer). 401
  `token_revoked`/`token_unknown` erases the token; `mode: pull` switches to
  pull; anything else just backs off.
- **Suggest:** allow this explicitly ("devices that cannot read the upgrade
  status call `GET config` after each failed handshake, no more often than
  the backoff"), and keep `config` rate limits (12/min) above that.

## N15. No way to switch an always-on screen off at night

**Resolution.** §4 uses server-scheduled brightness zero. Push clients receive new config at the boundary and pull clients on wake. Explicit device brightness overrides the schedule.

Config has `brightness` and `sleep.quiet`, but quiet hours only change the
pull interval. An LCD in push mode has no screen-off schedule.

- **Firmware:** applies `brightness` (0 = backlight off) from config and the
  `set_brightness` command; nothing else.
- **Suggest:** a `display.off` window (or `quiet.brightness`) in config, or
  state that the server does it by sending `brightness` changes.

## N16. On/off-only backlights and `brightness_control`

**Resolution.** §2 keeps the boolean. A switched backlight reports true, with zero off and every positive level on.

§2 `brightness_control` is a boolean. A board whose backlight can only be
switched (this board without PWM, if PWM turns out not to work on its LED
driver) cannot say so.

- **Firmware:** reports `true`; with the on/off build flag every value > 0 is
  full brightness and 0 is off.
- **Suggest:** document that meaning, or add `brightness_levels` (2 = on/off).

## N17. Push frames carry no render time

**Resolution.** §6.3 retains the binary format. The synchronized client clock can report when the last verified frame was shown. Render time remains a pull-only field.

Pull responses have `X-PixelHub-Rendered-At`; push messages have nothing
equivalent, so the "last updated" label on a stale image uses the device's
clock at the moment the frame was shown (set from the HTTP `Date` of `GET
info` / `GET config` before connecting).

- **Suggest:** optional `rendered_at` in a text message before or after a
  frame, or accept the device-clock approach in §6.

## N18. Capabilities cannot be updated after pairing

**Resolution.** §3.7 adds an optional authenticated POST capabilities on cold boot after checking the server ID. Keep physical identity and geometry fixed. Config conflicts and changed reports during a stream return 409.

Capabilities are sent once, in `POST register`. This board probes its touch
controller at boot (V3.0 boards may carry a resistive layer instead, and a
GT911 that fails to answer once would be reported as no touch); a later boot
that finds it cannot tell the server. Firmware updates that add formats have
the same problem.

- **Suggest:** let `hello` (push) and/or `POST status` carry an optional
  `capabilities` document that replaces the stored one.

## N19. Which time is `t_ms` of a gesture?

**Resolution.** §9.1 uses touch-down time for all discrete gestures and the time of each sample for raw input.

§9.1: "device uptime when the event happened". For a tap or swipe that could
be touch-down or lift-off.

- **Firmware:** touch-down time for `tap`, `swipe` and `long_press`; raw
  `touch` events carry their own sample time.

---

# New notes from the HUB75 and web-flasher work

## N20. Panel geometry cannot come from the server

**Resolution.** §3.7 keeps electrical setup in the firmware image. Select a prebuilt variant or build for the panel and replace the pairing when geometry changes.

A HUB75 controller drives whatever panels are wired to it (64×32, 64×64,
chains of 2–6, …), and the protocol's `native_width`/`native_height` come
from the device. Config has no field to set panel width, height or chain
length, scan type or driver chip, so these are build flags
(`PIXELHUB_HUB75_PANEL_W/_H/_CHAIN`, `_DRIVER`, `_CLKPHASE`, …): one binary
per panel arrangement.

- **Firmware:** build flags only; capabilities report the built geometry.
- **Suggest (v1-compatible):** an optional `hardware` object in config (panel
  width/height/chain, driver) that a device MAY apply and then re-register or
  re-send capabilities (see N18), or leave it to the flasher page to offer
  prebuilt variants.
