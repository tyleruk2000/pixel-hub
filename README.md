# PixelHub

**Your world, one pixel at a time.**

PixelHub is a local-first information display platform. One small Python
service renders interchangeable apps (a clock today; weather, aircraft
overhead, satellite passes and more on the roadmap) to a HUB75 LED matrix
driven by a Raspberry Pi, and mirrors the same frames pixel for pixel in any
browser on your network. No cloud service and no account.

You do not need any hardware to try it: the virtual matrix runs on a laptop.

![The virtual 128×64 LED matrix showing the clock](docs/images/matrix-clock.png)

## Status

PixelHub is early. Phase 1 is complete; later phases are planned and nothing
below "Done" should be assumed to exist yet.

| Phase | Scope | Status |
|---|---|---|
| 1 · Foundation | Plugin SDK, render engine, clock and test-pattern apps, read-only API and WebSocket stream, browser LED emulator, CLI, tests and CI | Done |
| 2 · Management interface | Web UI with login, settings stored in SQLite, app catalogue with config forms, rotation scheduler | In progress |
| 3 · Hardware | HUB75 adapter, Raspberry Pi installer and service, measured performance on a Pi Zero 2 W | Planned |
| 4 · Initial applications | Data provider framework; weather, aircraft, METAR/TAF, F1, satellite passes, radio conditions | Planned |
| 5 · Enhanced functionality | Native dashboard mode, multiple displays, interruptions, schedules, Home Assistant/MQTT, custom data sources | Planned |
| 6 · Community | SDK template, plugin registry design, release packaging | Planned |

