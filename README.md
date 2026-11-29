# PixelHub

**Your world, one pixel at a time.**

PixelHub is a local-first information display platform. One small Python
service renders interchangeable apps (a clock, world clocks, countdowns,
kitchen and Pomodoro timers, a message board, sun and moon, animations,
weather, airport METAR/TAF,
aircraft overhead (online, no receiver needed, or from your own ADS-B
receiver), an airport arrivals and departures board, UK rail departures
(Rail Data Marketplace key), TfL line status and arrivals, satellite passes,
amateur-radio HF conditions, APRS, Meshtastic and (experimental) MeshCore,
all receive-only, Formula 1
(unofficial) with historical race replays, and an iRacing sim dash fed by the
[PixelHub Sim Bridge](docs/sim-bridge.md) on your gaming PC) to a HUB75 LED matrix
driven by a Raspberry Pi, mirrors the same frames pixel for pixel in any
browser on your network, and drives e-paper, LCD and LED screens on the network
through a small device protocol, each with its own layout or the LED layout
scaled up. No cloud service and no account.

You do not need any hardware to try it: the virtual matrix runs on a laptop.

![The virtual 128×64 LED matrix showing the clock](docs/images/matrix-clock.png)

## Status

PixelHub is early. Phases 1 and 2 are complete and Phase 3 is implemented
but not yet tried on real hardware; later phases are planned and nothing
below them should be assumed to exist yet.

| Phase | Scope | Status |
|---|---|---|
| 1 · Foundation | Plugin SDK, render engine, clock and test-pattern apps, read-only API and WebSocket stream, browser LED emulator, CLI, tests and CI | Done |
| 2 · Management interface | Web UI (works on a phone) with first-run setup and login, settings stored in SQLite, app catalogue with generated config forms and live preview, rotation scheduler, diagnostics, backup and restore | Done |
| 3 · Hardware | HUB75 adapter, Raspberry Pi installer and systemd service, HDMI kiosk guide, benchmark tool | Implemented, **not yet verified on a Pi or a panel**; Pi Zero 2 W performance not yet measured |
| 4 · Initial applications | Data provider framework wired in (live or simulated data, status in the UI); weather (Open-Meteo), METAR/TAF (AviationWeather.gov), HF conditions (NOAA SWPC), aircraft overhead (adsb.lol, local receiver, OpenSky) and satellite passes (CelesTrak, SGP4) apps. F1 still to come | In progress |
| 5 · Enhanced functionality | Named playlists, time-of-day schedules, event interruptions with priorities and cooldowns (announced first, if you like), night mode, brightness by time or sunrise/sunset ([automation](docs/automation.md)) | In progress |
| D1 · Universal displays (server) | Display targets (follow main, one app or a playlist), render profiles (matrix, e-paper, colour) with a scaled fallback, pixel encoders, the device protocol with pairing by code, pull and push, a Devices section, a device emulator for any profile and a Python virtual device ([devices](docs/devices.md)) | Implemented; **no firmware yet**, tested against the virtual device |
| 5 · Later | Native dashboard mode, Home Assistant/MQTT, custom data sources | Planned |
| 6 · Community | SDK template, plugin registry design, release packaging | Planned |

