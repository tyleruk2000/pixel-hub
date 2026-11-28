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
(or `PIXELHUB_SERVER__PORT=8090`, or `port` under `[server]` in `pixelhub.toml`).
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
2. Other devices: by default PixelHub only listens on `127.0.0.1`. Start it
   with `--host 0.0.0.0` (or `server.host` in the config) and browse to the
   computer's LAN address.
3. A reverse proxy, corporate proxy or browser extension in between must pass
   WebSocket upgrades. For nginx, the `/ws/` location needs
   `proxy_http_version 1.1;`, `proxy_set_header Upgrade $http_upgrade;` and
   `proxy_set_header Connection "upgrade";`. Proxies that do not support
   WebSockets leave the page stuck on "Connecting"; try a direct connection
   to confirm.

The display reconnects by itself with back-off once the link returns, and
keeps showing the last frame (marked "Signal lost") meanwhile.
