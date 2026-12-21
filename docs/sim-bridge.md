# PixelHub Sim Bridge

The bridge supports [iRacing](iracing.md), [Flight Simulator](flight-sim.md)
and [Forza Motorsport](forza.md) with optional SimHub forwarding. Live
Windows simulator checks are still outstanding.

![SIM · Gear, lap, fuel and delta for a simulated race](../tests/golden/iracing_dash_800x480_colour.png)

Simulators run on a Windows gaming PC; PixelHub usually runs on a Raspberry Pi.
The **PixelHub Sim Bridge** (`bridge/` in this repository) is a small Python
program for the gaming PC. It reads the simulator's telemetry and streams it to
PixelHub, where the [iRacing app](iracing.md) draws a dash, timing and
standings on LED panels, the 800×480 LCD and e-paper.

```
 gaming PC                                         Raspberry Pi
┌───────────────────────────────────────┐        ┌──────────────────────────────────┐
│ iRacing ── shared memory ─┐           │        │ /api/bridge/v1/stream (token)     │
│                           ▼           │  WS    │   validate · size cap · rate cap  │
│ MSFS ── SimConnect ──► adapters ──►   │ ─────► │   latest value per (sim, kind)    │
│            normaliser ─► throttle ─►  │ (HTTP  │        │                          │
│            mailbox (latest wins) ─►   │ fallback)  sim-bridge push provider      │
│            transport (backoff)        │        │   Snapshot · stale after 5 s     │
└───────────────────────────────────────┘        │        ▼                          │
                                                 │ iRacing app: update 1/s, frames  │
                                                 │ 10/s; events for the scheduler   │
                                                 └──────────────────────────────────┘
```

## Setting it up

1. **Settings → Sim bridge → New bridge token** in PixelHub. Copy the token
   (`phsb1_…`): it is shown once.
