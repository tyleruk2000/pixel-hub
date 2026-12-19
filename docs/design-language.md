# Matrix design language

Guidance for app screens on the LED matrix (reference size 128×64). It draws
on what works in single-purpose commercial LED boxes, but PixelHub uses its own
artwork, wordmarks and layouts. Do not copy third-party branding or imagery.

## The shared frame

Every information screen uses the same four-part frame, provided by the SDK so
apps do not re-implement it:

```
┌──────────────────────────────────────────┐
│ TITLE                        CONTEXT     │  header, small font
│━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━│  1 px status rule
│                                          │
│                 body                     │
│                                          │
│──────────────────────────────────────────│  dim 1 px rule
│ footer: one line of secondary context    │  footer, small font
└──────────────────────────────────────────┘
```

- **Header** — what this is (left) and where we are in it (right):
  `WEATHER  LONDON`, `LIVE  L63/71`, `NEXT  FP1`.
- **Status rule** — a single pixel row whose colour carries state at no extra
  cost: neutral accent normally; green, amber or red for app-defined states;
  dim grey for stale data.
- **Body** — one idea per screen.
- **Footer** — secondary context or a ticker: `FRI 17:30 25C DRY`. Stale data
  is flagged here (`DATA 14M OLD`).

Full-bleed screens (clock, alerts, animations, test patterns) may drop the
frame.

## Body patterns

| Pattern | Use | Notes |
|---|---|---|
| Hero value | Clock, countdown, temperature | Large digits, small dim labels beneath (`DD HH MM SS`) |
| Subject card | One aircraft, one satellite pass, now-playing | Icon block left third; identity and status right; full-width detail rows below; progress as a 1–2 px bar |
| Table | Standings, departures, spots | Five rows at 128×64; alternate faint row bands; page five at a time instead of scrolling; colour only where it means something |
| Map / plot | Circuit, ground track, sparkline | Thin lines, at most three colours |
| Takeover alert | Aircraft overhead, safety car, service down | Large two-line message with a footer detail; rate-limited by the scheduler; always returns to what was showing |

## Rules

- Integer coordinates, bitmap fonts, no anti-aliasing.
- Mostly black. Lit pixels are information; black is contrast and saves power.
- Colour is semantic: green good or gaining, red bad or losing, amber caution,
  white primary text, dim grey labels.
- Never show a blank screen. An idle state shows something useful (time,
  weather, next event) and says plainly why there is nothing else
  (`SKY IS CLEAR`).
- Never invent data. Missing values render as `--`.
- Use the beacon for a pending first reading and the warning triangle for
  a failed fetch. Keep the words when space is tight. Never display a raw
  provider exception. On both colour and paper, leave the update time
  unknown until the first successful reading.
- Rotation should follow context (time of day, event phase), not loop blindly.

## Gaps in existing products that PixelHub addresses

Brightness and night dimming, a web UI usable from any device (not one paired
phone), multiple sources in one rotation, useful idle screens, and local data
sources that work offline.

## Lessons from flight-tracker displays

Applied to the aircraft and airport apps, and worth keeping in mind elsewhere:

- **Lead with identity, then one line of numbers.** Who it is, where it is
  going, what it is — in that order and at the largest size — then a single
  compact metrics line. Equal weight for every field reads as noise.
- **Offer two densities.** A friendly layout (names, routes, a plain-language
  status sentence) and a technical layout (labelled, compact metrics). Let the
  user choose; do not average them.
- **Status sentences use only data we hold.** "Climbing through 4,100 ft" is
  fine. "Arriving in 25 min" appears only when it can be estimated honestly,
  and is marked `EST`.
- **One block of colour per screen.** A tinted glyph or swatch carries
  identity; everything else stays neutral.
- **Edges are free.** A one-pixel progress line along the bottom edge, or a
  `+3` overflow marker in a corner, adds information without taking a row.
- **Drop what has gone.** Landed or unseen items leave the screen promptly, and
  an outage shows the stale-data frame, never a frozen card.

# High-resolution design language

E-paper and colour (LCD, AMOLED) screens get native layouts drawn with scalable
type, not the matrix screens scaled up. Two styles share one set of SDK helpers
(`pixelhub.sdk.hires`, `page`, `panels`, `charts`, `vector`, `icons`, `labels`,
`flaps`, `mapping`), so an app writes one layout function and lets the `Style`
decide how it looks. Layouts measure the canvas (`Metrics`: a type scale and
spacing from the canvas area; `tall` and `wide` from its shape) and never test
for a display model.

