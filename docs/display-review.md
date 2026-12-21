# Native display review

The first pass in December 2026 compared 620 representative reference images from
the display catalogue, including Space and Radio Activity. Contact sheets
made density and alignment differences visible across apps. The review used
nearest-neighbour enlargement for the LED grids, then checked the changed
images separately. This was a software review using fixed inputs. It does
not establish viewing distance, glare, refresh timing or contrast on hardware.

| Screen size | Images reviewed | Focus |
| --- | ---: | --- |
| 64×32 | 174 | Distinguishing adjacent numbers, status tags and abbreviated names |
| 128×64 | 201 | Reading order, table spacing and alert cards |
| 792×272 | 89 | Wide pages, one-bit maps and separation between readings |
| 800×480 | 88 | Visual hierarchy and use of space |
| 240×536 | 68 | Narrow portrait layouts and line breaks |

## Browser and computer review

On 21 December 2026 the ph-dk9 review covered 173 browser views at 1280 and
360 pixels wide, including all 55 shared app forms at both widths. It checked
for horizontal page overflow, controls beyond the viewport and uncaught
browser errors. The laptop tour loaded every app at both LED sizes, 792×272
e-paper, 800×480 LCD and 240×536 portrait, with all 275 images matching the
requested dimensions. The preview uses fixed samples, so time and motion
are intentionally frozen.