2. On the gaming PC install Python 3.11 or newer and
   [uv](https://docs.astral.sh/uv/), get a copy of PixelHub, and in its folder:

   ```console
   > uv sync --project bridge --extra iracing          # once; the extra is pyirsdk for iRacing
   > uv run --project bridge pixelhub-sim-bridge setup
   Server address: http://pixelhub.local:8080
   Bridge token: phsb1_…
   > uv run --project bridge pixelhub-sim-bridge run
   ```

   `setup` offers servers found by mDNS (`_pixelhub._tcp`, when PixelHub has
   discovery on under Settings → Network and the bridge has the optional
   `mdns` extra), checks the address with `GET /api/bridge/v1/info` and writes
   `%APPDATA%\PixelHub\Sim Bridge\config.json`. Logs go to `bridge.log` in the
   same folder (rotated at 1 MB). `pixelhub-sim-bridge check` says what works
   on this PC: config, iRacing support, SimConnect.dll, the server.
3. **Microsoft Flight Simulator**: install the MSFS SDK (Dev Mode → SDK
   installer). The bridge loads `SimConnect.dll` from the SDK
   (`MSFS2024_SDK`/`MSFS_SDK` environment variables or
   `C:\MSFS 2024 SDK\…`, `C:\MSFS SDK\SimConnect SDK\lib\`), or from the
   path in `simconnect_dll` in the config, or `PIXELHUB_SIMCONNECT_DLL`.
4. **Start with Windows**: press Win+R, type `shell:startup`, and put a
   shortcut there whose target is
   `uv run --project C:\path\to\pixel-hub\bridge pixelhub-sim-bridge run`
   (or the one-file `pixelhub-sim-bridge.exe run`). The bridge waits quietly
   until a sim starts and reconnects when PixelHub restarts.
5. **Switch the display automatically**: see the trigger recipe in
   [iracing.md](iracing.md#switching-the-display-when-you-drive).

The config file holds `server_url`, `token`, `sims` (default `["iracing", "msfs"]`, with `forza` opt-in),
`telemetry_hz` (15; 0.5–30), `standings_hz` (1; 0.1–2), `transport` (`auto`,
`websocket`, `http`), `simconnect_dll` and `log_file`.

### Without a simulator: replay mode

```console
$ uv run --project bridge pixelhub-sim-bridge replay --sim iracing --server http://pixelhub.local:8080 --token phsb1_…
$ uv run --project bridge pixelhub-sim-bridge replay --sim msfs --stdout     # print the messages
```

Replay runs the **real** adapters, normaliser, throttle and transport against
pure-Python fakes of the iRacing SDK and SimConnect, fed by deterministic
synthetic simulators (`pixelhub_bridge/synth.py`). It works on Linux and macOS.
The iRacing session is a GT3 car in a two-class race at Road Atlanta from the
end of lap 12 to the flag at the end of lap 16, with a local yellow, a 1x
off-track, a pit stop with tyre data in the stall, the white and chequered
flags, cool-down and the sim closing (about 9 minutes). The MSFS session is a
turboprop hop between Jersey and Guernsey (coordinates approximate): engine
start, taxi, take-off, climb to 4 000 ft, a continuous 3° descent and a
−142 fpm touchdown (about 14 minutes). **Both are synthetic, not recordings
of a real sim.**

PixelHub's simulation mode (Settings → Data sources) plays the same sessions,
exported at 2 Hz, from `src/pixelhub/integrations/simbridge/data/`; a bridge
test fails if those copies differ from a fresh export.

### A one-file Windows build

`.github/workflows/sim-bridge.yml` runs the bridge's tests on Linux and
Windows and builds `pixelhub-sim-bridge.exe` with PyInstaller. Keep the
`notices/` folder alongside the executable when distributing the artifact.
To reproduce the packaging steps in PowerShell 7 from `bridge/`, use a clean
`dist/` directory and run the following commands.

```console
> uv sync --locked --no-dev --extra iracing --group build
> uv run --no-sync pyinstaller --onefile --console --name pixelhub-sim-bridge --collect-submodules pixelhub_bridge --exclude-module zeroconf src/pixelhub_bridge/__main__.py
> uv run --no-sync pyi-archive_viewer -b -r dist/pixelhub-sim-bridge.exe > build/modules.txt
> uv run --no-sync python scripts/notices.py build/modules.txt dist
```

The packaging check inspects the frozen imports, copies licence files from
the build environment and checks the downloaded artifact against those
originals. When adding a runtime dependency, update `scripts/notices.py`
and inspect its licence and any bundled native components.

The Windows test job and PyInstaller build passed on GitHub Actions on 2026-11-29
(run 46320953866). This verifies tests and executable packaging, not operation with real simulators.
zeroconf (LGPL) is never bundled; the build prompts for the server address.

## The protocol (version 1)

`GET /api/bridge/v1/info` is public and returns
`{server, version, protocol, max_message_bytes, max_batch, rates}`.

`GET /api/bridge/v1/stream` (WebSocket) with
`Authorization: Bearer phsb1_…` on the upgrade (never in the URL). The server
sends `{"type": "welcome", "protocol": 1, …limits}`; then the bridge sends one
JSON message per text frame and the server sends nothing else. The fallback is
`POST /api/bridge/v1/messages` with `{"messages": [ … up to 32 … ]}` (256 KB),
answered `{accepted, dropped, invalid, errors}`.

```json
{"v": 1, "sim": "iracing", "kind": "telemetry", "seq": 812, "t": 1764400000.25,
 "data": {"speed_mps": 61.2, "gear": 4, "rpm": 8410, "lap": 14, "fuel_l": 4.6, "...": "..."}}
```

| `kind` | Sent | Data model |
|---|---|---|
| `status` | on change and every 5 s | `{connected, bridge_version, sim_version, detail}`; `connected: false` when the sim closes |
| `telemetry` | change-based, at most `telemetry_hz` (15), at least 1/s while a sim runs | `IRacingTelemetry` or `FlightTelemetry` |
| `session` | when iRacing updates its session info, else every 30 s | `IRacingSession` (track, session, shift-light RPMs, drivers with iRating, licence, class colour) or `FlightSession` (title, ATC identity) |
| `standings` | at most `standings_hz` (1) | `IRacingStandings`: per car position, class position, lap, lap fraction, `CarIdxF2Time`, `CarIdxEstTime`, lap times, pit road |
| `event` | as they happen | `pit_entry`, `pit_exit`, `lap` (iRacing); `takeoff`, `touchdown` with `fpm` and `g` (MSFS) |

The Pydantic models in `pixelhub/integrations/simbridge/protocol.py` are the
single source of truth. `protocol/sim-bridge/v1/messages.schema.json` is
generated from them (`uv run python scripts/gen_sim_bridge_schema.py`); a
server test fails when it is stale and the bridge's tests validate every
message it sends in replay against it. Units are fixed per field and named
in it (`speed_mps`, `fuel_l`, `altitude_ft`, `vs_fpm`); a value the sim does
not report, or reports as invalid, is `null`, never invented. The envelope is
strict; unknown fields inside `data` are ignored so newer bridges work with
older servers.

### Limits and semantics

- **Latest value wins**, end to end. The bridge's mailbox keeps the newest
  message per (sim, kind) and at most 32 events; anything older than 5 s
  when the link comes back is not sent. The server keeps one value per kind
  per sim and the last 16 events.
- **Server rate limits** per token and kind (messages/s, burst): telemetry
  30/30, standings 2/4, session 1/4, status 2/6, events 5/20. Excess is
  dropped and counted (shown under Settings → Sim bridge).
- **Size**: 64 KiB per message; a WebSocket that sends 20 invalid messages in
  a row is closed (code 4000). Revoking the token closes its sockets (4001).
  At most two sockets per token; at most 8 tokens.
- **Freshness**: the `sim-bridge` provider's snapshots go stale 5 s after the
  last message. When the sim closes the bridge sends `status` with
  `connected: false` and the server drops that sim's telemetry, session and
  standings, so nothing old is drawn as current.
- **Rendering is decoupled**: the iRacing app's `update` runs once a second
  (fuel tracking, events) and frames are drawn at 10 fps from the latest
  sample (`render_on_change` is off), so 15–30 messages a second never drive
  the renderer. E-paper gets a summary page at most once a minute.
- **The bridge never blocks the sim**: SDK reads run in their own thread,
  sleeping between polls (iRacing 30 Hz, MSFS 20 Hz; 0.5 s while no sim runs,
  probing for one every 5 s); the network side is asyncio with jittered
  backoff (1 s doubling to 30 s, 60 s after a rejected token). CPU use on a
  gaming PC is **unmeasured** (target: well under 1–2 % of one core).

### Security

A bridge token authorises one thing: sending telemetry to `/api/bridge/v1`. It
is stored as its SHA-256 (setting `sim_bridge`), is not part of backups, and
management endpoints ignore it (they need the session cookie). Failed
authentications are limited to 5 a minute per address (`429`). The token sits
in plain text in the bridge's config file. Saves use an exclusively created
temporary file in the same directory, then atomically replace the config;
failed saves preserve the previous config and clean up the temporary file.
On POSIX, the temporary file has mode `0600` before any token is written.
On Windows, the default location is `%APPDATA%\PixelHub\Sim Bridge\config.json`;
new files inherit the containing directory's ACLs. The bridge does not inspect
or set Windows ACLs, so keep this directory private to your Windows account,
especially if you choose a custom config path. Windows `stat` mode bits and
`chmod(0600)` do not prove that other accounts are denied access: Python's
Windows `chmod` only changes the read-only attribute. See
[Python's chmod documentation](https://docs.python.org/3/library/os.html#os.chmod)
and [Microsoft's file security documentation](https://learn.microsoft.com/en-us/windows/win32/fileio/file-security-and-access-rights).

On the LAN traffic is plain HTTP like every PixelHub display; HTTPS works when
the server has it on (`https://` server URL, `wss://` stream).

## Licensing

The bridge itself is MIT. The Windows artifact carries the original notices
for the bridge, Python, websockets (BSD-3-Clause), pyirsdk and PyYAML (MIT)
and PyInstaller (including the bootloader exception and runtime hook terms).
Optional zeroconf (LGPL-2.1) is excluded from the frozen executable.

**SimConnect route.** The established Python wrapper, *Python-SimConnect*
(PyPI `SimConnect` 0.4.26, last release 2020), is **AGPL-3.0**;
*pysimconnect* (PyPI 0.4.0, 2026-11-20) is MIT but **ships a copy of
Microsoft's `SimConnect.dll`** in its wheel. We could not find a statement
that the MSFS SDK's native DLL may be redistributed (two open questions on
devsupport.flightsimulator.com ask exactly that; FSX-era answers said no).
So the bridge binds the six SimConnect calls it needs with `ctypes`
(`sources/simconnect.py`) against the DLL the owner installs with the MSFS SDK,
and bundles no Microsoft binary. Structure layouts and enum values follow the
MSFS SDK documentation (`SIMCONNECT_RECV`, `SIMCONNECT_RECV_ID`,
`SIMCONNECT_RECV_SIMOBJECT_DATA`, `SIMCONNECT_DATATYPE`, `SIMCONNECT_PERIOD`,
`SimConnect_Open`, `SimConnect_RequestDataOnSimObject`); SimVar names and
units were checked against the SimVar catalogue scraped from the same docs
(pysimconnect's `scvars.json`).

## Research notes (checked 2026-11-29)

**iRacing SDK.** Telemetry is a read-only memory-mapped file
`Local\IRSDKMemMapFileName` plus the event `Local\IRSDKDataValidEvent`, with
variable headers, a YAML session-info string and rotating variable buffers at
60 Hz. We use [pyirsdk](https://github.com/kutu/pyirsdk) (MIT, 1.3.7 released
2026-10-03, PyYAML dependency): `startup()` first asks the sim's local status
page `http://127.0.0.1:32034/get_sim_status`, `freeze_var_buffer_latest()`
waits up to 32 ms for the data-valid event. Variable names and units are
from the SDK's published variable list (mirrored in goirsdk's
`variables.md`): `Speed` m/s, `FuelLevel` l, `FuelUsePerHour` kg/h,
`LapDeltaToBestLap` with `LapDeltaToBestLap_OK`, `SessionLapsRemainEx`,
`SessionFlags` (irsdk_Flags), `CarIdxF2Time`, `CarIdxEstTime`,
`CarIdxLapDistPct`, `PlayerCarMyIncidentCount`, `PlayerCarSLShiftRPM` and
`DriverInfo.DriverCarSL{First,Shift,Last,Blink}RPM`. Tyre wear (`LFwearM`…)
and carcass temperatures are, by community reports (e.g. SimHub support
threads), only updated in the pit stall; we could not find this in iRacing's
own docs, so the bridge sends tyre data only while `PlayerCarInPitStall` and
the app says "in the pits only". The official SDK documentation sits behind
the iRacing members' forum and was not read directly.

**iRacing Data API** (career stats, `members-ng.iracing.com`): access now
needs a registered OAuth client (`oauth.iracing.com`, "Data API workflow",
audience `data-server`), and iRacing's support article *OAuth Client
Credentials* (last modified 2026-03-23) says creation of new client IDs is
**paused** "while we evaluate existing 3rd party usage". Not implemented:
live SDK data only. iRating and licence come from the session's DriverInfo.

**Volanta** (Orbx). volanta.app, its features and terms pages, its feedback
board and support portal list **no public API, local API, WebSocket, webhook
or data export**; the terms forbid decompiling or reverse-engineering the
desktop app. Volanta's own flight tracking and online-network traffic are
in-app features. So **there is no Volanta integration**: we do not scrape or
reverse-engineer private endpoints. The bridge reads the same simulator data
Volanta does (SimConnect) and SimConnect accepts several clients at once, so
both can run side by side (expected from SimConnect's design; **not tested
here**). If Orbx publishes an API, it can become another source for the
flight-sim app.

**VATSIM** (for following online flights without a bridge): the status
document `https://status.vatsim.net/status.json` lists
`https://data.vatsim.net/v3/vatsim-data.json`, regenerated every 15 s
(vatsim.dev, "Get network data"; `cache-control: max-age=15` seen live),
public and without authentication; the document is about 1.1 MB. Pilots carry
`cid`, `callsign`, `latitude`, `longitude`, `altitude`, `groundspeed`,
`heading`, `transponder` and `flight_plan` (`departure`, `arrival`,
`aircraft_short`, `route`, `deptime`, `enroute_time`). No terms beyond
"Copyright VATSIM Inc." were found on vatsim.dev. **Not implemented yet.**

**IVAO**: `https://api.ivao.aero/v2/tracker/whazzup` answered publicly (about
360 KB) with `clients.pilots[]` (`userId`, `callsign`, `lastTrack` with
position, `onGround`, `state`, and `flightPlan` with `departureId`,
`arrivalId`, `aircraft`). Terms not checked. **Not implemented yet.**

**SimBrief**: `https://www.simbrief.com/api/xml.fetcher.php?username=…&json=v2`
(or `userid=`) returns the user's latest OFP; an unknown user answers HTTP 400
with `{"fetch": {"status": "Error: Unknown UserID"}}` (seen live). Navigraph's
developer page documents the endpoint and `json=1`; their forum recommends
`json=v2`. Field names (`origin.icao_code`, `pos_lat`, `navlog.fix[]` with
`ident`, `pos_lat`, `pos_long`, `stage`, `altitude_feet`) are from the MSFS
avionics framework's `SimbriefOfp` types; empty values arrive as `{}`. The
developer terms page returned 404. **Not implemented yet.**

**X-Plane 12** has a built-in web API from 12.1.1 (REST and WebSocket on
`localhost:8086`, `/api/v1`…`/api/v3`, datarefs by id), which would make an
X-Plane adapter a small HTTP client; FSUIPC/XPUIPC are alternatives for older
sims. Notes only: **not implemented**.

## Verified and unverified

| Item | Status |
|---|---|
| Ingest protocol, token auth and scope, limits, malformed input, revocation (WebSocket and HTTP) | **Verified** by tests against the real ASGI app |
| Push provider freshness: data goes stale 5 s after the last message; sim closed → idle screen | **Verified** by tests (virtual clock) |
| Bridge replay → real uvicorn server → iRacing app on the main display (`tests/test_sim_bridge_e2e.py`) | **Verified** on Linux |
| Every message the bridge sends in replay matches the generated JSON Schema | **Verified** (bridge tests, jsonschema) |
| iRacing adapter and normaliser | Verified **against a pure-Python fake of pyirsdk**; **unverified against iRacing** (no Windows, no iRacing) |
| pyirsdk calls used (`startup`, `is_initialized`, `is_connected`, `freeze_var_buffer_latest`, `session_info_update`, item access) | Read from pyirsdk 1.3.7's source; unverified live |
| iRacing variable names and units, irsdk_Flags bit values | From the SDK's variable list and pyirsdk's `Flags`; flag decoding tested against those values |
| Tyre data only in the pit stall | Community reports; not in official docs we could read |
| SimConnect ctypes client, structure layouts, SimVar names/units | From the MSFS SDK documentation; tested against a fake that packs data the documented way; **unverified against MSFS 2020/2024** |
| SimConnect coexisting with Volanta | Expected from SimConnect's design; **not tested** |
| Windows test job and PyInstaller build | **Passed** on GitHub Actions, 2026-11-29 (run 46320953866); real simulator operation remains unverified |
| mDNS discovery in the bridge | Written against zeroconf's documented API; not exercised in tests |
| Bridge CPU use on the gaming PC | **Unmeasured** |
| Replay sessions | Synthetic, generated deterministically; not captured from real sims |

## Not done yet

Tracked for a follow-up; see the report in the change that added this page.

- **Flight-sim app** (`flightsim`): the bridge's MSFS adapter and the server
  side (`FlightTelemetry`, `FlightSession`, takeoff/touchdown events, the
  bundled flight recording) are done; no app draws them yet (PFD-lite,
  progress, map, systems, radios, landing card).
- **VATSIM, IVAO and SimBrief providers** for that app (endpoints above).
- **X-Plane adapter** in the bridge.
- **A local settings page in the bridge** (today: `setup` prompts and the
  JSON file) and a tray icon.
