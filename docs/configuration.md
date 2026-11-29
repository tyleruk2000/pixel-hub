# Configuration

Everything you would want to change — display size, brightness and rotation,
which apps run and their settings, playlists, schedules, event triggers,
night mode and the brightness schedule ([automation.md](automation.md)), location, time zone,
units, API credentials, the admin password — is set in the web UI and stored
in one SQLite file. There are no configuration files to edit.

Boot inputs choose where to listen, where to keep data and, for the Linux
HUB75 service, which user runs the process after the driver starts.

## Boot options

Each comes from its command-line flag, else its environment variable, else
the default.

| Flag | Environment | Default | Meaning |
|---|---|---|---|
| `--host` (on `run`) | `PIXELHUB_HOST` | `127.0.0.1` | Address to listen on. `127.0.0.1` keeps PixelHub private to this machine; `0.0.0.0` serves your LAN |
| `--port` (on `run`) | `PIXELHUB_PORT` | `8080` | TCP port |
| `--data-dir` (before the command) | `PIXELHUB_DATA_DIR` | see below | Database, plugins and the pending setup code |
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
| `pixelhub.db` (+ `-wal`, `-shm`) | The SQLite database: settings, app configs, automation, credentials, password hash, login sessions |
| `cache/<app id>/` | Apps' cache files (`ctx.cache`, at most 32 MiB per app; safe to delete while PixelHub is stopped) |
| `plugins/` | Trusted local plugins, loaded at start-up (see [plugins.md](plugins.md)). Create it yourself |
| `setup-code` | Only while first-run setup is pending: the one-time setup code. Deleted when setup completes |
| `tls/` | Only once HTTPS is used: the local CA, the server certificate and keys, an imported certificate (all `0600`; [https.md](https.md)) |

On Linux and macOS the directory is created with mode `0700` and the files
with `0600` (owner only). On Windows the directory inherits the ACLs of its
parent, which for `%LOCALAPPDATA%` is the user only.

### SD cards

PixelHub writes only when something changes: saving a setting, logging in or
out, or an app changing its stored state (a timer started, satellite elements
fetched). Apps' state (`ctx.storage`) is written in one batch at most a minute
after the first change, and when the app stops or PixelHub shuts down, never
per change. Events, app logs and system figures live in memory only. The database uses SQLite's write-ahead log with
`synchronous=NORMAL`, which avoids an fsync per write and never corrupts the
database on power loss (at worst the last change is lost).

## First-run setup

While no admin password exists, PixelHub generates a one-time setup code at
start-up and shows it in three places:

1. on the display itself (the main display shows a setup screen with the
   address to open and the code);
2. in the log, at warning level;
3. in `<data dir>/setup-code` (mode `0600`), for headless installs:
   `cat ~/.local/share/pixelhub/setup-code`.

Open the web UI, enter the code and choose a password (at least 8
characters); you are then logged in and asked for location and time zone. The
code changes on every restart until setup is complete.

**The setup window.** Until setup completes, anyone who can reach PixelHub
can read the display stream, which shows the code, and so could claim the
device first. The default bind address (`127.0.0.1`) closes this window for
everything but the local machine; on a LAN install, complete setup right
after the first start.

### Forgotten password

On the device (or wherever its data directory lives):

```bash
uv run pixelhub reset-password      # add --data-dir … if you use a non-default one
```

then restart PixelHub. All sessions end and a new setup code is shown. Other
settings are kept.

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

Under Settings → **Network**: the **public address** (for example
`http://pixelhub.local:8080`), used by the display's setup screen, help texts
and the mDNS advertisement. Empty, PixelHub uses the address it listens on, or
the LAN address of its default route. Inside a Docker container it cannot see
the host's address (its own, often `172.17.x.x`, is unreachable from your
network), so the setup screen says *this device's IP:8080* instead: set the
public address once to show the real one. The same panel holds the optional
**firmware flasher link** shown under Devices.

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
flasher link; and the HTTPS settings.

Never included: the admin password and sessions; API credentials (including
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
