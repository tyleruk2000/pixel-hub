# Checks that need the owner

Use the build being considered for release on a trusted network. For each
check, record the date, commit, platform or board revision, expected result
and actual result in the named Bead. Record only redacted observations.
Leave unavailable hardware or services marked **unverified**.

## Repository decisions

- **ph-crc · historical development branch.** The squash merge kept the
  old 55 MB PlatformIO cache out of the history of `main`. It remains on
  the original development branch in commits including `d3a8ac0` and
  `8513cac`. Leave that branch intact unless its users agree on a cleanup
  and the owner explicitly approves it.
- **ph-n7b · repository settings.** In the public repository, go to
  [Settings → Advanced Security](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository)
  and enable **Private vulnerability reporting**. Confirm **Report a
  vulnerability** appears under Security without submitting a report.
  In [Settings → Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)
  choose **GitHub Actions** as the source. A branch preview does not publish.
  When ready to publish the flasher, run **Web flasher (GitHub Pages)**
  manually on the approved revision. Check the deployment URL before ph-cbw.
- **ph-n7b · container visibility.** The main workflow published `edge`. If public
  distribution is intended, open the package's [visibility settings](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)
  under **Package settings → Danger Zone → Change visibility**. Making a
  package public is permanent. Confirm anonymous access to the published
  version from a clean client.

## Raspberry Pi