A separate disposable hub ran in simulation mode with London as its
location. In the dashboard designer we switched one live app widget through
all 55 apps and inspected the rendered frames at 704×368. This exercise
checks software rendering and app switching. Satellite passes initially
waited up to 30 seconds for a calculation after its data arrived. After
the fix, the same 704×368 widget showed an ISS map and pass times at the
2.5-second check with simulated data. The browser tests also
cover publication, mobile editing and a named browser screen. See the
[dashboard guide](dashboards.md) and [computer setup](devices.md#use-a-laptop-or-pc).

## Complete catalogue pass

The follow-up covered the remaining **296** images, including five new examples
in the original size groups and 291 outside the initial selection. Together
the two passes cover all **916** files in `tests/golden` at `9bcec6f`.
The comparison included setup, waiting, error, stale and simulated states.

| Reference dimensions | Files at review start |
| --- | ---: |
| 128×64 and 64×32 LED | 291 + 206 |
| 64×64, 192×64, 128×32 and 32×16 | 3 + 1 + 1 + 1 |
| 792×272 and 272×792 | 115 + 59 |
| 800×480, 480×800 and 240×536 | 111 + 30 + 73 |
| 128×296 and 296×128 | 13 + 9 |
| 960×720 and 200×100 | 2 + 1 |

To repeat the review, run `make check` from the repository root, then group
the PNGs in [tests/golden](../tests/golden) by their actual dimensions.
Compare related views side by side. Enlarge LED grids by an integer factor
with smoothing off. Inspect small paper images at native size as well.
This pass changed 73 existing images and added six examples, bringing the
suite to 922. Run the checks without updating the images to catch regressions.

- On [small LED grids](../tests/golden/f1_replay_waiting_64x32.png) a beacon
  indicates the first update is pending. A triangle marks a failed fetch.
  A short status replaces provider exception text. Compare the
  [compact paper](../tests/golden/notice_error_128x296.png) and
  [colour](../tests/golden/notice_error_240x536.png) versions. Until a
  reading arrives, the update time stays unknown.
- [Rail setup](../tests/golden/uk_rail_nokey_64x32.png) and
  [race login](../tests/golden/f1_live_rejected_64x32.png) now fit a
  complete instruction below the heading.
- [Flight identity and ETA](../tests/golden/track_air_colour_240x536.png)
  have separate space from time and status badges. The
  [forecast](../tests/golden/hires_weather_eink_272x792.png) places
  readings above the curve. [Sun and Moon](../tests/golden/hires_sun_moon_colour_240x536.png)
  uses two rows for local times and day length.
- On compact paper, [Fitness](../tests/golden/fitness_128x296_eink_0.png)
  and [Mountains](../tests/golden/mountains_296x128_eink_0.png) reserve room
  for values before fitting the labels. Check the smallest type, row spacing
  and one-bit contrast on the target panel.

## Changes worth checking on a panel

- **World clocks.** The next-day marker could merge with the hour and read
  as `+108:47`. The [small matrix](../tests/golden/world_clocks_four_64x32.png)
  puts the offset beside the city. The
  [larger matrix](../tests/golden/world_clocks_four_128x64.png) leaves a gap
  before the time.
- **APRS, Meshtastic and MeshCore.** On dense maps, station names could
  cover other stations. The layout reserves every contact, the centre,
  compass and range captions before placing names. A name that will not
  fit drops out while its marker stays visible. Compare
  [wide e-paper](../tests/golden/aprs_hires_eink_792x272.png) and
  [portrait colour](../tests/golden/meshtastic_hires_colour_480x800.png).
- **Flight simulator.** Touchdown rate and peak load now have separate
  readings. The original runway pictogram is decorative and does not
  encode pitch or flight path. The illustration sits beside the readings
  in [landscape](../tests/golden/flightsim_landing_800x480_colour.png)
  and above them in [portrait](../tests/golden/flightsim_landing_240x536_colour.png).
- **iRacing.** Replays keep the SIM marker through
  [flag alerts](../tests/golden/iracing_yellow_800x480_colour.png) and
  [restored results](../tests/golden/iracing_restored_272x792_eink.png).
  A divider separates lap count from best time on
  [wide e-paper](../tests/golden/iracing_restored_792x272_eink.png).
  Saved sessions keep their own timestamp and source. Older records
  without source information retain an unknown origin.


## News, transit and racing

The next pass added 19 images, bringing the suite to 941. The
[catalogue test](../tests/test_app_catalogue.py) starts each of the 41
built-in apps with offline data, renders both LED sizes, portrait and
landscape colour and wide e-paper, then checks dashboard state and cleanup.

- **News.** A long headline continues from [page one](../tests/golden/feed_long_first_64x32.png)
  to [page two](../tests/golden/feed_long_next_64x32.png) on the small matrix.
  The [larger grid](../tests/golden/feed_long_128x64.png) fits it in one frame.
- **Transit departures.** Compare the [small matrix](../tests/golden/gtfs_64x32_matrix.png),
  [wide paper](../tests/golden/gtfs_792x272_eink.png) and
  [portrait colour](../tests/golden/gtfs_240x536_colour.png) layouts.
- **iRacing.** The [narrow dash](../tests/golden/iracing_dash_240x536_colour.png)
  keeps speed and units visible together. The review also covered timing,
  standings, nearby drivers, fuel and session views.

## City, radars, sport and home

The 49-app pass covers 245 catalogue renders at five display sizes. The
reference suite now contains 1,010 PNGs. The 69 additions include all three
city scenes and all three Household pages. Compare [Skyline](../tests/golden/city_skyline_800x480.png),
[Harbour](../tests/golden/city_harbour_128x64.png) and
[Summit](../tests/golden/city_summit_792x272.png). Reflections now pick up
the actual skyline. City animation is disabled on paper. The theme selector
was reviewed at phone and desktop widths. Physical colour accuracy and
cross-device frame skew still need hardware verification.

## Five scenes and status artwork

Reviewed the 49 apps side by side on both LED sizes, landscape paper,
landscape colour and portrait colour. The suite now has 1,042 reference
images. The [London](../tests/golden/city_london_800x480.png) and
[Tokyo](../tests/golden/city_tokyo_800x480.png) scenes include motion on
RGB displays and still compositions on paper. The compact clock leaves room
for both stale and simulated badges. Panorama tests compare the crops with
the complete scene for two, three and four panels.

The [Wake-on-LAN page](../tests/golden/wake_ready_240x536.png) separates
packet readiness from power status. [Uptime](../tests/golden/uptime_actions_800x480_colour.png)
now distinguishes current success, failure and an unknown or expired result
with text and a status symbol. The visual review covered all 27 city, 14 Wake
and 36 Uptime references.

## Fifteen scenes and mobile controls

The next review compared 49 apps across the two LED sizes, paper and both
colour orientations. The ten new Living city scenes add 50 reference images,
bringing the suite in `tests/golden` to 1,092. We checked every new layout.
Clock pixels disappeared against signs and spray on the first pass. A
contrasting plate now protects the time on all ten scenes. The regression
compares the clock region across the ten illustrations at each size.
The artwork runs in software at the hub's eight-tick cadence on RGB
displays. Tests cover motion without a plane or precipitation, repeatable
frames after cache eviction, still e-paper and two to four joined panels.
See [Living city](living-city.md) for the gallery and the difference between
decorative lighting and live observations.

The desktop and phone review used Chromium at 1280×840 and 360×800. It
covered setup, main and independent overviews, applications, the 49 shared
app configuration pages, an independent override, dashboards, the editor,
marketplace, output settings, device inventory and detail, panorama builder,
both weekly schedule views, Settings, the three display viewers and the
missing-page route. Screenshots covered the initial view of each page.
Long pages also received targeted interaction tests. The review did not
exercise every combination of credentials, browser, screen size or hardware.

The phone catalogue and inventory now use filters that fit on screen.
Settings has grouped jumps that preserve unfinished changes. App settings
keep Save visible while editing and free that space while browsing.
Navigation, primary actions and readouts use stronger contrast.

## Living worlds and display tools

The 55-app catalogue now has 1,208 PNG references. The new work includes
12 animated destinations, pet portraits, aquariums, Tidevale and its paper,
Pixel studio, Journey tracker, Sports match centre and Daily newspaper.
The review included both LED sizes, e-paper, landscape and portrait colour.
A difference in polygon rounding between Apple Silicon and Linux required
a drawing fix. The image tests still compare exact pixels.

A disposable hub served 165 Chromium views, including every app's settings
at 1280 and 360 pixels wide. No document overflow or uncaught page errors
were observed. Browser tests exercised uploads to one display, GIF downloads,
the resident list and erasing the annual recap. The review led to named
accessibility regions for the Gazette and Wrapped and an explanation of why
one recording can count multiple displays. These checks used software
rendering. The [owner checklist](owner-verification.md) covers physical tests.
