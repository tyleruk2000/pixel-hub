# PixelHub frontend

React + TypeScript + Vite + Tailwind CSS. Builds static files into
`../src/pixelhub/web/static`; the Python service serves them, so devices never
need Node.js (ADR-6).

## Develop

Requires Node.js 22.18 or newer.

```bash
npm install
npm run dev        # Vite on http://localhost:5173, proxies /api and /ws to 127.0.0.1:8080
```

Then run a backend on port 8080. Either the real one (`pixelhub run`) or the
bundled mock, which speaks the same `/ws/display` protocol with a synthetic
clock (`/display/clock`) and test pattern (`/display/testpattern`):

```bash
npm run mock                    # 127.0.0.1:8080
npm run mock -- --port 8090     # another port (only Vite's proxy assumes 8080)
npm run mock -- --glitch        # also sends a malformed frame and a repeated hello every 7 s
```

The mock also serves the production build when one exists, so
`npm run build && npm run mock` previews the real bundle on
http://127.0.0.1:8080 without Vite. Stop and restart the mock to watch the
display recover on its own.

## Scripts

| Script | What it does |
|---|---|
| `npm run dev` | Vite dev server with the backend proxy |
| `npm run build` | Type-check, then build into `../src/pixelhub/web/static` |
| `npm run typecheck` | `tsc -b` for the app and the Node-side files |
| `npm run lint` | ESLint (type-aware, strict) |
| `npm test` | Vitest unit tests |
| `npm run mock` | Development mock of the display stream (display pages only) |
| `npm run e2e` | Playwright end-to-end tests against the real service |

## Routes

| Path | Page |
|---|---|
| `/` | Management overview with an automatic session and optional first-run preferences |
| `/apps`, `/apps/<id>` | Application catalogue and one app's settings, preview and log |
| `/displays`, `/automation`, `/settings` | Display, rotation and system settings |
| `/display`, `/display/matrix` | Fullscreen virtual LED matrix for the active app |
| `/display/<app>` | The same, previewing a specific app (`?app=<app>` on the socket) |

The server must answer these paths with `index.html` (SPA fallback).

## Display URL parameters

All are optional, and changes made with the controls are written back into the
URL, so a configured kiosk view can be bookmarked.

| Parameter | Values | Default |
|---|---|---|
| `zoom` | `fit` or CSS pixels per LED, `1`–`64` | `fit` |
| `led` | `round`, `square` | `round` |
| `gap` | `1`/`0` — dark pitch between LEDs | `1` |
| `glow` | `1`/`0` — bloom around lit LEDs | `0` |
| `grid` | `1`/`0` — lines on 64-pixel panel edges | `0` |
| `brightness` | `0`–`100`, multiplied with the server's brightness | `100` |
| `controls` | `0` hides the control bar entirely (kiosk) | `1` |
| `w`, `h` | Framebuffer size requested from the server | server's |

Keyboard: `F` fullscreen, `G` grid, `S` screenshot, `+`/`-` zoom, `0` fit.

## Layout

- `src/api/` — the typed API client (fetch with the session cookie, JSON-only
  writes, error normalisation) and one function per endpoint.
- `src/lib/` — framework-free logic with unit tests: protocol parsing, frame
  decoding and brightness, layout maths, URL options, reconnect backoff, the
  WebSocket connection, the canvas renderer, and for the management UI the
  JSON-Schema form logic, event feed reducer, playlist editing and routes.
- `src/hooks/`, `src/components/`, `src/pages/` — React glue and UI.
- `src/index.css` — Tailwind theme tokens (the design language).
- `dev/mock-server.ts` — development-only mock service.