Work is tracked in [Beads](docs/development.md#tracking-work-with-beads)
(`bd ready` lists what is ready to pick up).

## Quick start (no hardware)

You need [uv](https://docs.astral.sh/uv/) (it installs a suitable Python for
you; PixelHub needs Python 3.11 or newer) and, to build the web UI from
source, [Node.js](https://nodejs.org/) 22.18 or newer. Node is only needed on
the machine that builds the UI; devices that just run PixelHub do not need it.

### macOS and Linux

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # if you do not have uv yet
git clone https://github.com/tyleruk2000/pixel-hub.git
cd pixel-hub
make install            # uv sync --locked: creates .venv with all dependencies
make frontend-install   # npm ci in frontend/
make frontend-build     # builds the UI into src/pixelhub/web/static
uv run pixelhub run
```

### Windows (PowerShell)

`make` is not needed; these are the commands it runs.

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"   # if you do not have uv yet
git clone https://github.com/tyleruk2000/pixel-hub.git
cd pixel-hub
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
uv run pixelhub run
```

Then open <http://127.0.0.1:8080/display/matrix>. Stop the service with
Ctrl+C. If you skipped the frontend build, the service still runs and every
page explains how to build the UI.

## Display pages

| URL | What it shows |
|---|---|
| `/` | Landing page with a live preview (replaced by the management UI in Phase 2) |
| `/display/matrix` (or `/display`) | Fullscreen virtual LED matrix showing the active app |
| `/display/<app>` | The same, for a specific app, e.g. `/display/testpattern` |

![Phase 1 landing page](docs/images/landing.png)

The display page is meant for a spare monitor, tablet, TV or kiosk browser.
Every option below is optional, and changes made with the on-screen controls
are written back into the URL, so a configured view can be bookmarked.

| Parameter | Values | Default |
|---|---|---|
| `zoom` | `fit`, or CSS pixels per LED `1`–`64` | `fit` |
| `led` | `round`, `square` | `round` |
| `gap` | `1`/`0`: dark pitch between LEDs | `1` |
| `glow` | `1`/`0`: bloom around lit LEDs | `0` |
| `grid` | `1`/`0`: lines on 64-pixel panel edges | `0` |
| `brightness` | `0`–`100`, multiplied with the server's brightness | `100` |
| `controls` | `0` hides the control bar entirely (kiosk) | `1` |
| `w`, `h` | Framebuffer size requested from the server | server's |

Example kiosk URL: `/display/matrix?controls=0&glow=1`.
Keyboard: `F` fullscreen, `G` grid, `S` screenshot, `+`/`-` zoom, `0` fit.

The browser receives the server's framebuffer unchanged, so the emulator shows
exactly what a physical panel will show; the end-to-end tests check this LED
by LED.

### API

Phase 1 exposes a read-only API (interactive docs at `/docs`):

| Endpoint | Returns |
|---|---|
| `GET /api/health` | Service and per-app health |
| `GET /api/apps` | Installed apps, manifests and config JSON schemas |
| `GET /api/apps/<id>/state` | An app's current view model |
| `GET /api/display` | Display size, brightness and active app |
| `GET /api/display/frame.png?app=<id>` | The current frame as a PNG |
| `WS /ws/display?app=<id>&w=&h=` | Live RGB888 frames (protocol in [architecture.md](docs/architecture.md#wire-protocol-wsdisplay)) |

## Command line

```bash
uv run pixelhub run                          # serve on http://127.0.0.1:8080
uv run pixelhub run --host 0.0.0.0 --port 9000   # serve your LAN on another port
uv run pixelhub apps                         # list installed apps
uv run pixelhub render --app clock --out clock.png --at 2026-11-28T09:41:00Z
uv run pixelhub --help                       # every option
```

`render` writes one frame of any app to a PNG without starting a server
(`--width`/`--height` render other sizes). Every command takes
`--config PATH`, and `--log-level debug|info|warning|error` goes before the
command name.

## Configuration

Configuration is moving into the web UI in Phase 2. Until then, PixelHub reads
built-in defaults, then a TOML file, then `PIXELHUB_*` environment variables
(later sources win). Start from the annotated example:

```bash
cp pixelhub.example.toml pixelhub.toml   # picked up automatically from the working directory
```

The file is `--config PATH`, else `$PIXELHUB_CONFIG`, else `./pixelhub.toml`.
Nested keys use `__` in the environment, for example
`PIXELHUB_SERVER__PORT=9000` or `PIXELHUB_APPS__CLOCK__TIMEZONE=Europe/London`.
Invalid values stop PixelHub at start-up with a message naming the key.

The service listens on `127.0.0.1` by default. Set `server.host = "0.0.0.0"`
to let other devices on your network open the display. Phase 1 has no
authentication, which is why its API is read-only; do not expose PixelHub
directly to the internet.

For demos and tests, `PIXELHUB_FIXED_TIME=2026-11-28T09:41:00Z` freezes the
clock at that instant.

## Hardware

The reference build is a Raspberry Pi Zero 2 W, an Adafruit RGB Matrix Bonnet
and two 64×64 P2.5 panels (128×64 pixels, 320×160 mm). See
[docs/hardware.md](docs/hardware.md) for the parts list, power and wiring
notes. Driving real panels arrives in Phase 3; today the virtual matrix is the
display.

## Writing apps

Apps are Python classes with a manifest, a typed config model and a
`render(canvas, ctx)` method. Local plugins are loaded from `plugin_dirs`. See
[docs/plugins.md](docs/plugins.md) for a complete example. Plugins are trusted
code and are **not** sandboxed.

## Documentation

- [Architecture and decisions](docs/architecture.md)
- [Matrix design language](docs/design-language.md)
- [Writing plugins](docs/plugins.md)
- [Development](docs/development.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Hardware](docs/hardware.md)

## Contributing

Contributions are welcome: bug reports, app ideas, docs and code. Read
[CONTRIBUTING.md](CONTRIBUTING.md) to get set up (`make check` runs what CI
runs), and the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues
privately as described in [SECURITY.md](SECURITY.md).

## Licence

PixelHub is released under the [MIT licence](LICENSE). Bundled bitmap fonts
carry their own permissive licences
([details](src/pixelhub/render/fonts/README.md)).

The HUB75 driver PixelHub will use on a Raspberry Pi,
[rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix), is
GPL-2.0-or-later. It is an optional dependency that you install separately; it
is not bundled with or vendored into PixelHub.
