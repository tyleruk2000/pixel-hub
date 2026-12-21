# Development

How to work on PixelHub itself. To try it, the [README](../README.md#quick-start-no-hardware)
is enough.

## Requirements

- [uv](https://docs.astral.sh/uv/) (manages Python 3.11+ and the virtual environment)
- Node.js 22.18 or newer, for the frontend
- GNU Make (optional; each target is a one-line command you can run directly)
- [Beads](#tracking-work-with-beads) (`bd`), to pick up and track work
- FriBiDi for high-resolution text on Linux. On Debian or Ubuntu run
  `sudo apt-get install libfribidi0` before starting Python.

```bash
make install            # uv sync --locked (runtime + dev dependencies into .venv)
make frontend-install   # npm ci in frontend/
make frontend-build     # vite build into src/pixelhub/web/static
```

On macOS, use Homebrew Python and FriBiDi together if the RAQM check below
prints `None`. A separately managed Python may miss Homebrew's library path
even when FriBiDi is installed. These commands select the interpreter for
the project virtual environment and leave application settings alone.

```bash
brew install python fribidi
uv sync --locked --python "$(brew --prefix)/bin/python3"
uv run --locked python -c "from PIL import features; print(features.version('raqm'))"
```

## Repository layout

```
src/pixelhub/
  sdk/          public plugin API: AppPlugin, AppManifest, contexts and preferences, field types
  render/       Canvas, BDF bitmap fonts (fonts/ holds the bundled fonts and their licences), colours
  apps/         built-in apps such as Clock and Test pattern
  registry.py   discovery and validation of built-in and local plugins
  engine/       render sessions, frame scheduling, error cards
  displays/     display adapters (virtual WebSocket fan-out, headless PNG), panel orientation
  scheduler/    what the main display shows and why: playlists, schedule rules, event
                interruptions, night mode, brightness schedule, sunrise/sunset (docs/automation.md)
  store/        SQLite persistence: schema migrations, settings, apps, credentials, sessions
  auth/         management sessions and optional first-run preferences
  core/         the hub that applies management changes live; events, app logs, system info, backup
  settings.py   typed settings models stored in the database
  api/          FastAPI app: REST, WebSocket, auth and CSRF checks, serving the built UI
  config.py     boot options only (--host/--port/--data-dir and their PIXELHUB_* variables)
  cli.py        the pixelhub command
  web/static/   frontend build output (gitignored, packaged into the wheel)
tests/          pytest suite; golden/ holds reference PNGs
frontend/       React + TypeScript + Vite + Tailwind (see frontend/README.md)
  src/lib/      framework-free logic with Vitest unit tests
  e2e/          Playwright end-to-end tests
  dev/          development mock of the service
scripts/        maintenance scripts (e.g. subset_bdf.py for fonts)
docs/           architecture, design language, hardware, these guides
.beads/         Beads issue database export (do not edit by hand)
```

[architecture.md](architecture.md) explains how the pieces fit together and
records the design decisions (ADRs). Read it before larger changes.

## Make targets

| Target | What it runs |
|---|---|
| `make install` | `uv sync --locked` |
| `make lint` | `ruff check` and `ruff format --check` on `src tests scripts` |
| `make format` | Ruff auto-fix and format |
| `make typecheck` | `mypy` (strict) |
| `make test` | `pytest` |
| `make check` | `lint`, `typecheck` and `test`: the backend part of CI |
| `make run` | `uv run pixelhub run` |
| `make frontend-install` | `npm ci` in `frontend/` |
| `make frontend-build` | Type-check and build the UI |
| `make e2e` | Build the UI, then run the Playwright tests |

The frontend's own checks run from `frontend/`:

```bash
cd frontend
npm run lint        # ESLint, type-aware
npm run typecheck   # tsc -b (app, Node-side files and e2e tests)
npm test            # Vitest unit tests
npm run e2e         # Playwright (needs a build: npm run build)
```

CI ([.github/workflows/ci.yml](../.github/workflows/ci.yml)) runs all of the
above on every push and pull request, with Python 3.11 and 3.13, plus
`pip-audit` and `npm audit`.

## Tests

### Backend

`make test` runs pytest. Apps never read the system clock while rendering:
they receive `ctx.now`, so tests inject a fixed time and get identical pixels
on every platform.

High-resolution reference images use RAQM for text layout. The
[Pillow wheels](https://pillow.readthedocs.io/en/stable/installation/building-from-source.html#external-libraries)
load FriBiDi at runtime. Check the active engine before investigating changes
to text spacing on e-paper or colour screens.

```bash
uv run --locked python -c "from PIL import features; print(features.version('raqm'))"
```

Expect a version number. A result of `None` means PixelHub will warn and use
Pillow's BASIC layout. Install FriBiDi and restart Python before running the
golden tests or updating any reference images.

Rendering is checked against golden images in `tests/golden/`. When a test
fails, the actual image is written to pytest's temporary directory and the
path is printed. If the change is intended, regenerate the goldens and review
the PNG diff before committing:

```bash
PIXELHUB_UPDATE_GOLDEN=1 uv run pytest
git diff --stat tests/golden/
```

### App screenshots

The [gallery](apps.md) links every built-in app to its setup guide. When
adding an app, include a full-size colour render in the gallery and an
illustration next to the setup steps. Reuse a suitable image under
`tests/golden` or capture the app with the offline inputs in
`tests/test_app_catalogue.py`. Store new documentation images in
`docs/images/apps`. Keep simulation labels visible and give the image
alt text that describes the screen.

Capture the management UI with a temporary data directory and simulated
feeds. Check for addresses, credentials, pairing codes and other private
details before committing. Check both narrow and wide layouts.

### End-to-end

`make e2e` (or `npm run e2e` in `frontend/` after a build) starts the real
service with `uv run pixelhub run`, on a free port, with the clock frozen by
`PIXELHUB_FIXED_TIME` and a new, empty data directory, so your own settings
never affect it. The `first-run` project runs before the other specs. It checks
that management routes require a session, opens the web UI without a password,
completes the optional preferences and exercises app settings and switching.
Display specs compare the emulator canvas with the server framebuffer LED by LED.

Playwright needs its Chromium build once per machine:

```bash
cd frontend && npx playwright install chromium
```

If a Chromium is already installed elsewhere, set `PIXELHUB_E2E_CHROMIUM` to
its path instead. `PIXELHUB_E2E_PORT` fixes the port and
`PIXELHUB_E2E_DATA_DIR` the data directory. Traces are off; to
debug a failure, run `npx playwright test --trace on` and open the result with
`npx playwright show-trace`.

## Frontend development loop

Run the backend and Vite side by side. Vite serves the UI with hot reload on
port 5173 and proxies `/api` and `/ws` to the backend on 8080.

```bash
uv run pixelhub --data-dir .dev-data run   # terminal 1: the real service on :8080
cd frontend && npm run dev                 # terminal 2: open http://localhost:5173/
```

A throwaway `--data-dir` keeps development settings apart from your own.
Open the management UI to start a session automatically. Choose **Skip for
now** to use the defaults. Keep both servers on a trusted interface. Vite
proxies same-origin requests so the session cookie and CSRF checks work
unchanged. Add `PIXELHUB_FIXED_TIME=2026-11-28T09:41:00Z` to the first command
for a still clock. Without Python, `npm run mock` in `frontend/` starts a small
mock of the display stream on port 8080 (display pages only; the management UI
needs the real service; see [frontend/README.md](../frontend/README.md)).

## Tracking work with Beads

Issues live in [Beads](https://github.com/gastownhall/beads) (`bd`), a
git-friendly issue tracker. Install it with `npm install -g @beads/bd`.
Phases are epics; tickets are their children.

```bash
bd ready                                 # what can be started now
bd show ph-th7.13                        # details, acceptance criteria, dependencies
bd update ph-th7.13 --status in_progress # or: bd update <id> --claim
bd close ph-th7.13 --reason "Done in #42"
bd create --title "Short summary" --description "Why and what" --type task --priority 2 --parent ph-6nb
```

Reference the ticket id in your pull request. If you do not use `bd`,
describe the work in a GitHub issue or in the pull request instead.
