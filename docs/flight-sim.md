# Flight simulators

Tested with recorded and simulated flights. Live MSFS hardware checks are pending.

![SIM · Flight route between Jersey and Guernsey](../tests/golden/flightsim_map_800x480_colour.png)

The [PixelHub Sim Bridge](sim-bridge.md) reads Microsoft
Flight Simulator 2020/2024 through SimConnect and streams it to PixelHub, which
validates it and keeps the latest values (`sim: "msfs"`). The Flight Simulator
app reads those values for instruments, flight progress, a Natural Earth route
map, systems, radios and a touchdown card. Its matrix and colour layouts have
all five pages. E-paper shows the route and refreshes on minute boundaries.

## Choose a display

Select the screen in the header, then open **Applications → Flight Simulator**.
Choose **Default page** and save. Use **Automation** to add a time window, or
choose Flight Simulator as the single app in that screen’s device settings.
The next and previous inputs step through the pages. Home returns to the
configured page. On a 64×32 panel, the systems page focuses on autopilot,
fuel and flow. Radios shows COM1, its standby frequency and the transponder.
The full instrument set is available at 128×64 and on colour displays.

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

The bridge is expected to run alongside Volanta, Navigraph and other
SimConnect add-ons. SimConnect supports multiple clients. This combination
has yet to be tested here.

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

## Display data

The implementation prefers the latest fresh simulator telemetry. The GPS
destination ETE is used when available. The fallback uses remaining distance
and current groundspeed and is labelled `EST`. Remaining distance to the
airport is also an estimate. It follows an imported navlog when the next GPS
fix identifies one leg unambiguously, otherwise it uses direct distance.
Distance flown requires continuous samples from an observed takeoff. Unknown
readings show `--`. The GPS approach airport supplies the destination when
available.

The bundled synthetic MSFS flight can be played through Settings → Data sources
→ Sim Bridge. Replay frames carry the `SIM` marker. The recording ends with
a `LANDING -142 FPM` result. Automation receives `flightsim.flight_started`,
`flightsim.takeoff`, and `flightsim.landed`. The landing event carries the
touchdown rate in its detail. Telemetry gives no reliable top-of-descent
marker.

## Optional sources

- **VATSIM.** The Flight Simulator settings accept a VATSIM CID or callsign.
  A configured CID takes precedence. To try the simulated VATSIM source,
  use CID `42` or callsign `PIX214` with the Sim Bridge disconnected. A matched
  pilot can supply the network position and filed endpoints when the bridge
  is unavailable. Simulator-only readings stay unknown in this mode.
- **SimBrief.** Enter your Navigraph alias in Flight Simulator settings and
  save, then use **Import SimBrief plan** in the web app controls. Shared
  actions affect every display that uses the defaults. Save an independent
  copy on a display before importing a plan for that display alone. A display
  can also request an import with the `refresh` input.
  Import is an explicit request for your latest generated operational flight
  plan. It sends your alias to SimBrief even if telemetry is simulated.
  The imported plan stays in app-instance memory. The app uses the
  endpoint, route, time and fuel fields it can read.
- **Volanta**, **IVAO**, and **X-Plane** are covered in the
  [Sim Bridge research notes](sim-bridge.md#research-notes-checked-2026-11-29).

See [data sources](data-sources.md) for verification, limits and attribution.
