# PixelHub architecture

Status: accepted for Phase 1 · Last reviewed: 2026-11-28

PixelHub is a local-first information display platform. One small Python
process renders interchangeable applications to a HUB75 LED matrix, to a
browser-based virtual matrix, or to a native web dashboard.

## 1. Shape of the system

A modular monolith: one asyncio process, one SQLite file (from Phase 2), no
broker, no containers. The baseline target is a Raspberry Pi Zero 2 W
(512 MB), so every component must justify its memory.

```
            ┌──────────────── data providers (Phase 4) ───────────────┐
            │ shared cache · timeouts · backoff · freshness stamps    │
            └───────────────────────────┬─────────────────────────────┘
                                        │ snapshots (never in render path)
 ┌───────────┐  manifest + config  ┌────▼─────┐   state (JSON-able)
 │ registry  ├────────────────────►│   apps   ├──────────────────────┐
 └───────────┘                     │ (plugins)│                      │
                                   └────┬─────┘                      │
                              render(canvas, ctx)                    │
                                   ┌────▼─────┐   RGB frame    ┌─────▼──────┐
        scheduler (Phase 2+) ─────►│  engine  ├───────────────►│  adapters  │
        picks app per display      │ sessions │                │ hub75      │
                                   └──────────┘                │ virtual(WS)│
                                                               │ headless   │
 FastAPI: REST (read-only in Phase 1) · WebSocket · static UI  │ dashboard  │
                                                               └────────────┘
```

### Responsibilities

| Module | Responsibility | Must not |
|---|---|---|
| `pixelhub.sdk` | Public plugin API: `AppPlugin`, `AppManifest`, `RenderContext`, `Canvas`, `HealthStatus` | Import anything from `engine`, `displays`, `api` |
| `pixelhub.render` | `Canvas` (Pillow `RGB` image, integer coordinates, no anti-aliasing), BDF bitmap fonts, palettes | Do I/O beyond loading bundled assets |
| `pixelhub.registry` | Discover and validate built-in and locally installed plugins | Fetch code from the network |
| `pixelhub.engine` | Render sessions, frame scheduling, change detection, fan-out | Know about HTTP or hardware |
| `pixelhub.displays` | `DisplayAdapter` implementations | Know about apps |
| `pixelhub.providers` (Phase 4) | External data with shared caching and freshness | Be called from `render()` |
| `pixelhub.scheduler` (Phase 2+) | Which app each display shows: manual, rotation, schedules, interruptions | Render |
| `pixelhub.config` | Typed settings: defaults → TOML file → `PIXELHUB_*` env | — |
| `pixelhub.store` (Phase 2) | SQLite persistence for settings changed in the UI | — |
| `pixelhub.api` | FastAPI app factory, REST, WebSocket, static assets | Contain rendering or business logic |
| `frontend/` | React + TypeScript + Tailwind; emulator, display pages, management UI | Be required at runtime as Node |

### The app contract

An app is a class with a manifest and three concerns kept apart:

1. **Data** — `async update(ctx)` may await providers and stores a small state
   object. It is driven by the manifest's `refresh_interval`, never by frames.
2. **State** — `state()` returns a JSON-serialisable view model. The native
   dashboard and the API consume this; so do tests.
3. **Pixels** — `render(canvas, ctx)` is synchronous, does no I/O, and draws
   the current state at whatever resolution it is given. `ctx.now` is injected
   so rendering is deterministic.

Apps never see an adapter. The same `render()` output goes to the physical
matrix and the emulator, so the emulator is pixel-identical by construction.
Dashboard mode does **not** upscale the framebuffer: it renders `state()` with
real web components.

### Render sessions

The engine keeps one *render session* per `(app id, width, height)`, reference
counted by its consumers (a display profile, a physical adapter, a preview
client). A session:

- sleeps until the next frame boundary (`manifest.frame_interval`, aligned to
  wall-clock) or until the app calls `ctx.request_render()`;
- renders, compares with the previous frame, and publishes only on change;
- stops when its last consumer leaves, so idle apps cost nothing.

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
3. Server → text JSON `{"type":"hello",…}` again if geometry or app changes.

At 128×64 a frame is 24 576 bytes; a clock sends one per second. No
compression or diffing until measurements say it is needed.

## 2. Display adapters

| Adapter | Phase | Notes |
|---|---|---|
| Virtual matrix | 1 | WebSocket fan-out to the HTML Canvas emulator |
| Headless | 1 | Writes PNG; used by golden-image tests and `pixelhub render` |
| HUB75 | 3 | `rpi-rgb-led-matrix` via `SetImage` + `SwapOnVSync`; optional dependency |
| Native dashboard | 5 | Streams app `state()`; rendered by React widgets |

## 3. Technology compatibility assessment

Verified against upstream sources on 2026-11-28 unless marked otherwise.

| Topic | Finding | Consequence for PixelHub |
|---|---|---|
| Pi Zero 2 W | Supported by `hzeller/rpi-rgb-led-matrix`; slow only with rotation mappers on large displays | Baseline target stands; do rotation in Pillow before `SetImage` if needed |
| Pi 4 | Supported; needs a higher `--led-slowdown-gpio` | Expose `gpio_slowdown` in the display profile |
| Pi 5 | Upstream README is contradictory: RP1 support "added" (`--led-rp1-pio`) yet "not officially supported as of 2025/11" | Treat as **experimental** for HUB75. Pi 5 is fully supported for HDMI/browser output. Adafruit Piomatter is a possible second adapter |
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

- **ADR-1 Modular monolith, single process.** Fits 512 MB; simple to install
  and reason about. Revisit only if a driver needs process isolation (see §6).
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
- **ADR-7 TOML + env for boot configuration; SQLite for UI-edited settings**
  (Phase 2). Boot config is validated at start-up and fails loudly.
- **ADR-8 Phase 1 API is read-only.** Mutating endpoints arrive with
  authentication in Phase 2, not before. Preview of other apps is a read-only
  WebSocket parameter.

## 5. Data and offline behaviour (Phase 4 design constraints)

Providers own all network access: one HTTPX client, per-provider timeout,
rate limit, exponential backoff with jitter, Pydantic validation, and a shared
in-memory cache with a `fetched_at` stamp. Apps receive snapshots carrying
their age and render a stale marker past a per-provider threshold. Missing data
is shown as missing, never invented. Every provider ships a deterministic
simulated source for development and tests.

## 6. Security and privileges

- Default bind is `127.0.0.1`; the Pi installer opts in to LAN binding.
- Display clients are read-only. Management endpoints (Phase 2) require
  authentication; credentials live in the data directory with `0600`
  permissions.
- User-supplied URLs (custom JSON sources, Phase 5) pass an SSRF guard;
  templates are a restricted expression language, never `eval`.
- **HUB75 privilege risk.** The matrix library must initialise as root and then
  drops to `daemon`, after which the process cannot bind low ports or write
  root-owned files. Phase 3 plan: start as root via systemd, open the listening
  socket and data directory first (owned by a `pixelhub` user), initialise the
  matrix, then drop privileges. If that proves fragile, move the driver into a
  small helper process fed frames over a pipe — the adapter boundary makes this
  a local change.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Matrix library is in low-maintenance mode and its Python build changed recently | Adapter isolates it; installer pins a known-good commit; emulator path never needs it |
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
