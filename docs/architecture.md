# PixelHub architecture

PixelHub is a local-first information display platform. One small Python
process renders apps for local HUB75 panels, browser emulators and paired
network displays. Browser dashboards also consume structured app state.

## 1. Shape of the system

A single asyncio process owns app state, display scheduling and network
services. SQLite persists settings and app storage. The server can run
directly or in a container and can connect to an external MQTT broker or
run an optional one in-process. The Raspberry Pi Zero 2 W (512 MB) is the
baseline target. [Docker](docker.md) · [MQTT](mqtt.md)

```text
Registry ── manifest and config ─┐
Providers ── cached snapshots ──┴─► Apps ── JSON state ──► Dashboard widgets
                                      │
                               render(canvas, ctx)
                                      ▼
Scheduler ── display assignments ──► Engine ── RGB frames ──► HUB75, browser,
                                                              network devices,
                                                              PNG output
```

### Responsibilities

| Module | Responsibility | Must not |
|---|---|---|
| `pixelhub.sdk` | Public plugin API: `AppPlugin`, `AppManifest`, `AppContext`/`UpdateContext`/`RenderContext`, provider and MQTT subscriptions, actions, storage and drawing helpers | Import anything from `engine`, `displays`, `api` |
| `pixelhub.render` | RGB `Canvas`, BDF bitmap fonts, scalable type for native layouts and palettes | Do I/O beyond loading bundled assets |
| `pixelhub.registry` | Discover and validate built-in and locally installed plugins (`<data_dir>/plugins`); instantiate them with stored configs; hold system screens apart from the catalogue | Fetch code from the network |
| `pixelhub.engine` | Render sessions, frame scheduling, change detection, fan-out | Know about HTTP or hardware |
| `pixelhub.displays` | `DisplayAdapter` implementations; panel orientation (`to_panel`) | Know about apps |
| `pixelhub.devices` | Display capabilities and profiles, target models, pixel encoders and compression, the device protocol's messages, pairing, per-device link state, the push stream's backpressure, mDNS, the Python virtual device | Import `api`, `core`, `engine` or `displays` |
| `pixelhub.providers` | External data with shared caching and freshness | Be called from `render()` |
| `pixelhub.scheduler` | What the main display shows, why, and how bright: playlists, schedule rules, pins, night mode, diagnostics, event interruptions, the brightness schedule and local sunrise/sunset ([automation.md](automation.md)) | Render, persist, import the engine |
| `pixelhub.config` | Boot options only: host, port, data directory (flags, else `PIXELHUB_*`) | Hold anything editable in the UI |
| `pixelhub.settings` | Pydantic models of the settings stored in the database | — |
| `pixelhub.store` | SQLite persistence (stdlib `sqlite3`, WAL, forward-only migrations): settings, app configs and state, credentials, management sessions, network devices and dashboards | Know about HTTP or the engine |
| `pixelhub.auth` | Passwordless management sessions and first-run preferences | Know about HTTP |
| `pixelhub.core` | The hub: owns store, registry, engine, scheduler and auth; validates, persists and applies every management change live; events, per-app logs, system figures, backup | Know about HTTP |
| `pixelhub.dashboards` | Dashboard definitions, display links, app state feeds and access policy | Draw or lay out browser widgets |
| `pixelhub.api` | FastAPI app factory, REST, WebSocket, session and CSRF checks, static assets | Contain rendering or business logic |
| `frontend/` | React + TypeScript + Tailwind; emulator, display pages, management UI | Be required at runtime as Node |

### The app contract

An app has a manifest, a Pydantic `Config` model and a lifecycle shared by
consumers of the same instance. Displays with custom app settings get a private
instance and storage namespace; matching provider requests still share one fetch. The engine calls `async start(ctx: AppContext)` when the app
gains its first consumer and `async stop()` when the last leaves. `AppContext`
supplies provider subscriptions, credentials, MQTT topic watches, event routing and
app storage. An app can also receive named controls in
`async on_action(action_id, ctx: AppContext)` (ADR-17).

