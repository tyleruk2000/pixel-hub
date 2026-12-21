# PixelHub documentation

The [project README](../README.md) has a quick start for macOS, Linux and
Windows, an app list and the current hardware status.

[Browse all 55 apps in pictures](apps.md). Each entry links to a setup guide
and a full-size display example.

## Choose a screen

Set up [a virtual panel](devices.md#virtual-displays-and-the-emulator),
[place displays by room](fleet.md) or [design a dashboard](dashboards.md).
[Time Machine](automation.md#time-machine) previews the saved plan for all
your screens at a chosen time.

![Time Machine at 09:00 with the main clock, hallway trains, kitchen paper, studio village and living room pet](images/time-machine.png)

## Set up and manage PixelHub

- [Mobile setup](mobile.md) covers the starter schedule, phone installation and quick controls.
- [Configuration](configuration.md) covers first-run setup, the data directory, credentials, and backup and restore.
- [Docker](docker.md) covers container setup on a home server or NAS.
- [Raspberry Pi](raspberry-pi.md) covers the native installer, systemd and HUB75 output.
- [HDMI and touchscreen kiosk](kiosk.md) covers fullscreen browser displays.
- [HTTPS](https.md) covers built-in TLS and trusting a local certificate.
- [Troubleshooting](troubleshooting.md) covers startup, displays and data problems.

## Displays and automation

- [Display tools](fleet.md) covers the floor plan, display groups, Screen Doctor and PixelHub Wrapped.
- [Touch and buttons](interactive-displays.md) explains per-device actions.
- [Desktop Companion](../desktop/README.md) follows the main display on macOS and Windows.
- [Browser dashboards](dashboards.md) covers templates, widgets, the page designer, access and display care.
- [Native layouts](native-layouts.md) covers larger panels and refresh behaviour.
- [Network and virtual displays](devices.md) covers pairing, app assignments, emulation and discovery.
- [Automation](automation.md) covers playlists, time rules, brightness, night mode and event interruptions.
- [HUB75 hardware](hardware.md) covers the reference build, parts, power and wiring.
- [OLED and AMOLED wiring](additional-displays.md) · [Offline firmware signing and verification](signed-firmware.md)
- [ESP32 firmware](firmware.md) covers board targets, builds, tests, flashing and first start. [Board catalogue](../hardware/catalogue/README.md) · [Firmware libraries](firmware-libraries.md)
- [Display Protocol v1](display-protocol.md) specifies pairing, frames and input. [Schemas and test vectors](../protocol/README.md) · [Universal display design](universal-displays.md)

## Connect data and apps

- [Weather, aviation and satellites](sky.md) covers forecasts, airport boards, HF conditions and satellite passes.
- [Transport displays](transport.md) covers UK rail, TfL and GTFS Realtime departures.
- [Formula 1](racing.md) covers standings, race replays and optional paid live timing.
- [Animations and test patterns](patterns.md) covers screensavers and display diagnostics.
- [Layout marketplace](marketplace.md) covers online collections, offline sharing and private copies.
- [Gaming, PC telemetry and Media centre](entertainment.md) covers Steam, host metrics, Plex, Jellyfin and push data.
- [Household](household.md) covers shopping, bins and budget tracking.
- [Tidevale](tidevale.md) follows a persistent island population and includes an [optional local Gazette editor](tidevale-ai.md).
- [Pixel pets and Living aquarium](pets.md) explains growth and interactions across displays.
- [Pixel studio](studio.md) covers photo prints, GIF uploads and animation downloads.
- [Daily newspaper and Morning briefing](newspaper.md) combines feeds, weather, calendars and routines.
- [Journey tracker and Sports match centre](journey.md) explains selecting a trip or following a match.
- [Living city](living-city.md) explains all 27 scenes, panoramic displays and themes.
- [Weather radar, marine radar and live sports](radars-sports.md) covers live data and local sources.

- [Agenda](agenda.md) uses a private calendar link and can hide event names.
- [Air quality](air-quality.md) shows estimated pollutant levels and air quality indices.
- [Aircraft](aircraft.md) explains flight tracking, estimates and map labels.
- [Energy](energy.md) covers Home Assistant and Victron readings.
- [Uptime and infrastructure](infrastructure.md) covers service checks, local metrics and read-only integrations.
- [Wake-on-LAN](wake.md) describes manual requests and their limits.
- [News & feed ticker](feeds.md) covers RSS, Atom, OPML and Hacker News.
- [Mountain conditions](mountains.md) covers weather windows and regional warnings.
- [Space](space.md) covers launches, aurora forecasts and solar activity.
- [Fitness](fitness.md) covers local activity imports, weekly goals and race countdowns.
- [Forza Motorsport](forza.md) covers Data Out and SimHub forwarding.
- [Meshtastic gateway](meshtastic-gateway.md) describes the optional external JSON bridge.
- [Radio activity](radio-activity.md) covers FT8, WSPR and spot feeds.
- [Progress rings](progress-rings.md) explains ranges and missing readings on tiles.
- [Transit departures](data-sources.md#gtfs-realtime-transit-departures) covers MassDOT and custom GTFS stops.
- [Now playing](music.md) covers local media players and owner-supplied artwork.
- [Markets](markets.md) covers reference rates, delayed quotes and exchange hours.
- [AI usage](ai-usage.md) covers push keys, local collectors, forecasts and reset times.
- [Clocks, timers and everyday displays](time-apps.md) covers eight offline apps.
- [Data sources](data-sources.md) records providers, access requirements, terms and attribution.
- [MQTT and Home Assistant](mqtt.md) covers brokers, integration and commands.
- [Custom data and push keys](custom-sources.md) covers HTTP, RSS, files, webhooks, dashboard tiles and the feed ticker.
- [Amateur and mesh radio](radio.md) covers APRS, Meshtastic and experimental MeshCore.
- [Sim Bridge](sim-bridge.md) covers the Windows companion, synthetic replay and the telemetry protocol. [iRacing app](iracing.md) · [Flight simulator telemetry](flight-sim.md)

## Develop PixelHub

- [Community plugin registry design](plugin-registry.md) covers review, signing and local installation.
- [Test coverage](test-coverage.md) records the audit, measurements and CI thresholds.
- [Release packaging](release.md) covers the bundled wheel, reproducible builds and Raspberry Pi installation.
- [Writing plugins](plugins.md) covers the SDK lifecycle, app actions, storage, MQTT streams and render profiles.
- [Writing providers](providers.md) covers fetching, simulation, freshness and subscriptions.
- [Display design language](design-language.md) covers matrix, e-paper and colour layouts.
- [HTTP API](api.md) covers management sessions, display access and integration endpoints.
- [Architecture and decisions](architecture.md) covers module boundaries, render sessions and design decisions.
- [Development](development.md) covers setup, testing, golden images and Beads. [Frontend development](../frontend/README.md) · [Benchmarks](benchmarks.md)
- [Credits](credits.md) covers artwork, fonts and inspiration. [Changelog](../CHANGELOG.md)

## Release review

- [Cross-feature checks](integration-audit.md) cover ten user journeys and their test evidence.
- [Codebase health](code-health.md) includes architecture, measurements and release risks.
- [Trust and dependencies](health-trust.md) describes management access, backup contents and packaging.
- [Display review](display-review.md) compares matrix, e-paper and colour output.
- [Checks that need the owner](owner-verification.md) lists bench tests, account checks and repository settings.
