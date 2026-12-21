# Configuration

Everything you would want to change — display size, brightness and rotation,
which apps run and their settings, playlists, schedules, event triggers,
night mode and the brightness schedule ([automation.md](automation.md)), location, time zone,
units and API credentials — is set in the web UI and stored
in one SQLite file. There are no configuration files to edit.

<img src="images/phone-setup.png" width="320" alt="First-run screen for location, time zone, units and the starter schedule">

Boot inputs choose where to listen, where to keep data and, for the Linux
HUB75 service, which user runs the process after the driver starts.

## Boot options

Each comes from its command-line flag, else its environment variable, else
the default.

| Flag | Environment | Default | Meaning |
|---|---|---|---|
| `--host` (on `run`) | `PIXELHUB_HOST` | `127.0.0.1` | Address to listen on. `127.0.0.1` keeps PixelHub private to this machine; `0.0.0.0` serves your LAN |
| `--port` (on `run`) | `PIXELHUB_PORT` | `8080` | TCP port |
| `--data-dir` (before the command) | `PIXELHUB_DATA_DIR` | see below | Database, plugins, cache and HTTPS material |
| `--user` (on `run`) | | none | When started as root: start the LED panel driver, then run as this user for good. The systemd service passes `--user pixelhub` |
| `--allow-root` (on `run`) | | off | Let the LED panel driver start while PixelHub stays root. Not recommended |

```bash
uv run pixelhub run --host 0.0.0.0 --port 8080
uv run pixelhub --data-dir /var/lib/pixelhub run
PIXELHUB_DATA_DIR=/srv/pixelhub uv run pixelhub run
```

`PIXELHUB_FIXED_TIME=2026-11-28T09:41:00Z` freezes the clock at that instant.
It exists for end-to-end tests and demos, and the service logs a warning when
it is set.

An invalid value (a port that is not a number, a data directory that cannot be
created, a database from a newer PixelHub) stops the command with a one-line
message and exit status 2.

## The data directory

Default location, per user:

| Platform | Default |
|---|---|
| Linux and other Unixes | `$XDG_DATA_HOME/pixelhub`, else `~/.local/share/pixelhub` |
| macOS | `~/Library/Application Support/PixelHub` |
| Windows | `%LOCALAPPDATA%\PixelHub` |

A system service should pass an explicit directory owned by its service user,
for example `--data-dir /var/lib/pixelhub` (the Raspberry Pi installer does
this; see [raspberry-pi.md](raspberry-pi.md)).

## LED panel

