# iRacing

The `iracing` app (catalogue section *Sport*) turns a PixelHub display into a
sim dash and timing screen for your own iRacing sessions. Data comes from the
[PixelHub Sim Bridge](sim-bridge.md) on the PC that runs iRacing; nothing is
fetched from iRacing's servers.

![Simulated iRacing dash in third gear with shift lights above, lap and position on the left and estimated fuel range on the right](../tests/golden/iracing_dash_800x480_colour.png)

## Pages

| Page | Matrix (128×64, 64×32) | Colour (800×480 LCD and other sizes) |
|---|---|---|
| **Dash** | Shift lights across the top, flag colour on the status rule, big gear (red at the shift point), position in class (and overall), lap n/total and laps or time to go, speed, fuel and laps of fuel (EST), delta to best as a number and a ±2 s bar, incidents (x/limit), last lap | 15 shift lights with the car's own RPMs, an RPM bar with the shift point, a huge gear and speed, tiles for position, lap, last/best lap, delta (with bar), fuel (EST laps), incidents; the flag as a band across the bottom. A wide, low screen (e.g. 792×272) gets two tiles a side |
| **Timing** | Last, best, delta to best / optimal / session best | The same as tiles, plus the current lap |
| **Relative** | The cars around you on the road: class position, car number in its class colour, short name, gap (+ ahead, − behind); a car a lap ahead in red, a lap down in blue, cars in the pits dimmed with PIT | Adds licence and iRating, and a class colour bar |
| **Standings** | Paged; your class only by default (multi-class), gap to the class leader | Same, with licence and iRating |
| **Fuel & tyres** | Fuel, measured use per lap, laps of fuel and fuel to add to finish (all EST); tyre wear while in the stall | Tiles, plus wear and carcass temperatures per tyre while in the pit stall; otherwise says iRacing measures tyres in the pits only |
| **Session** | Track, air/track temperature, strength of field (EST), your iRating and licence | Tiles, plus session type and length |

While you drive (on track, not in the pit stall) the dash stays up; the other
pages rotate when you are in the pits or not in the car (*Rotate while
driving* changes that). When a flag comes out (yellow, blue, white,
chequered, black, meatball, red, caution, debris) the matrix shows a
full-screen card for 3 s (*Flag cards* turns that off) and the status rule
stays in the flag's colour. With no data, a closed sim or stale data (5 s) the
app shows **NOT RUNNING**, or your last result.

**E-paper** gets one calm page, redrawn at most once a minute: your position
(class and overall), best lap, laps, incidents and iRating, live while you
drive and kept afterwards as *last session*.

Units follow Settings → units (km/h and litres, or mph and US gallons); the
app's settings can override speed and fuel units separately.

## How values are worked out

- **Shift lights** use the car's `DriverCarSLFirstRPM` … `SLLastRPM` from the
  session info; all lights are lit from the last, and they flash from
  `SLBlinkRPM`. Cars without them get no lights.
- **Fuel per lap** is measured by the app: fuel at each start/finish crossing,
  the last five laps, ignoring a lap during which fuel went up (a pit stop).
  *Laps of fuel* = fuel ÷ that average; *to finish* = laps to go (from
  `SessionLapsRemainEx` less the part of the current lap done) × average −
  fuel. All labelled **EST**; nothing is shown until a lap has been measured.
  Timed races show time remaining instead of a fuel-to-finish figure.
- **Relative gaps** come from `CarIdxEstTime` (iRacing's estimate of the time
  to reach each car's place on track), wrapped by your best lap (or the
  field's typical best): positive is ahead on the road.
- **Strength of field (EST)** is the mean iRating of your class: iRacing's
  own SOF formula is not part of the SDK.
- **Flags** decode `SessionFlags` with the SDK's `irsdk_Flags` bits; the most
  important flag set wins (black/disqualified, meatball, red, chequered,
  caution, yellow, debris, blue, white, green). Start-light and "servicible"
  bits are ignored.
- **Tyres**: iRacing reports wear and carcass temperatures while the car is
  in its pit stall (community reports; see [sim-bridge.md](sim-bridge.md)); the
  bridge sends them only then.

## Events

`update` runs once a second and raises events (source `iracing`) for the
Automation page's triggers:

| Kind | When | Notes |
|---|---|---|
| `iracing.session_start` | A new track or session is seen | Title e.g. "Race at Road Atlanta" |
| `iracing.on_track` | Every second while you are in the car with physics running | `hold_s` 30, dedupe key `iracing:on_track`: repeats keep one interruption alive |
| `iracing.flag_yellow`, `_blue`, `_white`, `_black`, `_meatball`, `_red`, `_caution`, `_debris` | A flag comes out | `high` priority for yellow, caution, red, black, meatball |
| `iracing.checkered` | The chequered flag | `high` |

### Switching the display when you drive

"Show iRacing when I go on track, back to the playlist when I leave": on the
**Automation** page add a trigger:

| Field | Value |
|---|---|
| Source | `iRacing` |
| Kind | `iracing.on_track` |
| Then show | The app that sent it |
| Show for | 30 s |
| At most | 24 h (86 400 s) |
| Cooldown, debounce | 0 |
| Quiet in night mode | Off, if you race late |

Each on-track event extends the interruption by 30 s, so the dash stays while
you drive and the display returns to what the schedule says about 30 s after
you get out of the car (or the sim or bridge stops). Because a trigger names
`iracing` as its source, the app keeps running in the background and notices
when you go on track. For flags only (for example on a second display), use
kind `iracing.flag_yellow` with *Show for* 15 s.

## Settings

`pages` (which pages rotate), `rotate_while_driving`, `page_seconds` (8),
`class_only` (standings), `speed_unit` and `fuel_unit` (`auto` follows
Settings), `flag_cards`.

## Testing and replay

Goldens for every page at 128×64, 64×32 and 800×480 colour, the wide LCD, the
e-paper summary, a flag card and the idle screens are rendered from the
bundled synthetic race (`tests/test_iracing_app.py`); turn on simulation mode
(Settings → Data sources → `sim-bridge`) to watch it loop on any display, or
run the bridge in replay mode.
