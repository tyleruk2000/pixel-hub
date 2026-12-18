# Test coverage audit

Snapshot from 18 December 2026, after the virtual display fixes, Word clock
and Time progress. The measurements cover the 26 built-in apps at that point.
The tests use disposable data on macOS with Homebrew Python 3.15.2 and RAQM.
The tables round to two decimal places. Both tools also print file-level
results so a change in a single provider or screen is visible.

## Backend

The CI minimum is **94%** of Python statements. The local baseline before
the audit was 94.75%. The margin accommodates OS-specific startup paths.

```sh
uv run pytest --cov=pixelhub --cov-report=term:skip-covered --cov-fail-under=94 --cov-precision=2
```

| Module | Lines hit | Measured | Coverage |
|---|---:|---:|---:|
| Top-level files | 600 | 670 | 89.55% |
| `api` | 2,432 | 2,576 | 94.41% |
| `apps` | 13,810 | 14,404 | 95.88% |
| `auth` | 63 | 63 | 100.00% |
| `core` | 2,163 | 2,308 | 93.72% |
| `dashboards` | 729 | 778 | 93.70% |
| `devices` | 1,791 | 1,899 | 94.31% |
| `displays` | 327 | 333 | 98.20% |
| `engine` | 746 | 791 | 94.31% |
| `integrations` | 2,848 | 3,064 | 92.95% |
| `net` | 315 | 344 | 91.57% |
| `providers` | 4,804 | 5,030 | 95.51% |
| `render` | 328 | 334 | 98.20% |
| `scheduler` | 936 | 949 | 98.63% |
| `sdk` | 2,837 | 2,933 | 96.73% |
| `store` | 284 | 300 | 94.67% |
| **All** | **35,013** | **36,776** | **95.21%** |

## Frontend

Run `npm run test:coverage` in `frontend/`. V8 measures all TypeScript and
TSX under `src/`, including modules never imported by unit tests. Floors are
30% for lines and statements, 22% for functions and 27% for branches.
The initial line baseline was 29.62%. These numbers exclude Playwright.
Most page components execute in Chromium, so the low unit-test figures
identify where browser journeys carry the test burden.

| Module | Lines hit | Measured | Coverage |
|---|---:|---:|---:|
| Top-level files | 0 | 60 | 0.00% |
| `api` | 61 | 149 | 40.94% |
| `components` | 5 | 1,526 | 0.33% |
| `dashboard` | 925 | 1,699 | 54.44% |
| `hooks` | 3 | 208 | 1.44% |
| `lib` | 900 | 1,008 | 89.29% |
| `pages` | 0 | 1,423 | 0.00% |
| **All** | **1,894** | **6,073** | **31.19%** |

## What the audit exercised

- All 132 HTTP and WebSocket handlers declared with route decorators executed
  at least one body line. This was checked by comparing the decorated Python
  functions with the JSON coverage report. It does not imply that every
  error branch ran. Added direct tests for draft discard, takeover dismissal,
  font delivery, HTTPS regeneration, custom source redaction and profile discovery.
- The app catalogue has one explicit order check. The API and provider tests
  compare the complete catalogue and provider-to-app relationships with
  manifests. App-specific settings, dashboard state, simulated providers and
  image fixtures exercise individual apps. Live account checks remain separate.
- A scoped push event interrupts Word clock. A watch-only dashboard cannot
  dismiss it. A control link can, and Word clock returns. Backup tests cover
  version 1 conversion, later optional sections, device overrides, browser
  screens, discarded credentials, restart and a concurrent device edit.
- The reference CLI pairs through the device API, saves actual pull and
  push frames, then handles revocation. Real WebSocket protocol bytes test
  adjacent messages, fragments, limits, refused upgrades and cleanup. A
  failed final wake now reports failure without waiting for another poll.
- Canvas unit tests check brightness, malformed frames, glow, resize,
  pattern reuse and grid seams. The 39 browser cases cover setup, overview,
  apps, settings, automation, devices, dashboards, display pages and
  integrations. Run `make e2e` separately.
- Native firmware, the bridge, real accounts and physical devices are
  separate verification scopes. Neither percentage measures them.
