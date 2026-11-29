# Display protocol v1: notes from the firmware side

Issues found while implementing the device side of
[docs/display-protocol.md](../docs/display-protocol.md) (draft of
2026-11-29). The spec was not edited from here; each note says what the
firmware does now, so the spec owner can confirm or change it. Ordered by how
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

## N3. Failed-wake backoff: is `k` 0 or 1 on the first failure?

§5.4: sleep `min(poll_interval_s, 60 s × 2^k)` "where k counts consecutive
failed wakes (k capped at 6)". The first failed wake could be k = 0 (60 s) or
k = 1 (120 s).

- **Firmware:** k = number of failed wakes *before* this one, so 60, 120, 240,
  … 3840 s, capped by `poll_interval_s`. Wi-Fi join failures use the same rule.

## N4. 410 `already_collected`: what does the device do after showing the message?

§3.4 says to show "Pairing was collected by another client: remove this
device in PixelHub and pair again" but not when (or whether) to register
again.

- **Firmware:** shows the message, waits 60 s, then registers again with a new
  code (which replaces the message).

## N5. Can a `pending` answer extend the pairing deadline?

Each pending response carries `expires_in_s`. A server that keeps returning
the same value would keep the device polling forever (on battery).

- **Firmware:** the deadline starts at the register response's
  `expires_in_s` and can only move earlier with later answers, never later.
  After 3 unapproved codes in a row it shows "Pairing paused" and sleeps until
  a button press (6 h timer as a fallback). Neither rule is in the spec.

## N6. `firmware_version` pattern does not accept full SemVer

§2 says SemVer, but `capabilities.json`, `status.json` and `ws-hello.json` use
`^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?$`, which rejects
`1.2.3-rc.1+abc` (pre-release and build metadata together).

- **Firmware:** follows the schema (its own version is `0.1.0`).
- **Suggest:** `^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$`.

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

## N8. ETag length: 64 with or without the quotes?

§5.1: ETag `"f-<16 hex>"`, "opaque to the device (≤ 64 chars)".
`status.json` `etag_shown` has `maxLength: 66`, which suggests 64 plus quotes.

- **Firmware:** accepts a quoted, printable ETag of up to 66 characters
  including the quotes, with no `"` or `\` inside, and sends it back verbatim.

## N9. `GET info` on every wake

§11: once paired, a device "MUST NOT send its token" if `GET info` reports a
different `server_id`. Taken literally that needs `GET info` before every
token-bearing request, i.e. once per wake.

- **Firmware:** does `GET info` (unauthenticated) at the start of every wake;
  on a mismatch it shows "Server changed" once and sends nothing else. That is
  one extra request per wake; §12.2 lists no rate limit for `info`, so the
  server should not limit it below one per `min_refresh_interval_s`.

## N10. `payload_length` versus uncompressed length

§8 lets a receiver reject `payload_length ≥ uncompressed` when compressed.
The vectors `13x5.rgb888.rle` (196 > 195) and `13x5.rgb565.rle` (131 > 130)
are larger than their raw payloads; fine as standalone payloads, but a server
following "MUST send `none`" would never send them.

- **Firmware:** decodes them (they are in the host tests) and accepts a
  compressed `payload_length` up to `uncompressed + uncompressed/8 + 64`, so a
  server that misses the MUST still works; work per frame stays bounded.

## N11. Status after a `restart` command in pull mode

§10.2 `restart`: "Send command_result ok, close the socket normally,
restart" is written for push.

- **Firmware (pull):** runs the cycle to the end, reports `ok` in that wake's
  `POST status`, then restarts. Executed command ids are also remembered
  across deep sleep (RTC memory) so a command still listed in the next config
  is not run twice.

## N12. 429 on `GET frame`

Not covered for pull devices beyond `Retry-After`.

- **Firmware:** `Retry-After` ≤ 10 s is waited out within the wake (once);
  longer values end the wake and the device sleeps for `Retry-After`
  (clamped to `[max(1, min_refresh_interval_s), 86400]`). It does not count as
  a failed wake (no backoff, no offline notice).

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
