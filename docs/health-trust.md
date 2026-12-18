# Trust boundaries and dependency review

18 December 2026 · ph-da4.2 · source review, synthetic fixtures, local builds and advisory lookups.

## Who can do what

**Network access is management access.** Any client that reaches the service
can request a session. Keep direct access on a trusted network, including
both ports if HTTPS is enabled. The standalone server defaults to loopback.
Docker and Pi installs normally listen on the network. Restrict remote access
through a private VPN or an authenticating proxy with direct access blocked.
HTTPS protects transport. Plugins run with the process's privileges.
See [the security policy](../SECURITY.md).

The following paths are relative to [src/pixelhub](../src/pixelhub/).

| Boundary | Evidence and limits | Regression coverage |
|---|---|---|
| Management | `api/deps.py`, `api/routes/session.py` and `auth/sessions.py` guard browser writes with JSON and origin/fetch metadata checks. A session GET only reads. POST issues or reuses a strict, HTTP-only cookie marked secure on HTTPS. SQLite stores a hash. Sessions expire after 30 days and are capped at 128. `api/ws.py` checks sessions and browser origins for the events socket. | `tests/test_auth.py`, `tests/test_api_session.py` |
| Displays and dashboards | `/ws/display` is public and read-only. Its pixels can contain personal information. In `dashboards/service.py` a dashboard defaults to private. A session, a matching display link or explicit public access determines the grant. Link control and public control are independent. Actions in `api/routes/dashboards.py` require control and membership of the app in the dashboard. Treat links and socket URLs containing tokens as credentials, including in logs. | `tests/test_dashboards.py`, `tests/test_browser_screens.py` |
| Published app state | `dashboards/feeds.py` removes secret-looking keys recursively for all viewers and app-declared personal fields for anonymous public viewers. Arbitrary strings and visible pixels need review by the app author. A private link can reveal personal fields. | `tests/test_dashboards.py` |
| Paired device | `api/device.py` and `api/device_ws.py` separate registration and approval from subsequent bearer access under `/api/device/v1`. A management cookie does not stand in for the paired device. Limits apply to registration, messages and inputs. | `tests/devices/test_device_api.py`, `tests/devices/test_targets.py` |
| Sim bridge | `api/bridge.py` advertises public protocol info. HTTP messages and socket streams require a revocable ingest token. `integrations/simbridge/service.py` enforces scope and limits. The companion stores its token locally, so protect the user's profile. | `tests/test_sim_bridge.py`, `bridge/tests/test_config.py`, `bridge/tests/test_transport.py` |
| Stored credentials and integrations | Settings expose credential names and presence. The server can read the stored values to make requests. Protect the live database and data directory. Custom webhook and push sources have individual token hashes and the allowed push actions depend on the key. | `tests/test_api_settings.py`, `tests/test_push_api.py`, `tests/test_provider_wiring.py` |

## What crosses the backup boundary

`core/backup_service.py` constructs an explicit versioned settings document.
`api/routes/settings.py` serves it with `Cache-Control: no-store`. A synthetic
round trip in `tests/test_trust_audit.py` activated a management cookie,
stored API credential, paired device, dashboard link, bridge, webhook and
push key together. The file retained the target, published layout and source
definitions. No test value or corresponding SHA-256 hash appeared. A fresh
restore contained no stored credential or bridge registrations.
`tests/test_backup_integrations.py` also covers existing local credentials
and older documents.

**Store backups privately.** The file includes location, display and app
settings, integration URLs and plain header values. Use named credentials
for secrets in custom headers. Avoid embedding them in URLs or ordinary
fields. Certificates, private keys, app state and caches are outside the
backup schema. When moving to another server, re-enter credentials, pair
devices and issue new links and ingest tokens.

## Prioritised findings

All five are P2. No critical defect was demonstrated in this review.
The evidence concerns packaging, coverage and user guidance.

| Bead | Observed gap and impact | Effort and verification |
|---|---|---|
| ph-fju | The download wording made an unconditional promise about secrets. Ordinary URL and header settings can still carry private data. Push and bridge exclusions were missing from the inventory. | Small. Review the download copy and test the contents list. |
| ph-8av | The original Python job reviewed 56 root pins. Optional integrations and the separate bridge lock were absent from the audit. | Small. Compare exported pins to both full locks and run the job on hosted CI. |
| ph-ype | The served bundle lacked React, React DOM and Scheduler permission notices. The same output ships in wheels. | Small. Compare each emitted notice with the installed licence and inspect the wheel. |
| ph-7tn | Firmware packaging paths copied different licence sets. HUB75 and shared library notices were missing from some outputs. | Small. Check the board-specific artifact and web flasher trees against [firmware licensing](../firmware/LICENSING.md). |
| ph-sdc | The Windows bridge job uploaded only an executable without a dedicated third-party notice check. Its contents were not inspected here. | Medium. Verify the notices against the actual bundled dependencies and inspect a Windows artifact. |

## Dependency and distribution evidence

- The updated [CI job](../.github/workflows/ci.yml) exports both projects
  with all groups and extras. It removes platform markers **only** from
  temporary advisory lookup lists. Installation still uses the locks.
  Local comparisons matched all 58 registry pins in the root lock and 31 in
  the bridge lock, including zeroconf, pyirsdk, PyInstaller and Windows
  dependencies. Strict pip-audit 2.10.1 reported no known advisories for
  either list. [Dependabot](../.github/dependabot.yml) schedules weekly
  updates for both uv projects, npm and GitHub Actions.
- The runtime npm audit returned zero advisories for the three installed
  production dependencies. This excludes frontend development dependencies.
  These lookups are a snapshot. They do not assess novel defects, firmware
  library internals, third-party plugins or the host OS.
- Vite now emits `third-party-licenses.json` from the bundled modules.
  After `npm run build`, run `node --test dev/notices.test.ts` in
  `frontend/`. A local isolated build and wheel inspection matched all
  three MIT texts to the installed files. Keep the index link so the
  release check verifies the file is packaged.
- Installed Python package metadata identifies FastAPI and Pydantic as MIT,
  Uvicorn and HTTPX as BSD-3-Clause and Pillow as MIT-CMU. The server wheel
  declares dependencies separately. The frozen Windows executable needs
  its own inventory. Its current build selects iRacing and omits optional
  mDNS discovery. See [credits](credits.md) for fonts and other assets.
- Follow the separate firmware distribution rules, especially the
  CrowPanel e-paper build linking GPL-3.0 GxEPD2 and its corresponding
  source requirement. A notice file alone cannot satisfy every board's
  distribution requirements.

## Verification limits

The targeted server suite passed 169 tests with temporary data and a
simulated paired device. After revising the backup guidance, all six focused
export and restore tests passed again. Chromium downloaded a backup from the
updated dialog at 1280×900 and 390×844 with no console errors.

On macOS the bridge suite passed 55 tests with one Windows profile check
skipped. A separate locked Python 3.11 build ran the frozen version command.
The archive contained the expected Python modules and excluded zeroconf.
A local ZIP round trip preserved the executable and all six notice files
byte for byte. The Windows job checks the actual downloaded artifact.
Hosted workflow results belong to ph-n7b, and a real Windows bridge and
simulator check belongs to ph-057. Private vulnerability reporting must be
enabled in repository settings by an authorised owner. This review did not
deploy a service, test physical hardware or use owner credentials.