## E-paper: ink on paper

- **Black ink on white paper.** No greys unless the display reports grey levels
  (`Style.paper(grey=True)`), and then sparingly. Every pixel is 0 or 255, so
  the MONO1 encoder has nothing to threshold away (tests assert this).
- **Type does the work.** IBM Plex Sans, crisp 1-bit; nothing below 13 px, and
  semibold below 18 px (regular strokes break up at small sizes). Hierarchy
  comes from size and weight: one large reading, a few medium lines, small
  letter-spaced labels.
- **Generous margins, hairline rules.** A 2 px rule under the header, 1 px rules
  between table rows and sections. No panels or fills.
- **Tints are patterns.** Where a screen would use a tint, paper uses a tested
  1-bit `Pattern`: `DOTS` (sky, areas under curves, water), `GRID`, `DIAGONAL`
  (land, hills, hatched shapes), `CROSS` (a dark tint), `CHECKER` (bars).
  Patterns are phased to the canvas, so neighbouring fills tile.
- **Icons are bold line art** (`sdk.icons`): outlines knocked out of solid
  shapes, strokes at least 1.5 px.
- **Emphasis without colour.** Caution is semibold; an alert or a cancellation
  is an inverse block; a cancelled service is struck through.
- **Nothing moves.** No animation, scrolling, blinking or rotating pages: paper
  shows the most important item (the nearest aircraft, the first station).
- **Refresh-aware.** Every refresh flashes the panel. Apps implement
  `next_change` (the next minute for clocks and boards, the next data update or
  hour for weather, 10-minute steps for the sun) and draw nothing that changes
  sooner: positions are taken per minute, numbers are rounded (`quantise`,
  altitudes to 100 ft, speeds to 10 kt, distances to 0.5 km), countdowns round
  up to whole minutes. A frame that has not changed is not sent again.
- **Show when the page was updated.** Paper keeps its last image when the server
  has gone. The footer shows the fetch or calculation time (`Updated 14:05`)
  and marks stale data with an inverse `STALE 2H` block. For a waiting or
  failed feed with no successful fetch, show `Updated --` or just `--` if
  space is tight. A retry must never advance the displayed fetch time.

## Colour: the instrument panel

- **True black** background (AMOLED-safe), near-black panels with hairline
  borders and radius 2–4 px, the web UI's tokens (`ink #d9ddd5`, `ink-dim`,
  `hairline #262d30`).
- **Restrained signals.** Amber (accent, caution), green (good), red (alert),
  violet (simulated). One block of identity colour per page (an airline swatch,
  a flight category); everything else neutral.
- **Technical typography.** Anti-aliased Plex Sans; small upper-case labels with
  letter spacing over large semibold readings.
- **Real charts.** Anti-aliased lines with soft gradient areas, rounded bars,
  arc gauges, compass roses, polar plots, maps.
- **Touch.** Apps with several items step through them with `on_input`
  `next`/`previous`; timed rotation continues from there.
- **Gentle motion only** where it carries meaning: the radar sweep, a split-flap
  flip when a value changes (deterministic from `ctx.now`, at most 15 distinct
  frames a second, settled within half a second).
- **AMOLED care.** `apply_burn_in_shift` moves the finished frame by one pixel
  through nine positions, once a minute, on OLED and AMOLED displays; large
  bright areas (a daytime sky) are dimmed there.

## Page furniture

`draw_page(canvas, ctx, style, title=, context=, footer=, data=, updated=,
status=)` draws, in either style:

```
┌────────────────────────────────────────────────────────┐
│ Title (semibold)                     context (muted)   │  narrow pages: context below
│ ▬▬▬━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━│  colour: accent bar + hairline
│                                                        │  paper: a solid 2 px rule
│                        body                            │
│                                                        │
│────────────────────────────────────────────────────────│
│ footer (source, attribution)   Updated 14:05 [STALE][SIM]│
└────────────────────────────────────────────────────────┘
```

Empty states use `draw_page_notice` (a calm sentence, never a blank page) and
`draw_page_data_notice` (`Waiting for data`, `No data · Retrying`).

## Building blocks

