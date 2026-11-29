# Docker

PixelHub runs in a container on any machine with Docker: a Raspberry Pi 3, 4
or 5 on a 64-bit OS, a NAS or a PC (`linux/arm64` and `linux/amd64`). The
container serves the web UI, the API and the display stream; you view the
display in a browser on another machine, for example
`http://<host>:8080/display/matrix` on a laptop, tablet or TV.

**The container does not drive a HUB75 LED panel.** The optional panel driver
([rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix),
GPL-2.0-or-later) is not included in the image: it needs root, `/dev/mem` and
realtime scheduling, which a locked-down container should not have. To drive
a panel, use the native install in [raspberry-pi.md](raspberry-pi.md). In the
container, the Displays page reports the panel driver as not installed; that
is expected.

> **Images are not published yet.** Until they are, build the image from this
> repository as below. Publishing to `ghcr.io/tyleruk2000/pixel-hub` is
> planned (the workflow is in `.github/workflows/docker.yml`); do not rely on
> that path until a release says it exists.

## Quick start

You need Docker Engine with the Compose plugin (`docker compose version`).
Node.js and Python are not needed on the host: both are used only inside the
build.

```bash
git clone https://github.com/tyleruk2000/pixel-hub.git
cd pixel-hub
docker compose up -d --build
```

The first build downloads the base images and dependencies and takes a few
minutes (longer on a Pi 3). Later builds reuse the cached layers. Check that
it is running:

```bash
docker compose ps            # STATUS shows "(healthy)" once /api/health answers
docker compose logs -f       # Ctrl+C stops following, not PixelHub
```

PixelHub listens on port 8080 of the host. To use another host port, change
the left-hand side of `ports:` in `compose.yaml`, for example `"9000:8080"`.

## First-run setup

Until an admin password exists, PixelHub shows a one-time **setup code**.
Get it from the data volume:

```bash
docker compose exec pixelhub cat /data/setup-code
```

or from the log:

```bash
docker compose logs pixelhub | grep "setup code"
```

Then open `http://<host>:8080/` from any browser on your network, enter the
code and choose the admin password, then your location and time zone. The
code changes on every restart until setup is done, and `setup-code` is
deleted when it is.

