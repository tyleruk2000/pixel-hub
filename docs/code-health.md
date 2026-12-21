# Codebase health review

18 December 2026 · ph-da4 · reviewed application revision `0d17744`.
The main operational risks are network exposure, credential handling,
and untested hardware. The [trust review](health-trust.md) covers the
first two. [Owner checks](owner-verification.md) identify the remaining
release decisions. The [integration matrix](integration-audit.md) covers
the behavior a refactor needs to preserve.

## State, ownership and cleanup

- `core/hub.py` coordinates startup and shutdown. Shutdown stops scheduling,
  discovery, devices, rendering, dashboards and the engine before closing
  app data, providers and SQLite. This order lets an app flush on stop.
  `core/backup.py` owns the persistence contract and `core/backup_service.py`
  owns applying it. The earlier extraction (ph-mbq) preserves the Hub API.
  The migration test uses a schema 5 database, retained credential and
  valid pairing. Restore tests cover concurrent updates and validation.
- `core/devices.py` owns pairing, transport, capabilities and input.
  `core/targets.py` maintains per-display attachments, the latest frame,
  playback and assignment. The scheduler owns main playback. A screen
  selector in the browser expresses operator intent. Server routes validate
  target identity and stale assignments. Device replacement and deletion
  exercise cancellation while an action is in progress.
- Provider state is shared by key. The provider manager tests cover first
  subscription, last unsubscribe, cached resubscription, backoff, Retry-After
  and closing with no tasks left. Rail tests exercise shared polling through
  two actual target assignments. Telemetry stays in memory. App storage
  skips unchanged values, batches writes, enforces limits and flushes when
  stopped (`tests/test_app_storage.py`). Physical SD-card writes and
  filesystem amplification remain unmeasured.
- `tests/test_import_boundaries.py` checks dependency direction and a fresh
  SDK import. Device schemas, the Python virtual client and native C++
  vectors check a shared protocol contract. Browser bindings and the
  planner repeat parts of that contract. Retain the end-to-end assertions
  when changing time rules, portrait layout or access modes.

## Maintenance assessment

At review, the device service was 958 lines, the hub 823 and the dashboard
editor 772. The device service concentrates protocol concerns and the
editor coordinates history, selection, autosave and publication. Splitting
those files solely by size would introduce new lifecycle boundaries. The
review found stronger evidence for testing deletion, delayed saves and
disconnects than for another structural rewrite. The aircraft profile
catalogue is largely data. Treating its size as executable complexity would
misdirect review effort.

One concrete duplication defect was the hand-maintained board list in
release tooling. A clean installer build caught two environment names
passed as positional arguments. The builder now reads the committed
PlatformIO environments and a regression test checks every selection flag.
Ruff and TypeScript checks covered unused imports and locals. The review
did not establish global reachability of dynamic app and plugin hooks.

## Priorities and disposition

| Impact and effort | Finding | Resolution and evidence |
| --- | --- | --- |
| High, small | ph-fju, ph-da4.2 · exports may contain sensitive ordinary settings | Corrected the UI and documented exclusions. Exercised downloads in desktop and mobile Chromium, then tested actual contents and restore. |
| High, small | ph-80x · disconnect before first snapshot could leave a stream attached | Patched cancellation and disposal. Retested rapid navigation, concurrent viewers and revocation. |
| High, medium | ph-7tn, ph-ype, ph-sdc · missing release notices | Bundle and test web notices, collect per-board notices and compare Windows upload/download contents. Distribution conditions remain board-specific. |
| High, small | ph-da4.4.1 · optional installer failed after adding two boards | Derive the selection flags from the project. All seven environments built together and the installed package was exercised. |
| Medium, small | ph-8av · dependency audit omitted optional and bridge pins | Audit the full locks and the runtime npm dependency set. See [scope and limits](health-trust.md). |
| Medium, small | ph-9gt, ph-l7c · platform-dependent pixels and brittle first-run check | Verified the corrected native images on Linux and macOS. A reachable hub with unconfigured providers is distinguished from a failed launch. |
| Deployment-dependent | ph-3fd.4, ph-ymu, ph-8gb · memory, panel refresh and firmware recovery | Verify on the intended hardware before tuning or enabling updates. Never use the host timings as Pi sizing data. |

## Measurements and repeatability