| Helper | Use |
|---|---|
| `stack`, `grid` | Responsive splits: fixed pixels and shares |
| `panel` | A card (colour) or a titled section (paper) |
| `value_tile` | Label, a large value with its unit, one line beneath |
| `table` | Banded (colour) or ruled (paper) rows with emphasis per cell |
| `line_chart`, `bar_chart`, `gauge`, `compass_rose`, `Polar` + `polar_grid` | Charts and instruments |
| `draw_icon` | Weather, sunrise/sunset and wind icons in both styles |
| `place_labels` | Labels for many points without overlaps (radar, maps) |
| `draw_flaps` + `FlapBoard` | Split-flap rows that flip on change |
| `draw_basemap`, `draw_places` + `sdk.mapping` views | Vector world maps (Natural Earth 110m/50m): land, coasts, lakes, islands, borders and city names, antimeridian-safe |

## Native pages

| App | Pages |
|---|---|
| Clock | Large time and date |
| Weather | Now, the next 24 hours, five days, wind and sun on one page (paper: a calm typographic page) |
| Aircraft | `view`: `card`, `radar`, `route`, `split_flap`, `sky`, `track` (tracked flights; also the idle page); small radar, route and track views on the matrix too |
| Airport board | `view`: `board` (arrivals and departures side by side) or `runway` (the runway in use, finals and departures) |
| UK rail | A full station board: departures, the next train with its calling points, the disruption notice |
| Sun & moon, HF conditions, Satellites, Countdown | One page each |

The remaining built-in apps also have [native pages](native-layouts.md).
A plugin that declares only the matrix profile uses the integer-scaled fallback.

## Track a flight

The page for following a named flight (a relative's, say) anywhere in the world.
The information comes in the order the reader asks for it:

1. **The headline is the answer.** `Papa lands in ~4 h 26` with an `EST` chip, or
   `Papa landed at 08:21`, `Papa is on the ground at BLR`, `Papa last seen at 03:04`,
   `Looking for Papa`. The label and the verb (`lands` or `arrives`) are the
   owner's. The time to touchdown is the only estimate on the page, and it is
   always marked.
2. **The map is the hero.** It is an equirectangular view fitted to the great
   circle, with the standard parallel at the route's middle latitude. Land is
   dark and borders muted on colour; on paper the land is a light 1-bit dot tint
   with hairline coasts. The part already flown is solid (amber on colour, 3 px
   ink on paper) and the rest is dashed. The origin has a filled dot and the
   destination a ringed target, each labelled with its IATA code in semibold.
   City names fill the remaining space without overlaps. The aircraft is drawn
   as the type's side profile at its position, facing its way on the map, and
   only while airborne or lost: on the ground the airport marker says it all.
3. **Facts in small type.** The route with times (`Bengaluru → London 07:30
   est`), altitude, speed and phase from the vertical rate, `early`/`late` only
   against a scheduled time the owner typed in, distance flown and to go, and
   `near <city>`.
4. **The header carries the identity and the age.** `FLIGHT BA118 · BAW118 ·
   BRITISH AIRWAYS · G-ABCD` on the left. On the right, `Seen 1m ago` (colour)
   or `Seen 03:04` (paper), when the page was updated, and STALE/SIM chips.

Wide strips (792x272) put the facts in a column beside the map. Tall screens
wrap the headline onto two lines and keep the map at most 1.15x as tall as it is
wide. Paper counts the time to touchdown from the start of each five-minute
window and rounds up, so the page changes at most every five minutes and is
never early. The 128x64 matrix shows `TRACKING`, the label and `~4H27`, a bowed
arc between the two codes with the flown part lit, and the aircraft as a dot.

## Original artwork only

Aircraft are PixelHub's own side elevations, in the manner of fleet charts and
technical profile art: level drawings with restrained proportions from published
dimensions (length by ICAO type, fuselage fineness, fin, wing and engine
placement), built from smooth curves. Colour: a white-to-light-grey fuselage
with soft shading, hairline edges, a thin window line, and the airline accent at
reduced saturation on the fin and a thin cheatline only (neutral grey-blue for
unknown operators). Paper: a hairline technical drawing with sparse hatching on
fin and nacelles. In the sky view they share one scale from their real lengths,
pitch only by their actual climb angle and are placed by altitude, with small
captions on hairline leaders. No logos, no livery patterns, no copied layouts or
branding from commercial products. Skies, icons, maps and boards are drawn from
Pillow primitives in this repository; see [credits.md](credits.md) for the
bundled third-party material and the options that were considered.