Work is tracked in [Beads](docs/development.md#tracking-work-with-beads)
(`bd ready` lists what is ready to pick up).

## Quick start (no hardware)

To run PixelHub in Docker on a NAS or home server instead, see
[docs/docker.md](docs/docker.md).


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

Then open <http://127.0.0.1:8080/>. Stop the service with Ctrl+C. If you
skipped the frontend build, the service still runs and every page explains how
to build the UI.

### First-run setup

The first start prints a one-time **setup code**, and the display shows it
too (open <http://127.0.0.1:8080/display/matrix> to see the virtual one):

```
WARNING pixelhub.core.hub: first-run setup: open http://127.0.0.1:8080/ and enter setup code K7QM-3XPA …
```

Enter it in the browser, choose the admin password, then set your location and
time zone. Everything else (display size, brightness, apps, schedules) is
configured in the web UI from then on, from a desktop or a phone. On a
headless machine the code is also in `setup-code` in the
[data directory](docs/configuration.md#the-data-directory).

![The management overview with the live display preview](docs/images/overview.png)

## Display pages

| URL | What it shows |
|---|---|
| `/` | The management UI (log in required) |
| `/display/matrix` (or `/display`) | Fullscreen virtual LED matrix showing the active app (no login) |
| `/display/<app>` | The same, for a specific app, e.g. `/display/testpattern` |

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

Example kiosk URL: `/display/matrix?controls=0&glow=1`. Displays → Display
pages in the UI builds these links for you.
Keyboard: `F` fullscreen, `G` grid, `S` screenshot, `+`/`-` zoom, `0` fit.

The browser receives the server's framebuffer unchanged, so the emulator shows
exactly what a physical panel will show; the end-to-end tests check this LED
by LED.

### API

The web UI is built on a documented JSON API: see [docs/api.md](docs/api.md)
(and `/api/docs` on a running instance). Display endpoints
(`/ws/display`, `/api/display`, `/api/display/frame.png`, `/api/health`)
are public and read-only; everything else requires logging in.

## Command line

```bash
uv run pixelhub run                              # serve on http://127.0.0.1:8080
uv run pixelhub run --host 0.0.0.0 --port 9000   # serve your LAN on another port
uv run pixelhub apps                             # list installed apps
uv run pixelhub render --app clock --out clock.png --at 2026-11-28T09:41:00Z
uv run pixelhub reset-password                   # forgot it? restart afterwards
uv run pixelhub virtual-device --server http://127.0.0.1:8080 --profile eink-792x272
uv run pixelhub --help                           # every option
```

`render` writes one frame of any app, with its saved settings, to a PNG
without starting a server (`--width`/`--height` render other sizes).
`--data-dir PATH` and `--log-level debug|info|warning|error` go before the
command name.

## Configuration

There are no configuration files: settings are made in the web UI and stored
in a SQLite database in the data directory. The only boot options are the
listen address, port and data directory, as flags or environment variables:

| Flag | Environment | Default |
|---|---|---|
| `--host` | `PIXELHUB_HOST` | `127.0.0.1` |
| `--port` | `PIXELHUB_PORT` | `8080` |
| `--data-dir` | `PIXELHUB_DATA_DIR` | `~/.local/share/pixelhub` (Linux), `~/Library/Application Support/PixelHub` (macOS), `%LOCALAPPDATA%\PixelHub` (Windows) |

The service listens on `127.0.0.1` by default. Use `--host 0.0.0.0` to let
phones and other screens on your network reach it, and complete first-run
setup straight away. Do not expose PixelHub directly to the internet. See
[docs/configuration.md](docs/configuration.md) for the data directory,
credentials, backups and security notes.

## Hardware

The reference build is a Raspberry Pi Zero 2 W, an Adafruit RGB Matrix Bonnet
and two 64×64 P2.5 panels (128×64 pixels, 320×160 mm). See
[docs/hardware.md](docs/hardware.md) for the parts list, power and wiring
notes, and [docs/raspberry-pi.md](docs/raspberry-pi.md) to install PixelHub
on the Pi (`sudo scripts/install.sh`) and drive the panel. The LED panel code
and installer are written from the driver's documentation and source and are
tested against a stand-in for the driver, but have not yet run on a real Pi
and panel. For an HDMI monitor or touchscreen, see [docs/kiosk.md](docs/kiosk.md).

## Writing apps

Apps are Python classes with a manifest, a typed config model and a
`render(canvas, ctx)` method. Local plugins are loaded from the `plugins`
folder in the data directory, and their settings appear in the web UI as a
form generated from the config model. See
[docs/plugins.md](docs/plugins.md) for a complete example. Plugins are trusted
code and are **not** sandboxed.

## Documentation

- [Architecture and decisions](docs/architecture.md)
- [Configuration and data directory](docs/configuration.md)
- [Browser dashboards: widgets, the designer, display links](docs/dashboards.md)
- [HTTP API](docs/api.md)
- [Optional HTTPS and trusting its certificate](docs/https.md)
- [Devices: network and virtual displays](docs/devices.md), the [display protocol](docs/display-protocol.md) and the [universal display plan](docs/universal-displays.md)
- [Docker](docs/docker.md)
- [Matrix design language](docs/design-language.md)
- [Writing plugins](docs/plugins.md)
- [Data providers](docs/providers.md) and [data sources, terms and attribution](docs/data-sources.md)
- [MQTT, the bundled broker and Home Assistant](docs/mqtt.md)
- [Custom sources, push keys, dashboard tiles and the feed ticker](docs/custom-sources.md)
- [Development](docs/development.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Hardware](docs/hardware.md)
- [Raspberry Pi install and LED panel](docs/raspberry-pi.md)
- [HDMI and touchscreen kiosk](docs/kiosk.md)
- [Benchmarks](docs/benchmarks.md)

## Contributing

Contributions are welcome: bug reports, app ideas, docs and code. Read
[CONTRIBUTING.md](CONTRIBUTING.md) to get set up (`make check` runs what CI
runs), and the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues
privately as described in [SECURITY.md](SECURITY.md).

## Inspiration

PixelHub's browser dashboards, page designer, push keys and calm takeovers were
inspired by [PhoneBox](https://ersinkoc.github.io/phonebox/) by Ersin KOÇ (MIT).
The ideas were re-implemented for PixelHub; no PhoneBox code or artwork is
included. See [docs/credits.md](docs/credits.md) for all credits.

## Licence

PixelHub is released under the [MIT licence](LICENSE). Bundled bitmap fonts
carry their own permissive licences
([details](src/pixelhub/render/fonts/README.md)).

The HUB75 driver PixelHub uses on a Raspberry Pi,
[rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix), is
GPL-2.0-or-later. It is an optional dependency that you install separately; it
is not bundled with or vendored into PixelHub.