The HUB75 driver's options (wiring, panel size and chaining, GPIO slowdown,
panel chip, PWM timing, colour order) and colour correction are on the
Displays page under **LED panel**; [api.md](api.md#led-panel-hub75) lists
them with their ranges. They live in the database like every other setting.
The driver starts only while PixelHub starts (it needs root at that moment),
so changes other than brightness, rotation, colour and on/off show
"restart required", with a button that restarts the systemd service.

Contents:

| Path | What it is |
|---|---|
| `pixelhub.db` (+ `-wal`, `-shm`) | The SQLite database: settings, app configs, automation, credentials, management sessions |
| `cache/<app id>/` | Apps' cache files (`ctx.cache`, at most 32 MiB per app; safe to delete while PixelHub is stopped) |
| `plugins/` | Trusted local plugins, loaded at start-up (see [plugins.md](plugins.md)). Create it yourself |
| `tls/` | Only once HTTPS is used: the local CA, the server certificate and keys, an imported certificate (all `0600`; [https.md](https.md)) |

On Linux and macOS the directory is created with mode `0700` and the files
with `0600` (owner only). On Windows the directory inherits the ACLs of its
parent, which for `%LOCALAPPDATA%` is the user only.

### SD cards

PixelHub writes only when something changes: saving a setting, opening or
ending a session, or an app changing its stored state (a timer started, satellite elements
fetched). Apps' state (`ctx.storage`) is written in one batch at most a minute
after the first change, and when the app stops or PixelHub shuts down, never
per change. Events, app logs and system figures live in memory only. The database uses SQLite's write-ahead log with
`synchronous=NORMAL`, which avoids an fsync per write and never corrupts the
database on power loss (at worst the last change is lost).

## First-run setup

Open the management UI to choose your location and time zone, or skip these
preferences and set them in **Settings** later. The main display runs even
before you finish. On upgrade, PixelHub drops the old admin password hash.
Existing settings, service credentials and device pairings are preserved.

**Anyone who can reach management can change settings without a password.**
The web UI opens a session automatically. The session cookie and origin checks
help prevent unwanted requests from other sites. They cannot identify which
person is using PixelHub. Keep the default loopback address for local use.
For network access, limit both the HTTP and HTTPS ports to trusted clients.
Do not publish either port directly on the internet.

Device pairing codes and tokens, API keys, private dashboard display links
and integration credentials still work independently. See the
[session API](api.md#session) for scripts.

## Credentials

API keys for data services are stored in the same database. The API accepts
them but never returns them: the UI shows only that a key is set. They are not
included in backups. They are **not encrypted**; their protection is the
owner-only permissions on the data directory, the same as an SSH key in your
home directory. Anyone with root on the device, or a copy of the SD card, can
read them.

MQTT, the bundled broker and Home Assistant keep their passwords and token as
credentials with fixed names (`mqtt.password`, `mqtt.broker.password`,
`homeassistant.token`); custom HTTP sources name the credential a header
uses. Webhook tokens are stored only as SHA-256 hashes. The MQTT, Home
Assistant and custom source settings themselves are the `mqtt`,
`homeassistant` and `custom_sources` settings in the database (edited under
Settings; see [mqtt.md](mqtt.md) and [custom-sources.md](custom-sources.md)),
and are part of backups without the secrets.

## Displays and devices

Network displays, virtual displays and the main display's name are managed
under **Devices** and stored in the database (tables `targets` and
`device_tokens`; tokens only as SHA-256 hashes). What devices report (status,
signal, battery) is kept in memory only, so check-ins never write to the SD
card. mDNS discovery is off by default and needs the optional `mdns` extra.
See [devices.md](devices.md).

## Network and security

In **Settings → Network**, set the **public address** used in help text and
mDNS advertisements, for example `http://pixelhub.local:8080`. Leave it empty
to use the listen address or default route. In Docker, set the host address
explicitly so other devices receive a reachable address. This panel also
holds the optional **firmware flasher link** shown under Devices.

Under Settings → **Security · HTTPS**: optional HTTPS next to HTTP, with a
generated or imported certificate ([https.md](https.md)).

Successful `/api/health` checks and device polls are not written to the access
log (errors still are), so a display polling every few seconds does not bury
everything else.

## Backup and restore

Settings → Backup shows what a backup holds and what it never holds, then
downloads one JSON file (version 4) with: the display, LED panel, location and
time; automation (playlists, schedule rules, triggers, night mode, brightness
schedule); every app's enabled state and settings; every display target (name,
group, capabilities, settings, assignment); data source modes; MQTT, Home
Assistant and custom source settings; device discovery; the public address and
flasher link; published dashboard layouts, named browser screens and HTTPS settings.

Backups exclude management sessions and API credentials (including
the MQTT and broker passwords and the Home Assistant token); webhook tokens
(only their hashes are stored, and those are left out too: restored webhooks
need **New token** unless the same webhook exists on this install); device
tokens (restored devices pair again, see [devices.md](devices.md)); HTTPS
certificates and keys; and apps' saved state and cache (`ctx.storage`: running
timers, replay positions, saved satellite elements). App state is state, not
configuration: a backup restored elsewhere starts the apps afresh.

Restoring validates the whole file (each app's settings against that app's
schema, every integration section) before changing anything; apps that are not
installed are skipped and listed. Older backups restore too: version 1
playlists become "Default", and sections a version 1–3 backup does not have
(MQTT, Home Assistant, custom sources, discovery, network, HTTPS) are left as
they are and listed. The result also lists what to do next, such as
credentials that the restored settings refer to but that are not stored here.

To move everything, credentials included, stop PixelHub and copy the data
directory instead.
