# Flight simulators

Status: data path ready, **no display app yet** · Checked 2026-11-29

What exists today: the [PixelHub Sim Bridge](sim-bridge.md) reads Microsoft
Flight Simulator 2020/2024 through SimConnect and streams it to PixelHub, which
validates it and keeps the latest values (`sim: "msfs"`). A flight-sim app to
draw it is the next piece of work.

## Setting up MSFS

1. Install the MSFS SDK on the gaming PC (in the sim: Options → General →
   Developers → Developer Mode on; then the SDK installer from the Dev Mode
   menu). The bridge uses the SDK's `SimConnect.dll` (it is not bundled; see
   [licensing](sim-bridge.md#licensing)). If it is installed somewhere
   unusual, set `simconnect_dll` in the bridge's config.
2. Set up and run the bridge as in [sim-bridge.md](sim-bridge.md#setting-it-up);
   `pixelhub-sim-bridge check` reports whether SimConnect.dll was found.
3. Start a flight. Settings → Sim bridge shows *Microsoft Flight Simulator:
   running*.

The bridge runs alongside Volanta, Navigraph and other SimConnect add-ons
(SimConnect serves several clients; not tested here).

## What the bridge sends

- **Telemetry** (at most 15 per second, only on change, at least once a
  second): position, MSL/indicated/above-ground altitude, IAS/TAS/GS, vertical
  speed, magnetic and true heading, on ground, parking brake, engines running,
  gear handle, flap index, fuel (US gal and lb) and total fuel flow, autopilot
  modes and selected altitude/heading, COM1/COM1 standby/COM2/NAV1/NAV2 and the
  transponder (BCO16 decoded), the GPS flight plan (next and previous
  waypoint, distance and ETE to it, ETE to destination, waypoint index and
  count, approach airport), whether the sim is paused.
- **Session**: aircraft title, ATC id, model, type, airline and flight number.
- **Events**: `takeoff` (ground to air above 40 kt IAS) and `touchdown` with
  the landing rate in fpm (from the sim's `PLANE TOUCHDOWN NORMAL VELOCITY`,
  else the vertical speed sampled just before contact on a definition read
  every second simulation frame) and peak g; bounces within 5 s are ignored.

## Other sources (researched, not implemented)

Findings with URLs are in [sim-bridge.md](sim-bridge.md#research-notes-checked-2026-11-29):

- **Volanta** has no public or local API, so there is no Volanta source; the
  bridge reads the same simulator data.
- **VATSIM** (`data.vatsim.net/v3/vatsim-data.json`, every 15 s, public) and
  **IVAO** (`api.ivao.aero/v2/tracker/whazzup`, public) can follow an online
  flight by CID/VID or callsign without any bridge.
- **SimBrief** (`xml.fetcher.php?username=…&json=v2`) gives the planned
  route, times and fuel of your latest OFP.
- **X-Plane 12**'s local web API (`localhost:8086`) would make an X-Plane
  adapter straightforward.