1. **Data** — `async update(ctx: UpdateContext)` runs after `start(ctx)` and
   repeats when the manifest sets `refresh_interval`. It can await I/O and
   update the app's state. Apps can also receive data through subscriptions.
2. **State** — `state()` returns a JSON-serialisable view model. The native
   dashboard and the API consume this; so do tests.
3. **Pixels** — `render(canvas, ctx: RenderContext)` is synchronous and
   draws the state at the requested size and render profile without I/O.
   The engine supplies `ctx.now` so rendering is deterministic.

The physical matrix and emulator consume the same rendered pixels. A
dashboard uses React widgets for `state()` and can also embed a pixel preview
through its App screen widget. [Plugin SDK](plugins.md) · [Dashboards](dashboards.md)

### Render sessions

The engine keeps one *render session* per `(app id, width, height, render
profile)`, reference counted by its consumers (a physical adapter, a display
target, a preview client). `Engine.attach_view` picks the app's native layout
for a display's profile or the scaled matrix fallback (ADR-14). A session:

- sleeps until the next frame boundary (`manifest.frame_interval`, aligned to
  wall-clock) or until the app calls `ctx.request_render()`;
- renders, compares with the previous frame, and publishes only on change;
- stops when its last consumer leaves. Other sessions, dashboard feeds or
  automation holds may keep the app itself running.

Fan-out to browser clients uses a per-client queue of size 1 that always holds
the newest frame: a slow tablet drops frames instead of growing memory.

A render exception is caught at the session boundary, logged, recorded in the
app's health status, and the display shows an error card; other sessions are
unaffected.

### Wire protocol (`/ws/display`)