PixelHub notices that it runs in a container, whose own address (such as
`172.18.0.2`) other machines cannot reach, so the setup screen says
**THIS DEVICE'S IP:8080**: open the Docker host's address or name instead (see
below). Once set up, enter that address under Settings → Network → **Public
address** (for example `http://pixelhub.local:8080`); the setup screen, help
texts and mDNS then show it. With `network_mode: host` (see
[Host networking](#host-networking)) PixelHub sees the host's own address.

Finish setup straight away: until then anyone on your network who opens the
display page can read the code and claim the device. Do not expose PixelHub
directly to the internet.

## Opening the display on another machine

On the laptop (or tablet, TV, kiosk), open:

| URL | What it is |
|---|---|
| `http://<host>:8080/display/matrix` | The full-screen virtual LED matrix (no login) |
| `http://<host>:8080/` | The management UI |

`<host>` is the Docker host's IP address (`hostname -I` on the host lists
them) or its name, for example `pixelhub.local` on a Raspberry Pi whose host
name is `pixelhub` (Raspberry Pi OS answers `.local` names out of the box).
The display page options (`?controls=0&glow=1` and others) are listed in the
[README](../README.md#display-pages).

If the page does not load from another machine but
`curl http://127.0.0.1:8080/api/health` works on the host, a firewall on the
host is blocking port 8080 (with ufw: `sudo ufw allow 8080/tcp`).

## Restarting from the web UI

Some settings (LED panel driver options, an HTTPS port below 1024) apply on the
next start. In the container PixelHub is the main process (PID 1), so the
**Restart** button makes it exit with status 75 and Docker starts it again
because of `restart: unless-stopped` in `compose.yaml`. PixelHub cannot read
the restart policy from inside the container: with `docker run` and no
`--restart` policy, the container simply stops, and you start it again with
`docker start pixelhub`.

## HTTPS

Optional, and off until you turn it on under Settings → Security
([https.md](https.md)). The image includes what it needs and `compose.yaml`
publishes port `8443`. The generated certificate names the container's host
name and addresses plus the **public address**, so set that first (above).
HTTP on 8080 stays on.

The access log leaves out successful `/api/health` checks (Docker's own health
check calls it every 30 s) and device polls; errors are still logged.

## Everyday commands

Run these in the checkout, next to `compose.yaml`.

| Task | Command |
|---|---|
| Stop / start | `docker compose stop` / `docker compose start` |
| Restart | `docker compose restart` |
| Logs | `docker compose logs -f pixelhub` |
| List apps | `docker compose exec pixelhub pixelhub apps` |
| Forgotten password | `docker compose exec pixelhub pixelhub reset-password`, then `docker compose restart` and set up again with the new code |
| Remove (keeps data) | `docker compose down` |
| Remove with all data | `docker compose down -v` (deletes the volume: settings, credentials, everything) |

The **Restart PixelHub** button in the web UI works only under the systemd
service; in Docker it tells you to restart PixelHub yourself. Use
`docker compose restart`.

## Upgrade

```bash
git pull
docker compose up -d --build
```

The data volume is kept; the new version migrates the database at start-up.
Back up first (below). Going back to an older version after a migration is
not supported: an older PixelHub refuses a database from a newer one and
exits with a one-line message.

## Data and backup

Everything PixelHub stores is in the named volume `pixelhub-data`, mounted
at `/data` in the container (`PIXELHUB_DATA_DIR=/data`):

| Path | What it is |
|---|---|
| `pixelhub.db` (+ `-wal`, `-shm`) | Settings, app configs, playlist, credentials, password hash, sessions |
| `plugins/` | Trusted local plugins, if you add any ([plugins.md](plugins.md)) |
| `setup-code` | Only while first-run setup is pending |
| `cache/`, `tls/` | Apps' cache files; HTTPS certificates and keys (only once HTTPS is used) |

There are two kinds of backup:

- **Settings only:** Settings → Backup in the web UI downloads a JSON file.
  It leaves out credentials, the password, sessions, certificates and apps'
  saved state. See
  [configuration.md](configuration.md#backup-and-restore).
- **Everything:** a copy of the volume, credentials included. Stop PixelHub
  first so the database is not changing while it is copied:

  ```bash
  docker compose stop
  docker compose run --rm --no-deps -T --entrypoint tar pixelhub \
      czf - -C /data . > pixelhub-data-$(date +%F).tgz
  docker compose start
  ```

  Restore into the volume the same way:

  ```bash
  docker compose stop
  docker compose run --rm --no-deps -T --entrypoint tar pixelhub \
      xzf - -C /data < pixelhub-data-2026-11-29.tgz
  docker compose start
  ```

  The archive holds API keys in plain text (they are not encrypted in the
  database either). Keep it as private as an SSH key.

These run `tar` as the container's own user, so files keep the right owner
and the command works under the same restrictions as the service.

### A host directory instead of a volume

To keep the data in a directory on the host, replace the volume in
`compose.yaml` with a bind mount and give the directory to the container's
user, UID and GID **10001**:

```bash
sudo install -d -o 10001 -g 10001 -m 0700 /srv/pixelhub
```

```yaml
    volumes:
      - /srv/pixelhub:/data
```

## How the container is set up

- **Image.** Three build stages: Node 22 builds the web UI, uv installs
  PixelHub and its locked dependencies (`uv.lock`, no development tools) into
  a virtual environment, and the final stage copies only that environment
  onto `python:3.13-slim`. No compilers, Node or uv in the final image, and
  nothing secret is baked in: the admin password, sessions and API keys exist
  only in the data volume.
- **User.** PixelHub runs as `pixelhub` (UID/GID 10001), never as root.
- **Where it writes.** Only `/data` (the database, its WAL files, the setup
  code, plugins). It writes nothing periodically. `compose.yaml` therefore
  makes the rest of the file system read-only, with a small `tmpfs` at
  `/tmp` for SQLite's temporary files.
- **Privileges.** It listens on port 8080 (above 1024) and needs no Linux
  capabilities, so `compose.yaml` drops them all and sets
  `no-new-privileges`.
- **Stopping.** PixelHub runs as the container's main process and handles
  `SIGTERM` itself (it stops accepting connections, closes them and shuts
  down cleanly), so `docker compose stop` takes about a second. It starts no
  child processes, so no init process is needed.
- **Health.** The image's `HEALTHCHECK` calls `/api/health` every 30 seconds
  with Python's standard library (there is no `curl` in the image). Those
  requests appear in the access log.
- **Settings.** Boot options are environment variables preset in the image:
  `PIXELHUB_HOST=0.0.0.0`, `PIXELHUB_PORT=8080`, `PIXELHUB_DATA_DIR=/data`.
  Change the published port in `compose.yaml` rather than `PIXELHUB_PORT`
  (except with host networking). Everything else is set in the web UI, as on
  any other install.

### Host networking

`compose.yaml` has a commented-out `network_mode: host`. With it (Linux
only), the container uses the host's network directly: PixelHub listens on
port 8080 of every host interface, the setup screen shows the host's real
address, and future features that discover devices on the LAN (mDNS) can
work. Remove the `ports:` section when you turn it on, and set
`PIXELHUB_PORT` under `environment:` if 8080 is taken on the host. You do
not need it for viewing the display in a browser.

## Raspberry Pi

- **Use a 64-bit OS.** On a Pi 3, 4 or 5, install **Raspberry Pi OS Lite
  (64-bit)** (or another `arm64` distribution). The image is built for
  `linux/arm64` and `linux/amd64` only. There is no 32-bit ARM (`armv7`)
  image: several dependencies (Pillow, psutil, sgp4) publish no `armv7`
  wheels, so they would have to be compiled from source on every build. On a
  32-bit OS, use the native install.
- **Install Docker** with Docker's instructions for Debian
  (<https://docs.docker.com/engine/install/debian/>), then add your user to
  the `docker` group (`sudo usermod -aG docker $USER`, log out and in).
- **Building on the Pi** works but is slow on a Pi 3; building on a PC and
  copying the image over is faster (next section).
- **Pi Zero 2 W:** use the native install ([raspberry-pi.md](raspberry-pi.md)).
  With 512 MB of RAM, Docker's own overhead and building the image on the
  device are not worth it.
- **LED panel:** use the native install. The container does not include or
  run the panel driver (see the top of this page). An HDMI screen on the Pi
  itself can show the display in a kiosk browser pointed at the container:
  see [kiosk.md](kiosk.md).

## Building for other architectures

To build an `arm64` image on an `amd64` PC (or the other way round), use
buildx with QEMU emulation. The web UI is built natively once; only the
Python stage runs emulated.

```bash
# Once per machine: arm64 emulation and a builder that can build several platforms
docker run --privileged --rm tonistiigi/binfmt --install arm64
docker buildx create --name pixelhub-builder --use

# Build an arm64 image and save it as a file ...
docker buildx build --platform linux/arm64 -t pixelhub:local \
    -o type=docker,dest=pixelhub-arm64.tar .

# ... copy it to the Pi and load it there
scp pixelhub-arm64.tar pi@pixelhub.local:
ssh pi@pixelhub.local docker load -i pixelhub-arm64.tar
```

On the Pi, start it from the checkout without rebuilding:
`docker compose up -d --no-build` (the compose file names the image
`pixelhub:local`).

To build both platforms in one go and push them to a registry you control:

```bash
docker buildx build --platform linux/amd64,linux/arm64 \
    -t registry.example.com/pixelhub:latest --push .
```

Build arguments, all optional: `NODE_VERSION`, `PYTHON_VERSION`,
`DEBIAN_RELEASE` and `UV_VERSION` choose the pinned base images; `VERSION`,
`REVISION`, `CREATED` and `SOURCE` fill the OCI labels.

## Continuous integration

`.github/workflows/docker.yml` builds the image for `linux/amd64` and
`linux/arm64` on pull requests that touch the image's inputs (build only,
nothing is pushed), and runs a smoke test: start the container with the same
restrictions as `compose.yaml`, check `/api/health` and the display page,
read the setup code and check that it stops cleanly. Pushes to `main` and
`v*` tags also push to `ghcr.io/tyleruk2000/pixel-hub` (`edge` for `main`;
`1.2.3`, `1.2` and `latest` for a `v1.2.3` tag; plus a short-SHA tag). GitHub
creates a new package as private: after the first push, make it public in the
package's settings before pointing anyone at it.
