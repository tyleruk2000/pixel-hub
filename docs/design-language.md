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
