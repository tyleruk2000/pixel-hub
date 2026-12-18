# Troubleshooting

## "PixelHub is running … the web interface has not been built yet"

The service is up, but `src/pixelhub/web/static` is empty (pages answer with
HTTP 503 and this message). Build the UI from the repository root, then
reload:

```bash
make frontend-install
make frontend-build
```

On Windows without `make`: `npm --prefix frontend ci` then
`npm --prefix frontend run build`. The API works meanwhile, for example
<http://127.0.0.1:8080/api/display/frame.png>.

## `address already in use` on start-up

Another program (often a second `pixelhub run`) is using port 8080:

```
ERROR:    [Errno 98] error while attempting to bind on address ('127.0.0.1', 8080): [errno 98] address already in use
```

Stop the other process, or pick another port with `uv run pixelhub run --port 8090`
(or `PIXELHUB_PORT=8090`).
To find the other process: `lsof -i :8080` on macOS/Linux,
`netstat -ano | findstr :8080` on Windows.

## `uv: command not found`

Install uv, then open a new terminal so it is on your `PATH`:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh                                    # macOS, Linux
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"  # Windows
```

See the [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/)
for other methods (Homebrew, WinGet, pipx).

## The display says "NO SIGNAL" or keeps reconnecting

The page loaded but its WebSocket (`/ws/display`) cannot connect. Check, in
order:

1. The service is still running and reachable: open `/api/health` from the
   same browser.
2. For other devices on a trusted network, first restrict access to trusted
   clients. By default PixelHub only listens on `127.0.0.1`. Start it
   with `--host 0.0.0.0` (or `PIXELHUB_HOST=0.0.0.0`) and browse to the
   computer's LAN address.
3. A reverse proxy, corporate proxy or browser extension in between must pass
   WebSocket upgrades. For nginx, the `/ws/` location needs
   `proxy_http_version 1.1;`, `proxy_set_header Upgrade $http_upgrade;` and
   `proxy_set_header Connection "upgrade";`. Proxies that do not support
   WebSockets leave the page stuck on "Connecting"; try a direct connection
   to confirm.

The display reconnects by itself with back-off once the link returns, and
keeps showing the last frame (marked "Signal lost") meanwhile.

## Why can anyone on my network change settings?

PixelHub opens management without a password, including after an upgrade.
For local use, bind to `127.0.0.1`. For a shared installation, restrict access
to trusted clients before opening the HTTP or HTTPS ports. See
[Security](../SECURITY.md#scope-and-design-assumptions).

## The management page cannot start a session

Open the server's own address and allow cookies for it. A reverse proxy must
preserve the browser's origin and forward the session cookie. Scripts should
send `POST /api/session` with JSON `{}` and keep the cookie for later calls.
A `403` on a browser write can mean the origin does not match. A `415` means
the request needs `Content-Type: application/json`. See the
[API example](api.md#conventions).

If an old password prompt still appears after upgrading, reload the page
without the browser cache and check that the server and bundled UI came
from the same version. Device pairing codes are still required for hardware.

## "Use my browser location" does nothing or is refused

Browsers only offer geolocation on secure origins: `https://…` or
`http://localhost`. Over plain `http://` on your LAN the request is refused.
Type the latitude and longitude instead (any map app shows them), or put
PixelHub behind an https reverse proxy.

## `database schema version N is newer than this PixelHub supports`

The data directory was used by a newer PixelHub. Upgrade PixelHub again, or
restore a backup into a fresh data directory. Downgrades are not supported.

## The LED panel stays dark or shows a fault

Open **Displays → LED panel**: the status shows the driver's state and its own
error message, and **Runs as** shows the user PixelHub runs as. The usual
causes (driver not installed, on-board audio, GPIO slowdown, the address-E
pad, FM6126A panels, a restart still pending) and their fixes are in
[raspberry-pi.md](raspberry-pi.md#troubleshooting).