On Apple silicon, Darwin 24.6.0, 12 logical CPUs, 32 GB RAM and Homebrew
Python 3.15.2, the command below used simulated providers, no viewers and
the 40-app catalogue. It measured 2.34 seconds to health, 2.40 seconds to
first frame, 111.6 MB RSS after startup and after ten idle seconds, and
0.1% of one CPU core while idle. The highest observed per-app p95 was
9.99 ms for F1 at 128×64. Each series had only 20 renders. Aircraft and
UK rail showed configuration guidance because the fresh hub lacked a
location and stations. This sample excludes hardware transfers, network
latency, sustained load and cold-cache variation.

```sh
uv run python scripts/benchmark.py --idle-seconds 10 --renders 20
```

The starting browser flow had 35 cases, the server 1,971 passes and the
bridge 35 passes. The final local suite has 2,664 server passes, 300 web
unit tests, 42 browser cases, 82 native firmware tests and 55 bridge
passes. Two server tests require other OS or privilege conditions. One
bridge test requires Windows. The repository also has 916 reference PNGs.
[Visual review](display-review.md) used a representative subset.

Python statement coverage measured **95.42%** against a 94% floor. The
frontend measured 31.94% statements, 31.98% lines, 22.98% functions and
29.18% branches against floors of 30%, 30%, 22% and 27%. The frontend
numbers exclude Playwright. Browser tests carry much of the UI behavior,
so imports and a green unit suite alone would give limited confidence.
See the [earlier coverage audit](test-coverage.md) for the per-module baseline.

## Repeat the gates

Use [development setup](development.md) with the locked Python and npm
dependencies, a browser installation and PlatformIO. Run from the repository
root. On macOS the separate ShellCheck invocation supplies the check that
Make skips when the executable is missing.

```sh
make check
uvx --from shellcheck-py shellcheck scripts/*.sh
uv run pytest --cov=pixelhub --cov-report=term:skip-covered --cov-fail-under=94 --cov-precision=2
(cd frontend && npm run lint && npm run typecheck && npm test && npm run build && npm run test:coverage)
make e2e
(cd firmware && pio test -e native)
(cd bridge && uv run pytest)
make plugin-check
make release
make release-offline
make release-flasher
```

The regular and offline wheels built from `0d17744` had identical SHA-256
digests, `f55801214845cd2567d2b857626e5c2e71feab5268c6b57c46382a3504cb6696`.
The optional USB installer has different contents. Chromium found eleven
board cards and seven install buttons. A missing V2.0 warning on the LilyGO
card was fixed by displaying every known revision and retesting the assembled
site (ph-2cx.5). A plugin generated from
the template was discovered and rendered a frame. The release checks use
committed source and a clean installation. No registry, device or public
site was updated.

## Rendering under steady input

A local software comparison with 30 long headlines over 300 frames measured
0.52 ms per 64×32 frame before pagination caching and 0.07 ms after. At
128×64 the same test went from 0.55 to 0.15 ms. Feed changes and layout
changes invalidate the prepared pages. Living city caches static backgrounds
and reuses each panorama across matching crops. Solar calculations follow
the minute and aircraft selection follows the input snapshot. The measured
render cost was about 0.21 ms at 128×64 and 1 ms at 800×480 on the development
machine. Panel transfer, hardware refresh and network time are excluded.

## An accelerated day on four displays

Run `uv run python -m tests.test_display_day` from the repository. It opens a
temporary hub and SQLite database, supplies a controlled clock and simulated
London weather, and advances 86,400 one-second steps. Pytest runs a shorter
version with 15-minute steps. No live accounts, external requests, physical
panels or changes to the local installation are involved.

The 64×32 LED changes from Clock to Weather between 09:00 and 10:00 UTC.
The other targets are 128×64 Living city, 792×272 paper Weather and
800×480 colour Time progress. The test checks the assignment, frame progress,
health and absence of error cards hourly. It checks for pending tasks,
sleepers and render sessions after shutdown.

On the development Mac the one-second run took 67.42 seconds and published
171,194 changed frames across the four virtual targets. All 24 samples showed
four sessions and one shared provider entry. Task counts stayed at 35–36.
Resident memory measured 145.8 MiB at hour one, 158.7 MiB at hour twelve
and 162.5 MiB at hour 24. This includes allocator and artwork caches. These
samples cannot rule out a longer-term leak. The controlled clock skips
intermediate animation frames. This exercise measures simulated time and
software behaviour. It does not establish real-time throughput or Pi memory
requirements.

Paper Weather rendered 1,441 times including startup. A native paper session
now uses the app’s next-change hint to avoid unnecessary animation ticks. It
rechecks at the next minute boundary for fast apps. Explicit changes wake it
immediately. A regression test pairs an eight-frame-per-second LED animation
with a quiet paper page and counts nine and one render passes respectively
during the first second, including startup. A hardware refresh is separate.
