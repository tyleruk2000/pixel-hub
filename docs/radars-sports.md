# Weather radar, marine radar and live sports

Select a display and open **Applications**. All three apps support LED
matrices, colour screens and e-paper. **SIM** identifies sample data. The
two radar apps use the location in **Settings**. Marine radar and Sports match centre
also have their own **Simulate** switch for an offline preview without a
source. For Weather radar set a location and simulate the `rainviewer`
provider under **Settings → Data sources**.

## Weather radar

The crosshair marks your location rounded to two decimal places. North is
up. Choose zoom 7 for the smallest area and zoom 4 for the largest. **EST**
gives the approximate width across the centre, in the hub's distance units.
**Frame** is the composite generation time in the display time zone.
Individual radar measurements can be older. The footer shows the hub's
last successful check. Either age over 30 minutes triggers the stale marker.

![Simulated London weather radar with echoes across 24% of the image and full coverage](../tests/golden/weather_radar_800x480.png)

**Radar echoes** gives the fraction of covered image pixels with a visible
echo. For example, 10% means one in ten covered pixels shows a return.
It doesn't predict a chance of rain. Diagonal stripes mark missing network
coverage. A totally uncovered tile shows **No coverage**. Coverage masks
describe the network footprint and cannot detect every individual outage.
The colour screens use [RainViewer's Universal Blue palette](https://www.rainviewer.com/api/color-schemes.html).
E-paper shows returns in solid ink.

Weather data by [RainViewer](https://www.rainviewer.com/). The public API is
for [personal or educational use](https://www.rainviewer.com/api.html) and
requires credit. No key or guaranteed availability. The service asks
clients to cache and limit requests. PixelHub checks the
[Weather Maps index](https://api.rainviewer.com/public/weather-maps.json)
every ten minutes while subscribed. It uses only the latest past frame,
reuses the previous tile when unchanged and caches coverage for a day.
[Coordinate tiles](https://www.rainviewer.com/api/weather-maps-api.html) send
the rounded latitude and longitude and zoom to `tilecache.rainviewer.com`.
The paths are `{frame.path}/256/{zoom}/{lat}/{lon}/2/0_0.png` and
`/v2/coverage/0/256/{zoom}/{lat}/{lon}/0/0_0.png`. Use locations within
85 degrees of the equator. For weather safety decisions use official warnings.

## Marine radar

This is a north-up view of **AIS broadcasts**. Only transmitters in your
feed can appear. It cannot detect other vessels or obstacles. **Never use
this display for navigation.**

![Simulated e-paper radar showing six vessels within 20 nautical miles and an unknown speed for Reef](../tests/golden/marine_radar_792x272.png)

1. In **Settings → Custom sources** add an HTTP JSON source named `ais`.
   For a local [AIS-catcher receiver with the v1 API](https://github.com/jvde-github/AIS-catcher/blob/main/Source/Services/Routes.cpp)
   use your receiver's address and `/api/v1/vessels?view=brief&limit=100`.
   Enable the local network option for a LAN receiver. The local receiver
   controls access. No public tracking account is involved.
2. In **Marine radar**, enter that custom source ID and choose the outer
   range in nautical miles. The inner ring is half that range. The nearest
   contact is highlighted. **Dir** gives its bearing from the centre.
   A short line indicates course over ground when supplied. **KT** is speed
   over ground in knots.
3. Other receivers can publish the same JSON shape via a webhook or file.
   Supply a current UTC timestamp for each contact in place of the example.

```json
{"data":[{"mmsi":123456789,"name":"Harbour Star","lat":51.50,"lon":-0.05,
"speed_kn":8.2,"course_deg":73,"last_seen":"2026-12-19T14:00:00Z"}]}
```

One document holds up to 512 rows. Include `mmsi`, `lat`, `lon` and
`last_seen` with a time zone. Omit unknown name, speed or course. The
app checks the latest document every ten seconds. It skips malformed,
future, unlocated, out-of-range and over-ten-minute-old reports, uses the
most recent in-range report per MMSI, and clears the plot if the source
expires. Last heard can be more recent than the last position fix.

## Live sports

Open **Sports match centre** to follow a team or display a full scoreboard.
See [match countdowns and goal celebrations](journey.md#sports-match-centre) for how scores trigger animations.

![Simulated e-paper scoreboard with Harriers leading Falcons 3–2 and three other fixtures alongside](../tests/golden/sports_792x272.png)

For German football select league `bl1`, `bl2` or `bl3` for the current
round of Bundesliga 1, 2 or 3. Leave **League** empty to use your own
scoreboard. Filter **Team** by part of a name. Games with live scores
come first. LED and colour screens advance through the games. Next and
previous inputs step through them. E-paper holds the first match.

Community reports from [OpenLigaDB](https://www.openligadb.de/) are
[licensed under ODbL 1.0](https://www.openligadb.de/lizenz).
Reports can be incomplete or delayed. The board labels interim scores
**Reported** and waits for an explicit finished result before showing
a final score. It never infers a goalless draw from an empty list of goals.
No team graphics are fetched.

The [public API](https://github.com/OpenLigaDB/OpenLigaDB-Samples) requires
no key. PixelHub fetches `https://api.openligadb.de/getmatchdata/{league}`
and checks `/getlastchangedate/{league}/{season}/{round}` during the three
hours following scheduled kick-off for unfinished games. A changed
timestamp schedules a full refresh on the next request. Following the
[API terms](https://www.openligadb.de/nutzungsbedingungen), requests share
a cache, identify PixelHub and its issue tracker and use exponential
backoff. Checks run at least a minute apart with added jitter while games
are expected and up to six hours apart between games. The footer reports
the last successful provider check.

For a local match or another sport, create a webhook named `scores` under
**Settings → Custom sources** and send a complete scoreboard whenever it
changes. Keep sending updates during play, including when the score holds.

```json
{"games":[{"home":"Harriers","away":"Falcons","home_score":3,"away_score":2,
"status":"live","period":"2nd half"}]}
```

Each of up to 32 games needs `home`, `away` and `status` (one of
`scheduled`, `live`, `reported`, `final`, `postponed`). Team names can use
48 characters each. Optional fields include scores (integers 0–999),
`period` (up to 16 characters) and `start` (an ISO timestamp with time
zone). Unknown scores appear as `--`. The app checks every five seconds.
A live document over five minutes old switches to **Last score**. Use
freshness limits appropriate for your feed and supply only data you're
entitled to display.

Both local boards accept [custom sources](custom-sources.md). Webhooks
use `POST /api/hooks/{id}` with the private `X-PixelHub-Token` header and
JSON up to 64 KB, with a burst of ten then one request every two seconds.
HTTP JSON sources allow 256 KB and poll at least 30 seconds apart.
Local files allow 256 KB and poll at least five seconds apart. For
polling, a successful read refreshes the source timestamp even if the
contents are unchanged. Use a webhook for a scoreboard that must expire
when its producer stops.
