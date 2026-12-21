# PixelHub

Run **55 display apps** on one local server. Put train times on a hallway LED
matrix, a morning paper on the kitchen e-paper screen and a growing island
village on a desk display. Give each screen its own schedule or have them
follow the same one.

[Quick start](#quick-start-no-hardware) · [All 55 apps in pictures](docs/apps.md) · [Choose a display](docs/devices.md) · [Plan a week](docs/automation.md#weekly-planner) · [Documentation](docs/README.md)

| [Track a flight](docs/aircraft.md) | [Tidevale](docs/tidevale.md) | [Weather radar](docs/radars-sports.md) |
|:---:|:---:|:---:|
| ![Simulated flight from Bengaluru to London on a route map](tests/golden/track_air_colour_800x480.png) | ![Tidevale’s three islands with an autumn forest and fishing village](docs/images/tidevale.png) | ![Simulated radar returns over London](tests/golden/weather_radar_800x480.png) |
| [**Living city**](docs/living-city.md) | [**Race telemetry**](docs/iracing.md) | [**Pixel pets**](docs/pets.md) |
| ![Neon Alley reflected in the wet street](tests/golden/city_alley_800x480.png) | ![Simulated iRacing display with gear, fuel and lap times](tests/golden/iracing_dash_800x480_colour.png) | ![Miso the pixel cat at sunset](tests/golden/pets_800x480.png) |

These are software renders. **SIM** marks simulated readings and fictional worlds.

PixelHub fetches data once and draws it for each screen. Manage apps,
devices and playlists in your browser. Settings stay on your server in
SQLite. You can start with a virtual display and add hardware later.

![Home dashboard with simulated London weather, world clocks, daylight and a five-day forecast](docs/images/dashboard-home.png)

## Status

PixelHub is in early development. The browser and virtual devices let you
try the display software before using a physical panel.

| Area | Current status |
|---|---|
| Server and management | First-run setup, live previews, app settings and actions, diagnostics, optional HTTPS, and settings backup and restore. [Configuration](docs/configuration.md) · [HTTPS](docs/https.md) |
| Automation and integrations | Playlists, time and sunrise/sunset rules, brightness, night mode, and event takeovers with optional advance notice. MQTT, Home Assistant, custom data sources and scoped push keys. [Automation](docs/automation.md) · [MQTT](docs/mqtt.md) · [Custom sources](docs/custom-sources.md) |
| Browser displays | Virtual LED matrix, device emulator, and dashboards with templates, a page designer and revocable display links. [Devices](docs/devices.md) · [Dashboards](docs/dashboards.md) |
| Raspberry Pi and HUB75 | Optional driver, native installer and systemd units. The driver integration has tests with a stand-in. Physical Pi and panel operation and Pi Zero 2 W performance remain unverified. [Raspberry Pi](docs/raspberry-pi.md) |
| ESP32 network displays | Display Protocol v1 server and Python virtual device. Firmware targets cover CrowPanel 5.79-inch e-paper, CrowPanel 5-inch HMI, three ESP32-S3 HUB75 configurations and [two OLED boards](docs/additional-displays.md). Firmware builds and host tests exist. Physical boards remain unverified. [Firmware](docs/firmware.md) · [Display protocol](docs/display-protocol.md) |
| Sim Bridge | The Windows companion can send iRacing, Forza Motorsport and Microsoft Flight Simulator telemetry. The iRacing dashboard, Flight Simulator app and synthetic replay are available. Live simulator connections remain unverified. [Sim Bridge](docs/sim-bridge.md) · [Flight simulators](docs/flight-sim.md) |

See the [changelog](CHANGELOG.md) for changes and
[Beads](docs/development.md#tracking-work-with-beads) for current work.

## Included apps

[Browse the illustrated catalogue](docs/apps.md) to see each app on an 800 × 480 display. Select an app name for its setup guide.

| Category | Apps |
|---|---|
| Time and utilities | [Clock, World clocks, Word clock and Time progress](docs/time-apps.md), [Agenda](docs/agenda.md), Countdown, Timers (including Pomodoro), Message board, Sun & moon |
| Weather and aviation | [Weather](docs/sky.md#weather), [Weather radar and Marine radar](docs/radars-sports.md), [Mountains](docs/mountains.md), [Air quality](docs/air-quality.md), [airport METAR/TAF](docs/sky.md#airport-weather), [Aircraft overhead and track-a-flight](docs/aircraft.md), [Airport board](docs/sky.md#airport-board) |
| Radio and space | [Space](docs/space.md), [HF conditions](docs/sky.md#hf-conditions), [Radio activity](docs/radio-activity.md), [Satellite passes](docs/sky.md#satellite-passes), and receive-only APRS, Meshtastic and experimental MeshCore. [Radio apps](docs/radio.md) |
| Living worlds and artwork | [Tidevale](docs/tidevale.md), [Pixel pets and Living aquarium](docs/pets.md), [Pixel studio](docs/studio.md), [Living city](docs/living-city.md), [Animations](docs/patterns.md#animations) |
| Transport | [Journey tracker](docs/journey.md), [UK rail departures](docs/transport.md#uk-rail-departures) (Rail Data Marketplace key), [TfL status and arrivals](docs/transport.md#tfl-status-and-arrivals), [GTFS Realtime transit departures](docs/transport.md#transit-departures) |
| Sport and simulation | [Sports match centre](docs/journey.md#sports-match-centre), [Formula 1](docs/racing.md) (unofficial, with historical replay), [iRacing](docs/iracing.md), [Forza Motorsport](docs/forza.md), [Fitness](docs/fitness.md), [Flight Simulator](docs/flight-sim.md) |
| Home and entertainment | [Shopping list, bins and budget](docs/household.md), [Gaming, PC telemetry and Media centre](docs/entertainment.md) |
| Data and diagnostics | [Now playing](docs/music.md), [Markets](docs/markets.md), [AI usage](docs/ai-usage.md), [Energy](docs/energy.md), [Uptime and infrastructure](docs/infrastructure.md), [Wake-on-LAN](docs/wake.md), [Dashboard tiles](docs/custom-sources.md#dashboard-tiles) for custom data, [News & feed ticker](docs/feeds.md) (RSS, Atom and Hacker News), [Daily newspaper](docs/newspaper.md), [Test pattern](docs/patterns.md#test-pattern) |

Organise a [floor plan and display groups](docs/fleet.md), set up [touch and button controls](docs/interactive-displays.md) or follow the hub with the [desktop companion](desktop/README.md). Start an optional [annual recap](docs/fleet.md#pixelhub-wrapped) from the main Overview.

Use **Devices → Build panorama** to span a [Living city scene](docs/living-city.md)
across two to four matching colour screens. In **Dashboards**, align and move
widgets together, [exchange layouts](docs/marketplace.md) and assign a page
to a group of browser screens. [Automation](docs/automation.md) covers schedules,
sunrise, sunset and weather interruptions.

Data apps can use simulated data for previews. Source requirements, limits
and attribution are recorded in the [data source guide](docs/data-sources.md).

**Overview** offers quick controls for the selected screen. See [mobile setup](docs/mobile.md)
for installation, location and optional morning and evening schedules. Open the
[weekly planner](docs/automation.md#weekly-planner) for date ranges, shared rule
presets and a preview of which rule takes priority. The [layout marketplace](docs/marketplace.md)
works offline and can also load public collections on request.

## Quick start (no hardware)

To run PixelHub in Docker on a NAS or home server, see the [Docker guide](docs/docker.md).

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

### Windows

Use [Docker](docs/docker.md) or follow the Linux instructions inside WSL.
CI checks native startup and the health endpoint on Windows with Python 3.13.
To try it from a checkout in PowerShell,
run each of these commands in the project directory.

```powershell
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
uv run pixelhub run
```

The local HUB75 driver and the `--user` and `--allow-root` options require
a Linux service host. [Sim Bridge](docs/sim-bridge.md) is a separate Windows
application.

Then open <http://127.0.0.1:8080/>. Stop the service with Ctrl+C. If you
skipped the frontend build, the service still runs and every page explains how
to build the UI.

### First-run setup

Select **Try a display** or open [the local preview](http://127.0.0.1:8080/try).
Compare all 55 apps on five screen sizes, or choose **Play tour**. These
are still samples using simulated data. You can try them without hardware,
API keys or changes to your other displays.

![Trying Tidevale in a laptop browser with the LCD display selected](docs/images/try-display.png)

Set your location and time zone and choose **Finish**, or skip
this step and fill them in later under **Settings**. Choose a screen in the
header to see its preview, app settings and schedule.

**Use a trusted network only.** Anyone who can reach the management UI can
change settings without a password. Keep the default loopback address for
local use. Before sharing with other devices, restrict network access to
trusted clients. See [Security](SECURITY.md#scope-and-design-assumptions).

For a live window, choose **Try a display → Open live app** after setup.
For a floating, always-on-top window, start the [desktop companion](desktop/README.md).
To put multiple apps on one monitor, choose **Dashboards → Blank → Apps**,
place your apps and choose **Publish**.

For a separate schedule in your browser, open **Devices → Add virtual display**, choose **LED matrix
128×64**, name it **Hallway** and select **Create virtual display**. Choose the
screen in the header. Open **Applications → Living city** and save a scene
for that display. Assign it from **Overview**.

For real departures, open **Applications → UK rail departures**. Use **Set up
rail API key** to store the shared Rail Data Marketplace key. Return to the
app and save **WNT** for [Wandsworth Town](https://www.nationalrail.co.uk/stations/wandsworth-town/)
on that display.
In **Automation**, choose **Morning trains**, then **Weekend rule** and set
the weekend app to Weather. Choose **Save and apply**. The other screens
keep their own schedules. [Weekly planner](docs/automation.md#weekly-planner)

![Hallway overview with simulated trains on weekdays, weather at weekends and Living city each evening](docs/images/overview.png)

## Display pages

| URL | What it shows |
|---|---|
| `/` | Management and optional first-run preferences |
| `/try` | Simulated display samples, available before setup |
| `/display/matrix` (or `/display`) | Fullscreen virtual LED matrix showing the active app (public) |
| `/display/<app>` | The virtual matrix for a specific app, such as `/display/testpattern` |
| `/display/device/<id>` | Emulator for a managed display, with its own app or playlist, layout and orientation |
| `/display/dashboard` or `/display/dashboard/<id>` | The default dashboard or a specific dashboard. [Access options](docs/dashboards.md#access) |

![Virtual 128×64 LED display showing a simulated departure from Wandsworth Town](docs/images/led-rail.png)

The virtual matrix fits a spare monitor, tablet, TV or kiosk browser. Its
on-screen controls update the URL so you can bookmark your settings.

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

Example kiosk URL: `/display/matrix?controls=0&glow=1`. **Main display** builds these links for you.
Keyboard: `F` fullscreen, `G` grid, `S` screenshot, `+`/`-` zoom, `0` fit.

The virtual matrix receives the server's RGB framebuffer. Browser tests
check how the emulator displays those pixels.

### API

The web UI uses the JSON API, with interactive OpenAPI documentation at
`/api/docs` on a running instance. The display stream and basic display and
health endpoints are public and read-only. The UI opens a management session
automatically. Device pairing, push keys, dashboard links and Sim Bridge each
have dedicated access rules. [HTTP API](docs/api.md)

## Command line

```bash
uv run pixelhub run                              # serve on http://127.0.0.1:8080
uv run pixelhub run --host 0.0.0.0 --port 9000   # serve your LAN on another port
uv run pixelhub --data-dir /tmp/pixelhub run     # use a separate data directory
uv run pixelhub apps                             # list installed apps
uv run pixelhub render --app clock --out clock.png --at 2026-11-28T09:41:00Z
uv run pixelhub render --app weather --simulate --out weather.png
uv run pixelhub virtual-device --server http://127.0.0.1:8080 --profile eink-792x272
uv run pixelhub --help                           # every option
```

`render` writes one frame with the app's saved settings to a PNG without
starting a server. Override the dimensions with `--width` and `--height`.
Set a location in the web UI before rendering Weather, including in simulation.
`--data-dir PATH` and `--log-level debug|info|warning|error` go before the
command name.

## Configuration

Settings are made in the web UI and stored in a SQLite database in the data
directory. Set the listen address, port and data directory at startup with
flags or environment variables.

| Flag | Environment | Default |
|---|---|---|
| `--host` (on `run`) | `PIXELHUB_HOST` | `127.0.0.1` |
| `--port` (on `run`) | `PIXELHUB_PORT` | `8080` |
| `--data-dir` (before `run`) | `PIXELHUB_DATA_DIR` | `$XDG_DATA_HOME/pixelhub` or `~/.local/share/pixelhub` (Linux), `~/Library/Application Support/PixelHub` (macOS) |

The service listens on `127.0.0.1` by default. Use `--host 0.0.0.0` to let
phones and other screens on your trusted network reach it. Never expose
the service directly to the internet. The full
startup options include the Pi service user's privilege controls.
[Configuration](docs/configuration.md)

## Hardware

The reference build is a Raspberry Pi Zero 2 W, an Adafruit RGB Matrix Bonnet
and two 64×64 P2.5 panels (128×64 pixels, 320×160 mm). The Pi installer is
`sudo scripts/install.sh`. [Parts and wiring](docs/hardware.md) ·
[Raspberry Pi install](docs/raspberry-pi.md) · [HDMI kiosk](docs/kiosk.md)

Network displays pair by code and can follow the main display, a single app
or a playlist, or run their own weekly schedule. Try a profile in the device emulator or with the Python
virtual device before choosing a board. [Devices](docs/devices.md) ·
[Firmware and browser flasher](docs/firmware.md) · [Board catalogue](hardware/catalogue/README.md)

## Writing apps

Apps are Python classes with a manifest, a typed config model and a
`render(canvas, ctx)` method. PixelHub loads local plugins from the `plugins`
folder in the data directory and generates their settings forms from the
config model. Only install plugins you trust to run with the service's
permissions. [Plugin SDK and examples](docs/plugins.md)

## Documentation

Find setup, usage, hardware and contributor guides in the
[documentation index](docs/README.md).

## Contributing

Contributions are welcome. `make check` runs the backend checks. The
contributor guide covers setup and the development guide lists frontend and
end-to-end checks. [Contributing](CONTRIBUTING.md) ·
[Development](docs/development.md) · [Code of Conduct](CODE_OF_CONDUCT.md)

Report security issues privately. [Security policy](SECURITY.md)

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

ESP32 firmware binaries have board-specific licence terms. [Firmware licensing](firmware/LICENSING.md)
