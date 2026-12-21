# Native display layouts

The server draws each built-in app at the display's own size. A colour panel
uses a dark background and scalable type. A monochrome e-paper panel uses
black ink on white, usually with an update time at the bottom. LED matrices keep
their own pixel art.

Compare the simulated weather forecast on colour and e-paper. Each layout uses its own type, spacing and chart style.

![SIM · London weather with a temperature curve and five-day forecast](images/apps/weather.png)

![Simulated weather on wide e-paper with a monochrome graph and forecast columns](../tests/golden/hires_weather_sim_eink_792x272.png)

The [app gallery](apps.md) shows every colour layout at 800 × 480. On an
LED matrix, the same server draws the pixels at the panel’s resolution.
Here the emulator enlarges a 128 × 64 departure board.

![Simulated departure board at Wandsworth Town with platform and delay information](images/led-rail.png)

## What changes between displays

| App | Colour | E-paper |
|---|---|---|
| World clocks | Local date, time zone and time for every configured city, with the home clock highlighted | All cities together, with date offsets relative to home |
| Timers | Time remaining to the second, a progress dial and the phase end time | Whole minutes rounded up, with a wake requested at the end of the phase |
| Messages and alerts | Wrapped type, the chosen message colour and border, or the alert priority and detail | First message page, with high and critical alerts shown in reverse type |
| Dashboard tiles | One to six readings per page with configured units, thresholds, indicators, gauge bars and history traces | First page, with written threshold and freshness markers |
| Feed | A lead headline and the next items, where available | The first headlines, with no scrolling |
| Transport for London | Disruptions first, followed by favourite lines and arrival predictions for configured stops | The first status page, or the first stop if line status is off |
| Airport weather | METAR readings, raw report and optional TAF periods in UTC | The first station's latest observation |
| Formula 1 | Selected season pages, standings, race timing and circuit with car positions where available | The first enabled season page, or the leaders during a replay or live session |
| Screensavers | Animated scenes at up to 15 frames per second and an optional clock | A still print of the chosen scene, or the starfield in cycle mode |
| Test pattern | Selected diagnostic pattern at the panel's full resolution | A fixed edge, registration and monochrome pattern test |

When a colour page has several items, **Next** and **Previous** step through
them. Automatic rotation continues from that selection. On e-paper the page
stays put. Apps can request a wake when the next reading or minute is due.
The panel's own refresh limit still applies, so a short timer can finish before
a sleeping screen wakes up.

A **SIM** label marks simulated feeds. A **STALE** label shows that a source
has stopped updating. An unavailable value appears as `--`. Colour and paper pages
show the last successful fetch time, or the calculation time for a computed
page. When a feed is waiting or has failed before its first reading, the
shared footer shows `Updated --` (just `--` when space is tight).
Retrying alone leaves that stamp unchanged.
For airport weather, the observation or forecast issue time appears separately
in UTC. These pages are for information only and are unsuitable for flight planning.

## Checking e-paper refreshes

In a software check, Weather rendered at 792×272 every five minutes from
00:00 through 00:55 UTC. The device protocol encoded each page as MONO1.
The table counts distinct frame IDs across those 12 checks.

| Weather input | Previous footer | Current footer |
|---|---:|---:|
| Waiting for the first reading | 12 | 1 |
| Same error before any reading | 12 | 1 |
| One successful fetch held for the hour | 1 | 1 |
| Identical readings fetched successfully every five minutes | 12 | 12 |

Only the time digits changed between successive successful fetches. The
server can answer an unchanged frame request with HTTP 304. A sleeping
device can still wake to check. Actual flashes and ghosting depend on the
panel. Follow the [CrowPanel checks](owner-verification.md) before changing
how often successful fetches update the visible time.

See [Devices](devices.md) for display selection and [Design language](design-language.md)
for the shared layout rules. Third-party apps that declare only a matrix profile
still use the [scaled fallback](plugins.md#other-displays-render-profiles-and-input).