- **ph-3fd.4 · Pi Zero 2 W.** Follow the [wiring](hardware.md#before-you-power-on)
  and [native install](raspberry-pi.md) for the Adafruit Bonnet and two
  Waveshare 64×64 P2.5 panels. Check address E and panel power first.
  With the built UI present, run `sudo scripts/install.sh --with-matrix`.
  Check the audio setting and reboot if changed. In **Main display → LED
  panel**, select the matching preset, enable the driver, save and restart.
  Check both halves with **Diagnostics**. Inspect `systemctl cat pixelhub`
  and confirm the running process drops to user `pixelhub`. Run
  `make benchmark` from the checkout. Record the report in
  [benchmarks](benchmarks.md) against targets of under 150 MB RSS, under 5%
  idle CPU and under 10 seconds to first frame. Measure live panel load
  separately because the benchmark omits the driver.
- **ph-bts · Docker on a 64-bit Pi 3, 4 or 5.** Follow [Docker](docker.md)
  and run `docker compose up -d --build`, then `docker compose ps`. Wait
  for healthy, open port 8080 and finish or skip location setup. Set
  **Settings → Network → Public address** to the LAN address. Test a
  second browser, [HTTPS](https.md) on 8443, the
  [bundled MQTT broker](mqtt.md#the-bundled-broker) and **Restart PixelHub**.
  Confirm the settings and display return. This image has no GPIO driver.

## Physical displays

Match the [catalogue](../hardware/catalogue/) and module marking before
flashing. Preserve factory images and settings first. Use the matching
[USB build](firmware.md#flashing-over-usb) or the hosted flasher below.
Pair in **Devices**, select the new screen and run **Identify**. Follow the
[device checklist](display-protocol.md#142-device-checklist) for each
board. Check edges, rotations, brightness, reconnect, supported push or
pull paths, memory and offline behaviour. Verify another screen keeps its
assignment. Record results against the exact catalogue entry.

- **ph-cbw · hosted flasher.** In desktop Chrome or Edge open the approved
  HTTPS deployment. Select the matching board and USB serial port, install
  and verify the Improv Wi-Fi form appears in setup mode. Check discovery
  or set the server address in the portal. Pair, power-cycle and confirm
  the first frame returns. See [browser flashing](firmware.md#flash-from-your-browser).
- **ph-j04 and ph-ymu · CrowPanel 5.79 e-paper, DIS08792E.** Compare the
  pinout with the board, then use `crowpanel-579-epaper`. Test all five
  [wake buttons](firmware.md#buttons-crowpanel-579-e-paper), the dual
  controller seam, unchanged pulls (HTTP 304) and partial updates after
  sleep. Observe at least 20 partial refreshes and the next full refresh.
  Keep content constant across fetches and note how often **Updated**
  alone causes refreshes, including waiting pages. Record ghosting, wake
  interval and visible flashes before choosing a timestamp interval.
- **ph-vop · CrowPanel 5.0 HMI, DIS07050H.** Confirm ESP32-S3 and PCB
  revision before using `crowpanel-50-hmi`. Check the V3 expander where
  fitted, 12 MHz panel timing, touch type, corner mapping, backlight,
  WebSocket region updates, tearing and the offline marker. See
  [LCD setup](firmware.md#crowpanel-50-hmi-push-and-touch).
- **ph-7nh · ESP32-S3 HUB75.** Match quad, octal or MatrixPortal wiring
  in [HUB75](firmware.md#hub75-led-matrices). Use separate panel power
  and a shared ground. Check the E line, all rows, colour order and the
  chain seam. Compare Wi-Fi stability, free memory and flicker with
  single and double buffering. Record any fallback to single buffering.
- **ph-2cx.3 and ph-2cx.4 · [AMOLED and OLED](additional-displays.md).**
  Use only the 1.91-inch LilyGO QSPI V2.0 for `t-display-s3-amoled`.
  Check power/reset, 240×536 borders, RGB565 order and strip updates.
  For `esp32s3-ssd1306`, use DevKitC-1 N16R8 v1.1 and Adafruit #326 on
  3.3 V I²C. Check exactly one of 0x3C or 0x3D, bit order, eight-row
  boundaries, zero brightness and recovery after disconnect.
- **Recovery controls.** On a spare setup only, verify the board's portal
  and reset actions last. E-paper uses EXIT for the portal and MENU to
  erase, held for five seconds after wake. The LCD uses touch and the
  OLED and HUB75 boards use BOOT at startup. Hold five seconds for the
  portal or 15 seconds to erase settings. Re-pair after a reset.
- **ph-8gb · release approval.** Follow [signed firmware](signed-firmware.md)
  to verify one approved board bundle, expected board and increasing
  release sequence offline. Devices remain USB-only. Device verification,
  partition migration and rollback tests on recoverable hardware are
  still needed. Leave boot settings and eFuses unchanged.

## Accounts, radios and simulators

Use only authorised connections. Choose the intended display first.
Turn off simulation for the relevant source, check **Settings → Data
sources** and compare the screen against the source. Restore previous
settings when finished. Provider settings may affect several screens.

- **ph-m4z · [OpenF1](data-sources.md#openf1-live-timing-paid-optional).**
  With an active subscription during a live session, enable **Live timing**
  in **Formula 1 (unofficial)**. Compare position, timing and flags with
  the service. Check refresh across an hour and the end of the session.
- **ph-ajw · aviation.** In [Airport board](data-sources.md#airport-board)
  select a known airport and `aerodatabox-paid` for schedules. Compare
  arrivals, departures, times and status. In [Aircraft overhead](data-sources.md#aircraft-overhead)
  select `adsbexchange-paid`, then `opensky`. Check the same location and
  radius, traffic freshness and service usage for each plan.
- **ph-sfh · [Home Assistant and MQTT](mqtt.md).** Verify an entity change
  and reconnect. In [Energy flow](energy.md), map the four power sensors
  and charge percentage. Compare directions, units and dashboard values.
  Repeat against Victron GX with matching portal and phase count. After
  a minute, interrupt one phase feed and confirm stale totals show
  `--`. In [Now playing](music.md), use a local player you control.
  Check play, pause, seek, stop and disconnection against the player.
- **ph-hnu · [radio](radio.md).** For APRS-IS set the station location
  and a unique login SSID for your own callsign. Check stations, range and
  reconnect. Compare Meshtastic MQTT JSON with the authorised channel and
  [gateway isolation checks](meshtastic-gateway.md#owner-acceptance-test).
  For MeshCore use a local `meshcoretomqtt` packet log and compare node
  adverts and message counts. Keep all three receive-only.
- **ph-prn · [Radio activity](radio-activity.md).** Proceed only if you
  accept a public plain-text callsign login and the remembered skimmer
  setting. Compare DX spots and existing RBN reports for your station,
  UTC timestamps and frequencies with an independent client. Test idle
  and reconnect, clear the call and restore the previous preference.
- **ph-r12 · [Desktop Companion](../desktop/README.md) and [panel inputs](interactive-displays.md).**
  On Windows, start the viewer with the documented command. Open **Source**,
  load the hub, search for an app and switch to it. Choose a virtual display
  with different content, check resizing and pinning, then restart the hub
  and verify that the viewer reconnects to that display.
  On a paired touch panel, map a tap to an app action, try it after rotation
  and check that Ignore sends no action. Repeat with a physical button.
  Restart the hub, verify the saved mappings and restore your preferences.
- **ph-057 · [Windows Sim Bridge](sim-bridge.md#setting-it-up).** Run
  `setup`, `check` and `run`. Check detection, reconnect and CPU use.
  Try optional discovery separately in the source build. In [iRacing](iracing.md)
  compare shift lights, laps left, pit tyre timing and an `iracing.on_track`
  takeover. In [MSFS](flight-sim.md), verify transponder, GPS, landing
  rate and Volanta coexistence. For [Forza Motorsport](forza.md) test
  Dash to `127.0.0.1:5300` directly, then through SimHub separately.
  Compare gear, speed, rpm and laps. Check stale readings clear within
  five seconds and revoking access stops updates.
- **ph-4ow · [Fitness](fitness.md).** On a private hub, import at least
  two personal TCX files, a duplicate and an activity near local midnight.
  Compare weekly totals with those files, check a goal and race date and
  confirm only sport, time, distance and duration leave the computer.
- **ph-5fc · [AI usage](ai-usage.md).** Use separate reports for each
  authorised account or local export. Compare UTC spending, credits or
  reported usage and reset times. Take three readings spanning at least
  two minutes. Check an applicable forecast says `EST`, expired readings
  show `--` and a test budget produces the 80% warning without buying usage.
- **ph-6o9 · [music permissions](music.md#service-limits).** Decide whether
  to pursue written display-specific permission for Spotify or Last.fm
  covering attribution, links and artwork. Keep direct integrations
  unavailable while permission and a compliant display design are unresolved.
- **ph-62m · [Gaming and Media centre](entertainment.md).** On a trusted
  hub, use the listed credential names. Check a Steam game and its
  achievements, playback and pause on Plex and Jellyfin, and recent additions
  for the selected Jellyfin user. Stop playback and check expiry. Remove
  temporary credentials and keep personal activity out of reports.
- **ph-2yz · [Marine radar](radars-sports.md#marine-radar).** Use the local
  AIS-catcher v1 source with a known receiver location. Compare range, bearing
  and speed to fresh reports. Disconnect the source and verify the plot clears
  on expiry. Never rely on this display for navigation.

## Physical panorama

**ph-3yk · [Living city](living-city.md).** Use two matching colour displays
on one hub with the same theme. In **Devices → Build panorama** choose Skyline
and arrange them left to right. Review existing assignments before saving.
Watch a train cross the join. Record frame rates and any visible time offset.
Reconnect one panel to check it rejoins at the current point in the scene.