Read-only. Query: `app` (optional app id; default is the display's active app),
`w`, `h` (optional preview size).

1. Server → text JSON `{"type":"hello","protocol":1,"width":128,"height":64,"app":"clock","brightness":100}`
2. Server → binary frames, each exactly `width*height*3` bytes, RGB888,
   row-major. Sent on connect (latest frame) and on every change.
3. Server → text JSON `{"type":"hello",…}` again when the app (for clients
   following the main display), the geometry or the brightness changes. The
   handler detaches from the old render session, attaches to the new one and
   sends the hello before its first frame. `?app=` previews do not follow app
   switches; `monitor=1` marks the management UI's own previews.

The main display's state (app, upright size, brightness) is one watched value
in the hub; each connection waits on it, so a switch costs nothing until it
happens.

At 128×64 a frame is 24 576 bytes; a clock sends one per second. No
compression or diffing until measurements say it is needed.

## 2. Display adapters

| Output | Notes |
|---|---|
| Virtual matrix | WebSocket fan-out to the HTML Canvas emulator |
| Headless | Writes PNG for `pixelhub render` |
| HUB75 | Optional `rpi-rgb-led-matrix` driver using `SetImage` and `SwapOnVSync` |
| Network devices | Display Protocol v1 over HTTP pull or WebSocket push. [Display protocol](display-protocol.md) |
| Browser dashboard | Streams app `state()` to React widgets. [Dashboards](dashboards.md) |

## 3. Technology compatibility assessment

Verified against upstream sources on 2026-11-28 unless marked otherwise.

| Topic | Finding | Consequence for PixelHub |
|---|---|---|
| Pi Zero 2 W | Supported by `hzeller/rpi-rgb-led-matrix`; slow only with rotation mappers on large displays | Baseline target stands; do rotation in Pillow before `SetImage` if needed |
| Pi 4 | Supported; needs a higher `--led-slowdown-gpio` | Expose `gpio_slowdown` in the display profile |
| Pi 5 | Upstream README is contradictory: RP1 support "added" (`--led-rp1-pio`) yet "not officially supported as of 2025/11" | Pi 5 HUB75 output is experimental. HDMI/browser output has no HUB75 driver dependency. Adafruit Piomatter is a possible second adapter |
| Python bindings | Not on PyPI. `pip install git+https://github.com/hzeller/rpi-rgb-led-matrix`; build moved to scikit-build-core + CMake in Feb 2026; `requires-python >=3.11` | Installer builds it into the venv. Python floor is **3.11** (Raspberry Pi OS Bookworm). 3.13 (Trixie) with the bindings is unverified |
| Building on Zero 2 W | Source build can exhaust tmpfs/RAM | Installer sets `TMPDIR` to disk, `MAX_JOBS=1`, and adds temporary swap |
| Bonnet/HAT | `adafruit-hat` mapping; `adafruit-hat-pwm` after the GPIO4–GPIO18 solder mod; 64×64 panels need the address-E pad bridged | Document in the wiring guide |
| Privileges | Library needs root at init, then drops to `daemon`; refuses to start with `snd_bcm2835` loaded | See §6 |
| Waveshare P2.5 64×64 | 1/32 scan, E line; defaults reported to work; driver IC unverified (try `FM6126A` if dark); ~4 A at 5 V per panel worst case | Two panels: 5 V 8–10 A supply. `panel_type` is configurable |
| Licence | Library is GPL-2.0-or-later; PixelHub is MIT | Import it only as an optional, separately installed dependency. Never vendor it. Any image that bundles it must meet GPL terms |
| Beads | `npm i -g @beads/bd` (1.3.4), Dolt-backed, JSONL export enabled for git visibility | Development-only tool |

Not yet verified, and not claimed: memory, CPU and start-up figures on real
hardware (ticketed in Phase 3), and current terms of every catalogue data
source (checked per integration in Phase 4).

## 4. Decisions

- **ADR-1 Modular monolith, single process.** Targets hosts with 512 MB and
  keeps installation and operation in one service. Revisit if a driver needs
  process isolation (see §6).
- **ADR-2 Server-side framebuffer, raw RGB over WebSocket.** One renderer for
  hardware and emulator. Cost: ~25 kB per changed frame at 128×64, acceptable
  on a LAN.
- **ADR-3 Own BDF bitmap font renderer** rather than TrueType. LED text must be
  pixel-exact; BDF glyphs are tiny and cacheable. Bundled fonts must be
  permissively licensed and carry their notices.
- **ADR-4 State and pixels are separate app outputs.** Enables the native
  dashboard without stretching a 128×64 image.
- **ADR-5 Trusted local plugins only.** A plugin is ordinary Python running
  with PixelHub's privileges. It is *not* sandboxed and the docs say so. A
  future registry distributes metadata and signed archives; installation stays
  an explicit local action.
- **ADR-6 Frontend built ahead of time.** `vite build` output is packaged into
  the wheel; devices need no Node.js. Build output is not committed.
- **ADR-7 Application settings are configured in the web UI** (revised in
  Phase 2). Set the listen address, port and data directory with `--host`,
  `--port` and `--data-dir` (or `PIXELHUB_HOST`, `PIXELHUB_PORT`,
  `PIXELHUB_DATA_DIR`). `--user` and `--allow-root` control HUB75 startup
  privileges. `PIXELHUB_FIXED_TIME` supplies a fixed clock for tests.
  Display geometry, apps and their configs, rotation, location, time zone,
  units and credentials live in one SQLite file in the data directory, are
  validated with Pydantic on save and on load, and are applied live. Bad
  stored values fall back to defaults with a reported problem instead of
  stopping the service. Local plugins load from `<data_dir>/plugins` by
  convention. The Phase 1 TOML/env configuration was removed.
- **ADR-8 Passwordless management and scoped display access.** The UI opens
  or reuses a management session with a same-origin JSON
  `POST /api/session` and an empty object. The server stores only hashes of
  random session tokens and sets an `HttpOnly`, `SameSite=Strict` cookie.
  JSON writes reject cross-origin browser requests. Optional first-run
  location and time preferences use the normal settings API. A session can
  mark those preferences complete with `POST /api/setup` and `{}`. Migration
  removes the old admin password hash and keeps existing installations set up.
  Public display clients do not automatically create management sessions.
  Device pairing, scoped push keys and dashboard links keep their separate
  grants. The display stream, frame and basic health endpoints stay public.
- **ADR-9 The scheduler owns the main display** (revised in Phase 5).
  Precedence: critical event > diagnostics > event interruption > manual pin >
  night mode's quiet app > first matching schedule rule > default playlist or
  app > idle (first enabled app, else the clock). Layers below interruptions
  are the *base*; when an interruption ends the display shows what the base
  says then, which is exactly what was showing unless the schedule moved on. A
  manual choice pins until the next schedule boundary (or "resume schedule"):
  it sticks while someone looks, and the schedule is back by itself tomorrow.
  The scheduler sleeps until its next deadline (step, boundary, interruption
  end, brightness step) or a poke, uses the injected clock, reports a `reason`
  for what is shown, and only announces; the hub persists settings. Rule times
  are wall-clock times in the configured zone (cron's rule for DST gaps).
- **ADR-10 Rotation is a mounting property.** `display.width/height` describe
  the panel as wired; apps render upright at the logical size (swapped for
  90/270°) and emulators show that image; a hardware adapter turns frames to
  the panel with `to_panel`.
- **ADR-11 Events are typed and rate-limited by the scheduler.** Apps raise
  `AppEvent`s through `AppContext.emit_event`; integrations post the same
  model to `POST /api/events`. Owner-defined triggers (first match wins) map
  events to an app or the built-in alert screen with hold, cap, cooldown,
  debounce and night-mode quietness; higher priority preempts, others queue
  (bounded, priority then age). Apps a trigger listens to run in the background
  (`Engine.keep_running`). See [automation.md](automation.md).
- **ADR-12 Brightness is scheduled, the setting is the fallback.** A step
  schedule by time or sunrise/sunset (NOAA equations computed locally, no
  network or dependency) and night mode set the effective brightness that
  adapters and display clients receive; the stored display brightness is used
  when no schedule applies.
- **ADR-13 Display targets; `main` stays the scheduler's display.** Every
  display PixelHub manages is a target: `main` (the display settings, the
  HUB75 panel and `/display/matrix`, driven by the scheduler; only its name and
  group are new and stored under `main_target`), paired network `device`s and
  `virtual` displays (table `targets`). A non-main target follows the main
  display's app, shows one app, or steps through an automation playlist with
  the scheduler's `Rotation` (per-target schedule rules could be added as a
  further assignment kind). Brightness follows the main display unless set.
  Device telemetry is memory-only; settings changes bump a per-device
  `config_version`. Migration 3 adds the tables and changes nothing an
  existing install has.
- **ADR-14 Render profiles with an integer-scaled fallback.** Apps declare
  native layouts in `manifest.profiles` (`matrix` required; `eink`, `colour`)
  and read `ctx.profile`/`ctx.capabilities`. A display without a native
  layout gets the matrix layout rendered at `size // k` (largest `k` keeping
  at least 128×64 and the app's minimum), nearest-neighbour upscaled and
  centred; on e-paper lit pixels become black ink on white (threshold at a low
  grey level so dim LED art survives, optional ordered dithering); mono and
  grey emissive screens keep lit pixels lit. Scalable type (IBM Plex Sans, OFL)
  is used only by non-matrix layouts (`Canvas.scaled_text`), crisp 1-bit on
  e-paper. `manifest.suits` marks recommendations; nothing is ever blocked.
- **ADR-15 Device auth separate from the management API.** Devices use
  `/api/device/v1` with per-device bearer tokens (`phd1_…`, SHA-256 stored,
  shown to the device once, revocable), obtained by pairing: a device
  registers (rate limits, caps, expiry) and shows a code that the user
  enters in Devices. Device endpoints ignore cookies and CSRF; management
  endpoints ignore bearer tokens, so a device token reaches nothing else.
  Plain HTTP on the LAN is the default and its limits are documented
  ([devices.md](devices.md)); TLS works unchanged behind a proxy. Devices keep
  HTTP when PixelHub's own HTTPS (ADR-18) is on.
- **ADR-16 Push data through the provider manager; MQTT with paho in a thread.**
  MQTT topics, Home Assistant entities and webhooks are `PushProvider`s: the
  `ProviderManager` runs their `listen()` while a key is subscribed instead of
  polling `fetch()`, so they share keys, reference counting, last-known-good
  snapshots, `stale_after`, status, backoff, simulation and the providers API
  with polled sources, and apps read them with `Freshness` like any other.
  Apps keep a `SourceRef` in their config and call `ctx.subscribe_source(ref)`;
  the hub's `Integrations` service resolves it with the owner's connection
  settings. One MQTT client per process uses `paho-mqtt` 2.x with its network
  loop in its own thread, bridged to asyncio with `call_soon_threadsafe` and a
  bounded inbox: it works on every event loop (aiomqtt needs `add_reader`, which
  the Windows proactor loop lacks) and adds one small dependency; reconnects use
  our own jittered backoff. The optional bundled broker is amqtt (in-process,
  memory only), chosen after an evaluation recorded in [mqtt.md](mqtt.md);
  both are optional extras (`pixelhub[mqtt]`, `pixelhub[broker]`) imported
  lazily, and installed in the Docker image. Apps that need every packet use
  `ctx.watch_topics()` with a callback or bounded async queue. The MQTT
  connection shares each topic filter across watches, and the engine closes
  an app's watches on stop. Home Assistant uses a small WebSocket client on
  `wsproto` (already a dependency) through the SSRF guard.
  Owner-written mappings use a small parsed extraction language, never `eval`
  ([custom-sources.md](custom-sources.md)). [MQTT streams in the SDK](plugins.md#mqtt-streams-every-message-on-a-topic-filter)

- **ADR-17 App actions and per-app storage.** Controls an app offers (Start,
  Pause, Play, speed) are manifest `actions` with an optional `when` state key
  and an optional display `input`, run by `async on_action(action_id, ctx)`. The
  engine routes them to the running instance, holding the app running for the
  action if no display shows it, one at a time per app; the hub rate-limits
  them (burst 10, 2/s per app) and logs `app.action`. Unhandled display input
  falls back to the first available action bound to it, so input and actions
  are one mechanism, not two. Settings stay settings: the earlier
  "command field" workaround is gone, and removed fields are dropped on load
  (`drop_fields`). What actions change lives in `ctx.storage`: one
  `AppStorage` per app for the process lifetime (it survives instance
  replacement on a settings save), JSON values with caps (16 KiB per value,
  256 KiB and 200 keys per app), written to table `app_data` (migration 4) in
  one transaction a minute after the first change, on app stop and at
  shutdown, so frequent writes cost the SD card one write a minute. `ctx.cache`
  is a capped (32 MiB, oldest first) per-app directory under
  `<data_dir>/cache`. Settings backups omit app storage and cache files.
- **ADR-18 Optional HTTPS in the same process; HTTP always on.** A second
  uvicorn server serves the same ASGI app over TLS in the same event loop with
  `lifespan="off"` and no signal capture, so it starts, moves port, reloads a
  renewed certificate (`SSLContext.load_cert_chain` on the live context) and
  stops without touching HTTP or the hub (hot-applied; only a port below 1024
  after privileges were dropped needs a restart, and the socket for one is
  opened before the drop). Certificates use the `cryptography` package as the
  optional `tls` extra (wheels for x86-64, arm64 and armv7; in the Docker
  image), imported lazily, rather than shelling out to `openssl` (version and
  platform differences, absent on Windows, and import validation needs a
  library anyway). Generated mode is a local CA with name constraints (local
  names, private and loopback addresses only) issuing a 397-day server
  certificate, renewed 30 days before expiry and re-issued when names change.
  No HSTS: HTTP stays available for displays and untrusting devices; devices
  keep HTTP (their firmware cannot verify certificates). Keys are `0600`,
  write-only through the API and never in backups.

- **ADR-19 Browser dashboards read state, are private by default, and keep their
  catalogue in the browser.** Dashboards (`pixelhub.dashboards`, table
  `dashboards`, migration 5) are grids of React widgets fed by app `state()` over
  `/ws/dashboard`, never frames (apps without a widget use the App screen
  widget, a server render at the widget's size). One feed per source holds the
  app running (`Engine.hold`, reference counted with render sessions), polls
  `state()` on redraw requests and every 2 s, at most once a second, and sends
  changes only; viewers keep the newest message per source. Because state can
  be personal (messages, home entities, host figures), dashboards are private:
  the session cookie (same origin), or a per-dashboard display link token
  (SHA-256 stored, shown once, revocable, read-only unless issued with control),
  or an explicit "public on my network" mode that removes the system source and
  keys apps mark `sensitive_state`. Secret-looking keys are removed from every
  state. The widget catalogue lives in the frontend; the server validates shape,
  bounds and app ids only. See [dashboards.md](dashboards.md).

- **ADR-20 Community plugin distribution.** The [registry design](plugin-registry.md)
  separates signed catalogue metadata from explicit, local installation.
  Server startup and the existing plugin loader remain offline.

## 5. Data and offline behaviour (Phase 4 design constraints)

Providers own all network access: one HTTPX client, per-provider timeout,
rate limit, exponential backoff with jitter, Pydantic validation, and a shared
in-memory cache with a `fetched_at` stamp. Apps receive snapshots carrying
their age and render a stale marker past a per-provider threshold. Missing data
is shown as missing, never invented. Every provider ships a deterministic
simulated source for development and tests.

## 6. Security and privileges

- Default bind is `127.0.0.1`; the Pi installer opts in to LAN binding.
- **Trust the network.** Anyone who can reach the server can start a
  management session (ADR-8). Keep guest devices and untrusted networks
  away from both listeners. The session cookie, JSON and origin checks help
  against cross-origin browser writes. They do not limit direct access.
  Where needed, restrict host names and require authentication at a reverse
  proxy with direct server access blocked.
- The data directory is `0700` and the database `0600`. Stored API credentials
  are write-only through the API and excluded from settings backups. They
  are unencrypted on disk, so protect the data directory and any copies.
- User-supplied URLs (custom JSON sources, Phase 5) pass an SSRF guard;
  templates are a restricted expression language, never `eval`.
- **HUB75 privileges (Phase 3, implemented; unverified on hardware).** The
  matrix library must start as root. Its own privilege drop goes to `daemon`,
  keeps root's supplementary groups and ignores failures, so PixelHub turns it
  off (`drop_privileges=False`) and drops itself (`pixelhub.privileges`):
  systemd starts `pixelhub run --user pixelhub` as root with a small
  capability set; PixelHub opens the store *acting as* `pixelhub` (effective
  ids only, so every file belongs to that user), binds the socket, starts the
  driver, then calls `setgroups`/`setresgid`/`setresuid` and checks that root
  cannot be regained before serving. Started as root without `--user`, it
  refuses to start the driver rather than stay root (`--allow-root` overrides).
  Because the driver cannot be restarted after the drop, driver options apply
  on the next start ("restart required" in the UI). Installs without a panel
  run as `pixelhub` from the start. If this proves fragile on hardware, the
  fallback is still a small root helper process fed frames over a pipe.
  The driver calls `exit()`/`abort()` on some configuration errors, so
  PixelHub validates those inputs first (mapping names, parallel chains,
  colour order, root and sound-module checks); a crash inside the driver
  would still take the service down, and systemd restarts it.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Matrix library is in low-maintenance mode and its Python build changed recently | The installer pins an upstream commit. The emulator has no driver dependency |
| Pi 5 HUB75 support unsettled | Mark experimental; evaluate Piomatter adapter in Phase 3 |
| Memory on Zero 2 W (FastAPI + Pillow + providers) | Lazy-import heavy optional modules (e.g. Skyfield); measure on hardware before claiming targets |
| GPL boundary | Optional dependency, no vendoring, documented |
| "Real-time" data that is not free (F1 live timing, Darwin, market data) | Verify per integration; label subscription-only sources |
| Plugin code runs with service privileges | Trusted-only, clearly documented; least-privilege service user |

## 8. MVP and order of work

**MVP (Phase 1):** `pixelhub run` on a laptop serves `/display/matrix`, a
pixel-accurate 128×64 LED emulator showing a live clock, with tests and CI.

Order (Beads epic `ph-th7`): scaffold → config → canvas & fonts → plugin SDK →
engine & adapters → clock → test patterns → API/WS/CLI → emulator frontend →
controls & reconnect → e2e → CI → docs. Later phases are tracked as epics
`Phase 2`–`Phase 6`; run `bd ready` for the current queue.
