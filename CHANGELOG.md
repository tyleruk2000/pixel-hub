# Changelog

## Unreleased

### Reliability

- Simulated rail, aviation, racing and sensor alerts no longer interrupt normal playback. Live providers keep their own notification rules.
- Dashboard app widgets recover from small grid cells and discard stale frames when the source changes.

- Replacing a credential clears dependent provider caches, including rejected rail keys.
- Native e-paper sessions skip redundant rendering when a page reports its next change.
- A repeatable accelerated day checks independent display schedules, frame updates and cleanup.

### Added

- [Try a display](docs/devices.md#use-a-laptop-or-pc) before setup, with a simulated tour of 55 apps across five screen sizes.
- [Dashboard app picker](docs/dashboards.md#add-an-app-to-a-dashboard) with search, category filters and direct placement in rotating stacks.
- [Desktop viewer](desktop/README.md) with a searchable source list, hub address, pin control and reconnect action.

- [Illustrated app catalogue](docs/apps.md) with all 55 display examples, setup guides and phone and desktop screenshots.

- Tidevale, a persistent three-island settlement with a daily Gazette and optional local headline selection.
- Twelve new Living city scenes, lighting and weather controls, twelve pixel pets, a growing aquarium and a local photo and GIF library.
- Daily newspaper, Morning briefing, Journey tracker, Sports match centre and an opt-in annual recap.
- Floor plan, display groups, Screen Doctor, Time Machine, ambient triggers, touch controls, shareable creations and a desktop viewer.

- Ten original Living city scenes, including three cyberpunk streets and skylines, three mountain landscapes, two desert journeys, a lighthouse and an observatory.
- A visual scene gallery for shared and per-display settings and rendered previews in the panorama builder.
- Direct navigation between Settings sections, compact phone filters for apps and devices, and clearer selected-screen actions.

- A dated weekly preview, shared schedule presets and optional first-run morning and evening rules.
- Installable mobile controls for the selected display. Management still needs a connection to the hub.
- An opt-in online layout catalogue alongside the offline gallery and private file exchange.
- London and Tokyo pixel scenes with seasonal detail, clock-tower time and weather-driven lightning.
- Clearer Wake-on-LAN and Uptime artwork, including unknown and stale states.

- Gaming, PC telemetry, Media centre and Household displays with per-screen settings.
- A local layout marketplace, group assignments for browser screens, multi-widget editing and a panorama builder for matching colour displays.
- Living city with panoramic scenes, configurable display palettes, sun-aware scheduling and rain alerts.
- Weather radar, marine radar and live sports with local or public data options.

- News & feed ticker lets each display pick a saved RSS or Atom feed by name. Long headlines continue across LED pages.
- Transit departures with an offline demo, public MassDOT predictions and custom GTFS Realtime feeds. Each display can follow its own stop.

- Search in Applications, display shape and selection cues in Devices, illustrated dashboard layouts and a shorter data-source summary.
- Local music, fitness summaries, radio activity, Forza, infrastructure, uptime, energy, Wake-on-LAN, markets, feeds, mountains and space displays.
- Experimental LilyGO AMOLED and SSD1306 builds, a local USB installer, offline signed manifest checks and a plugin template.

- A screen selector for physical, virtual and browser displays. Each panel can have its own app settings, actions and weekly rotations. Shared changes are marked in the UI.
- Dashboard maps and rotating stacks, Word clock and Time progress.
- Native colour and e-paper layouts across the built-in catalogue.
- Calendar agenda, air quality estimates and AI usage with local burn-rate forecasts.
- Password-free management for trusted networks. Upgrades remove the old administrator password hash. Anyone who can reach the site can manage the server.

- Local setup and administration, with a live display preview, schema-driven app settings, diagnostics, SQLite persistence, and settings backup and restore.
- Fullscreen browser matrix and app-specific display pages, PNG rendering from the CLI, optional Raspberry Pi HUB75 output, a Pi installer and Docker deployment.
- Display Protocol v1 with pairing, pull and push frames, display input, per-device app assignments, a browser emulator and a Python virtual device. Added firmware targets for CrowPanel e-paper and HMI boards and ESP32-S3 HUB75 boards, with a browser flasher project.
- Matrix, e-paper and colour render profiles, with a scaled matrix fallback for apps without a native layout.
- Browser dashboards with templates, a page designer, widgets that read app state, and revocable display links.
- Playlists, time rules, night mode, brightness schedules, and event-driven takeovers with an optional countdown and Stay and Go now controls.
- Optional built-in HTTPS, a configurable public address, MQTT with an optional bundled broker, Home Assistant, custom data sources and scoped push keys.
- Clock and utility apps, weather and airport reports, aircraft and track-a-flight views, an airport board, UK rail and TfL, satellite passes, HF conditions, unofficial Formula 1 historical replay, and receive-only APRS, Meshtastic and experimental MeshCore.
- Sim Bridge with synthetic replay and an iRacing app. The bridge also implements Microsoft Flight Simulator telemetry ingest. Flight Simulator displays bridge telemetry, VATSIM traffic and imported SimBrief plans.
- Plugin SDK support for provider subscriptions, MQTT topic streams, actions and buffered per-app storage.

### Fixed

- Portrait iRacing displays now keep the full speed and timing labels visible. Missing driver and gap data no longer stop rendering or suggest the driver is leading.

- Waiting and failed feeds keep their update time unknown until data arrives. Shared display notices keep provider exceptions private.
- Portrait flight details, forecast labels, daylight hours and compact paper readings now have more space. Rail and race setup instructions fit small LED screens.
- The USB installer checks image sizes and partition tables before packaging. Benchmarks distinguish missing timings from measured samples.

- Mobile dashboard navigation, clipped forecasts and clocks, UTC offsets across midnight and aircraft headings.
- Overlapping radio labels and world clock dates, simulated iRacing flags and restored race results.
- Backup exclusions and release notices for the web UI, firmware and Windows bridge.

- The virtual device preserves multiple frames received in a single packet and closes failed upgrades.
- Windows startup now works without Unix identity APIs. Linux images and the Pi installer include the text shaping library for consistent layouts.

- PixelHub starts on macOS without importing Linux-only privilege APIs. Raspberry Pi service identity changes remain Linux-specific.
- Aircraft T-tail geometry renders consistently across macOS and Linux despite platform trigonometric rounding differences.
- Sim Bridge's SimConnect loader reports a platform error when the Windows-only DLL is requested elsewhere.

### Verification status

- Raspberry Pi HUB75 output and ESP32 boards await physical verification. Firmware builds, host tests and the virtual device cover the software path.
- The simulator adapters have fake-source tests and the iRacing path has synthetic replay coverage. Live iRacing and Microsoft Flight Simulator connections await verification.
