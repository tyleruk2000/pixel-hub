# Data sources

Every external service PixelHub's built-in apps use, what it costs and what
its terms ask of us. Each entry was checked against the live service and its
published documentation on the date given; terms change, so re-check before
relying on them commercially. PixelHub sends a generic `User-Agent`
(`PixelHub/<version>`). The optional SimBrief import sends the configured Navigraph alias when the owner runs the import action.

| Source | Used by | Auth | Cost | Rate limit | Licence / attribution | Verified | Notes |
|---|---|---|---|---|---|---|---|
| [Open-Meteo forecast API](https://open-meteo.com/en/docs) `api.open-meteo.com/v1/forecast` | Weather (`open-meteo`) | None | Free for **non-commercial** use only; paid plans for commercial use | < 600/min, 5 000/h, 10 000/day, 300 000/month per IP | Data CC BY 4.0: show "Weather data by Open-Meteo.com" with a link next to the data | 2026-11-29 | No severe-weather alerts are offered, so none are shown. PixelHub polls every 15 min per location (~96 calls/day) |
| [AviationWeather.gov Data API](https://aviationweather.gov/data/api/) `aviationweather.gov/api/data/metar`, `/taf` | Airport weather (`aviationweather`) | None | Free | 100 requests/min; asks for a custom User-Agent and requests "limited in scope and frequency"; `204` means no data | NWS information is public domain; credit the source, do not imply NWS endorsement | 2026-11-29 | One request per product covers all stations (up to 10); polled every 5 min. Not for flight planning |
| [NOAA SWPC services](https://www.swpc.noaa.gov/content/data-access) `services.swpc.noaa.gov` | HF conditions (`noaa-swpc`) | None | Free | None published | Public domain (NOAA); credit NOAA SWPC, do not imply endorsement | 2026-11-29 | Four small JSON products per refresh, every 15 min |
| [Jolpica F1 API](https://github.com/jolpica/jolpica-f1) `api.jolpi.ca/ergast/f1` (Ergast-compatible) | Formula 1 (`jolpica`) | None | Free for **non-commercial** use | Anonymous: 4 requests/s burst, 500/hour sustained ("will decrease in the future") | Data CC BY-NC-SA 4.0; credit Jolpica. No uptime or correctness guarantee | 2026-11-29 | Schedule with every session time, driver and constructor standings, last result: 4 requests an hour |
| [OpenF1](https://openf1.org/) `api.openf1.org/v1` historical | Formula 1 (`openf1`, `openf1-cars`) | None | Free ("Community"), 2023 onwards | 3 requests/s, 30/minute | For personal, educational, non-commercial fan use; credit not required (a link is appreciated). Unofficial | 2026-11-29 | Fetched once per replayed session (~13 requests); car locations ~46 more. Paced at one request per 2.2 s |
| OpenF1 **live** (REST, during sessions) | Formula 1 live timing (`openf1-live`), optional | OpenF1 username and password (OAuth2 token) | **Paid**: OpenF1 "Sponsor" subscription (EUR 9.90/month at the time of checking) | 6 requests/s, 60/minute | As above | 2026-11-29 (docs only) | **Live timing requires a paid OpenF1 subscription; everything else is free.** Implemented from the documentation and tested with mocked responses only: **unverified against the real paid service** |
| [adsb.lol API](https://api.adsb.lol/docs) `api.adsb.lol/v2/point/{lat}/{lon}/{radius_nm}` | Aircraft overhead, **default** source (`adsb-lol`) | None; optional free key `adsb_lol_api_key` (`x-api-key`) | Free | No key: **500 requests/day per IP** (fixed 24 h bucket; `x-ratelimit-limit: 500, 500;w=86400` seen live); keyed: 500 (anonymous key), 1 000 (ad hoc), 7 200 (feeders) a day; `429` with `Retry-After` when over | ODbL 1.0 for the API and all data: credit adsb.lol; derived databases must stay ODbL | 2026-11-29 | Polled every 4 min by default, never more often than every 3 min without a key; asks for 3x the display radius (max 250 nm) for the "farther out" count |
| Local receiver: readsb / dump1090-fa / tar1090 `…/data/aircraft.json` | Aircraft overhead, `receiver` source (`adsb-receiver`) | None (your LAN) | Your hardware | Polled every 5 s | Your own data | 2026-11-29 (format from readsb's README-json.md; no receiver was available, see below) | Fetched through the SSRF guard with the explicit LAN opt-in; works with no internet |
| [OpenSky Network REST](https://openskynetwork.github.io/opensky-api/rest.html) `opensky-network.org/api/states/all` | Aircraft overhead, optional (`opensky`) | OAuth2 client credentials only (`opensky_client_id`, `opensky_client_secret`); anonymous allowed | Free for non-commercial use | Credits per day: anonymous 400, account 4 000, active feeder 8 000; a box ≤ 25 sq° costs 1 | OpenSky terms: non-commercial research and private use; credit The OpenSky Network | 2026-11-29 (docs only) | **The API and auth hosts were unreachable from the verification environment**: implemented from the documentation, tested with mocked responses and a documented-shape sample. Every 5 min anonymous, every 1 min with credentials |
| [ADS-B Exchange API](https://www.adsbexchange.com/version-2-api/) `gateway.adsbexchange.com/api/aircraft/v2/lat/…/lon/…/dist/…` | Aircraft overhead, optional (`adsbexchange`) | `x-api-key` (`adsbexchange_api_key`) | **Paid**: requires an ADS-B Exchange subscription | Per plan | Per the subscription agreement | 2026-11-29 (OpenAPI document; `403` without a key) | **Requires a paid subscription.** Same readsb v2 format as adsb.lol; **unverified against the real paid service** |
| [adsbdb.com](https://www.adsbdb.com/) `api.adsbdb.com/v0/callsign/{callsign}` | Aircraft routes, optional (off by default) | None | Free | Server-side limiter: 512 requests/min soft, 1 024 hard (from its source code) | Code MIT. Route data by David Taylor and Jim Mason: "may not be copied, published, or incorporated into other databases without explicit permission" | 2026-11-29 | At most 3 lookups per refresh, nearest airline callsigns only; kept in memory (6 h), never stored or exported |
| [CelesTrak GP data](https://celestrak.org/NORAD/documentation/gp-data-formats.php) `celestrak.org/NORAD/elements/gp.php?CATNR=…&FORMAT=json` | Satellite passes (`celestrak`) | None | Free | Data refresh every 2 h; do not download the same data more often; >1 000 error answers (403/404/301) a day puts an address in the firewall | No licence statement on the GP pages; credit CelesTrak (elements originate from US Space Force / Space-Track) | 2026-11-29 | One request per satellite every 8 h, 5 min minimum back-off after any failure; positions are computed locally with SGP4 |
| [OurAirports data](https://ourairports.com/data/) `airports.csv`, `runways.csv` (bundled, not fetched) | Airport board: airport table | None | Free | Not applicable (downloaded once by `scripts/build_airports.py`) | **Public domain** ("released into the public domain"); credited anyway | 2026-11-29 | 5 034 large and medium airports with an ICAO code, runway headings of open hard runways ≥ 3 000 ft; `providers/data/airports.tsv.gz`, 173 kB |
| [AeroDataBox](https://aerodatabox.com/) FIDS `…/flights/airports/icao/{ICAO}` via RapidAPI, API.Market or direct | Airport board, scheduled board, optional (`aerodatabox`) | **API key** `aerodatabox_api_key` (`X-RapidAPI-Key`, `x-api-market-key` or `X-Api-Key` by gateway) | **Key required.** Free "Basic" plan on RapidAPI: 400 units/month (API.Market's Basic is a 7-day trial); Pro $7.50–8/month for 5 000 units | FIDS is "Tier 2": **2 units per call**; Basic 1 request/s (RapidAPI also 1 000/hour) | Free plans: **non-commercial**, **attribution required** ("clearly visible", linking aerodatabox.com); cache at most 7 days; no resale or bulk download | 2026-11-29 (OpenAPI v1.15, pricing and terms pages; no key) | **Requires an AeroDataBox API key. Unverified against the real service** (documented-shape fixture). Default refresh 240 min = 6 calls/day = 360 units/month, inside the free plan |
| [Rail Data Marketplace](https://raildata.org.uk/) "Live Departure Board" (Darwin LDBWS, REST/JSON) `api1.raildata.org.uk/1010-live-departure-board-dep1_2/LDBWS/api/20220120/GetDepBoardWithDetails/{CRS}` | UK rail departures (`raildata-ldb`) | **Consumer key** `rdm_ldb_api_key` in header `x-apikey` | Free subscription (approval can take a few days) | Darwin APIs free up to 5 million requests per 4-week railway period (National Rail's developer page); no per-second limit published | National Rail "NRE OGL" (OGL v2.0 with NRE amendments): **attribution of National Rail as the data provider is a requirement**; logos only with permission; no resale "as is" | 2026-11-29 (Swagger and live authenticated WNT departure board: HTTP 200) | **Requires a (free) RDM subscription key. Live departures verified** at Wandsworth Town (WNT); cancellation/delay edge cases remain fixture-tested. Polled every 60 s per station (1 440 calls/day) |
| [TfL Unified API](https://api-portal.tfl.gov.uk/) `api.tfl.gov.uk/Line/Mode/{modes}/Status`, `/StopPoint/{id}/Arrivals` | TfL status and arrivals (`tfl-status`, `tfl-arrivals`) | None; optional free `app_key` (`tfl_app_key`, query parameter) | Free | Anonymous **50 requests/min**; with a free key (product "500 Requests per min") 500/min; `429` when over (TfL tech forum) | Transport Data Service terms (OGL v2.0 based): show **"Powered by TfL Open Data"**; OS-derived data: "Contains OS data © Crown copyright and database rights"; do not use TfL logos or imply endorsement | 2026-11-29 (live: recorded responses; terms pages behind a bot check, see below) | Status every 2 min (one request for all modes), arrivals every 30 s per stop; responses carry `cache-control: max-age=30` |
| Your MQTT broker (or the bundled one) | Dashboard tiles (`mqtt`) | Broker username and password (`mqtt.password`) | Your hardware | Push; the client reconnects with 1–60 s backoff | Your own data | 2026-11-29 (against the bundled amqtt broker; no third-party broker) | See [mqtt.md](mqtt.md). Victron Venus OS topics and keepalive follow the dbus-flashmq README; **no Victron hardware was available** |
| [Home Assistant](https://developers.home-assistant.io/) WebSocket and REST API on your LAN | Dashboard tiles (`homeassistant`) | Long-lived access token (`homeassistant.token`) | Your hardware | Push (`subscribe_entities`), ping every 30 s; REST polling every 30 s as a fallback | Your own data | 2026-11-29 (protocol from the developer docs; **tested against a fake server only**) | Through the SSRF guard with the explicit LAN opt-in. See [mqtt.md](mqtt.md) |
| Custom HTTP JSON, RSS/Atom, webhooks, push keys, local files | Dashboard tiles, News & feed ticker (`custom-http`, `custom-rss`, `webhook`, `push`, `custom-file`) | Optional header credentials; per-webhook and per-push-key token | Whatever the source charges | Minimum intervals: HTTP 30 s, RSS 5 min, files 5 s; webhooks and push keys burst 10 then 1 per 2 s | Owner's responsibility: check each feed's terms and attribution | 2026-11-29 | See [custom-sources.md](custom-sources.md) |
| [APRS-IS](https://www.aprs-is.net/) Tier 2 servers `rotate.aprs2.net:14580` (TCP, user-defined filter port) | APRS (`aprs-is`) | Your callsign as login with passcode **-1** (documented receive-only login; the connection is "unverified" and can never send) | Free, volunteer-run | No published rate; aprs2.net asks clients to use filtered port 14580 and **not** near-full-feed filters. PixelHub: range filter capped at 300 km, reconnect backoff 30 s doubling to 10 min | APRS® is a registered trademark of TAPR; packets are public amateur radio transmissions. Credit APRS-IS | 2026-11-29 (docs only: **TCP to APRS-IS was blocked from the verification environment**; tested against the spec's example packets and fake sockets) | **Receive-only**: one login line, nothing else is ever written. See [radio.md](radio.md#aprs) |
| Your TNC: Direwolf (or any KISS-over-TCP TNC) on your LAN | APRS (`aprs-kiss`) | None | Your hardware | Push | Your own reception | 2026-11-29 (KISS and AX.25 from their specifications; tested with constructed frames, no TNC available) | Through the SSRF guard with the LAN opt-in; never written to |
| Your MQTT broker: a Meshtastic gateway's JSON uplink `msh/<region>/2/json/<channel>/<gateway>` | Meshtastic (`meshtastic-mqtt`) | Your broker's credentials (Settings → MQTT) | Your hardware | Push | Your mesh's own traffic; Meshtastic® is a trademark of Meshtastic LLC | 2026-11-29 (topic layout and JSON fields from the firmware source and meshtastic.org; documented-shape fixture, no gateway available) | JSON output must be enabled on the gateway; not on nRF52 builds. Never publishes (no downlink). See [radio.md](radio.md#meshtastic) |
| Your MQTT broker: `meshcoretomqtt` packet logs `meshcore/<IATA>/<key>/packets` | MeshCore, experimental (`meshcore-mqtt`) | Your broker's credentials | Your hardware | Push | Your mesh's own traffic | 2026-11-29 (bridge README and parser source, MeshCore packet docs; packets built from the documented format, no repeater available) | Needs a repeater built with packet logging. Adverts decoded; messages counted, never decrypted. See [radio.md](radio.md#meshcore) |
| Your own iRacing session, via the [PixelHub Sim Bridge](sim-bridge.md) on your PC (pyirsdk reading iRacing's local shared memory) | iRacing (`sim-bridge`) | A bridge token per PC (Settings → Sim bridge) | Free (an iRacing subscription for the sim itself) | Push; server caps per kind (telemetry 30/s) | Your own session data | 2026-11-29 (SDK variable list and pyirsdk source; **no iRacing or Windows available: tested against a fake SDK and synthetic sessions**) | Nothing is fetched from iRacing's servers; the iRacing Data API needs an OAuth client and new clients are paused. See [iracing.md](iracing.md) |
| [VATSIM Data API v3](https://vatsim.dev/api/data-api/get-network-data/) `data.vatsim.net/v3/vatsim-data.json` | Flight Simulator, optional (`vatsim`) | None. PixelHub matches the configured CID or callsign locally | Public | Upstream regenerates every 15 s. No separate request quota found. PixelHub shares one request per minute while subscribed | VATSIM copyright. The [API overview](https://vatsim.dev/api/data-api/vatsim-data-api/) links the [VATSIM User Agreement](https://vatsim.net/docs/policy/user-agreement/). Credit VATSIM | 2026-11-29 (HTTP 200, 1,133,762 bytes, 1,034 pilot records parsed with the new provider) | In-memory snapshot. Personal names are discarded, and only the selected pilot can enter app state |
| [SimBrief latest OFP](https://forum.navigraph.com/t/fetching-a-users-latest-ofp-data/5297) `www.simbrief.com/api/xml.fetcher.php` | Flight Simulator, optional | Configured Navigraph alias as `username`. Includes `client=PixelHub&json=v2`. The import requires no app key or login session | Requires a SimBrief user with a generated flight plan | One request per explicit import. SimBrief prohibits background polling | [Navigraph Developer Terms](https://developers.navigraph.com/docs/developer-terms-of-service). Credit SimBrief by Navigraph. The app uses OFP fields for a simulator display | 2026-11-29 (live HTTP 400 with JSON `Unknown UserID` for a deliberately nonexistent alias) | Successful imports were tested with documented-shape fixtures. The implementation keeps selected fields in app-instance memory |

## Open-Meteo

Request (one per location, rounded to 0.01°, about 1 km, so nearby requests
share a cache entry):

```
GET https://api.open-meteo.com/v1/forecast?latitude=51.51&longitude=-0.13
    &current=temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,
             pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m,precipitation
    &hourly=temperature_2m,weather_code,precipitation_probability,is_day
    &daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,
           precipitation_probability_max
    &timezone=auto&forecast_days=6&forecast_hours=24&timeformat=unixtime&wind_speed_unit=kmh
```

The response holds `current` (scalars) and `hourly`/`daily` (parallel arrays
of equal length, values may be `null`). Daily `time` values are local
midnights as Unix seconds; `utc_offset_seconds` turns them into dates. Values
are always fetched in metric units and converted for display, so one cache
entry serves both unit systems. `weather_code` is a WMO code; the mapping to
text follows Open-Meteo's own table, and the ten icon families (clear day and
night, partly cloudy day and night, cloud, fog, drizzle, rain, snow, thunder)
are PixelHub's own pixel art.

Terms (open-meteo.com/en/terms, /en/licence): free API for non-commercial use,
limits as in the table, CC BY 4.0 with a link "next to any location
Open-Meteo data are displayed". PixelHub shows the credit with a link on the
app's card and page in the web UI, in `state()`, and as the footer of the
hourly and daily pages on the matrix. A commercial deployment needs an
Open-Meteo subscription.

## AviationWeather.gov

```
GET https://aviationweather.gov/api/data/metar?ids=EGLL,KJFK&format=json
GET https://aviationweather.gov/api/data/taf?ids=EGLL,KJFK&format=json
```

The documented paths are under `/api/data/` (OpenAPI at
`/data/schema/openapi.yaml`). METAR JSON fields used: `icaoId`, `name`,
`obsTime` (Unix s), `rawOb`, `temp`, `dewp` (°C), `wdir` (degrees or
`"VRB"`), `wspd`, `wgst` (kt), `visib` (statute miles, or a string such as
`"10+"`/`"6+"`; 9999 m arrives as `"6+"`), `altim` (hPa), `wxString`,
`cover`, `clouds[{cover, base}]` (feet AGL) and `fltCat`. TAF JSON:
`issueTime`, `validTimeFrom/To`, `rawTAF` and `fcsts[]` with `timeFrom/To`,
`fcstChange` (`null`, `FM`, `BECMG`, `TEMPO`, `PROB`), `probability`, wind,
`visib`, `wxString`, `vertVis` and `clouds`.

**Flight category.** The API supplies `fltCat` for METARs worldwide, and
PixelHub uses it. When it is missing (and for every TAF group) PixelHub
applies the FAA rules (AIM 7-1-7), taking the worse of ceiling (lowest BKN,
OVC or vertical visibility) and visibility:

| Category | Ceiling | | Visibility | Colour |
|---|---|---|---|---|
| LIFR | < 500 ft | or | < 1 SM | magenta |
| IFR | 500 to < 1 000 ft | or | 1 to < 3 SM | red |
| MVFR | 1 000 to 3 000 ft | or | 3 to 5 SM | blue |
| VFR | > 3 000 ft or none | and | > 5 SM | green |

These categories are a US convention. For stations outside the US (ICAO
prefixes other than K, PA, PH, PG, PF, PO, PP, TJ, TI) the screen marks the
category `IND` (indicative). A TAF group's category uses the visibility and
clouds it states, filling anything it does not state from the prevailing
(opening, FM or BECMG) conditions.

The TAF summary page lists the forecast groups (time span, group type,
visibility, category) four to a page; the raw METAR scrolls in the footer.
Temperatures stay in °C and wind in knots (aviation convention); visibility
and QNH follow the unit setting (metres and hPa, or statute miles and inHg).

## NOAA SWPC

```
GET https://services.swpc.noaa.gov/products/summary/10cm-flux.json
    [{"flux":101,"time_tag":"2026-11-28T20:00:00"}]
GET https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json
    [{"time_tag":"2026-11-28T21:00:00","Kp":3.33,"a_running":18,"station_count":8}, ...]
GET https://services.swpc.noaa.gov/products/noaa-scales.json
    {"0": {"R": {"Scale": "0", ...}, "S": {...}, "G": {...}}, "1": ..., "-1": ...}
GET https://services.swpc.noaa.gov/json/goes/primary/xray-flares-latest.json
    [{"current_class":"B3.9","max_class":"B4.9","max_time":"...", ...}]
```

Note: `noaa-planetary-k-index.json` is now a list of objects (older
documentation and code show an array of arrays). Shown values:

- **SFI**: the latest 10.7 cm solar flux, solar flux units.
- **K**: the latest 3-hourly planetary Kp. **A**: the mean of the last eight
  `a_running` (ap) values, a running 24-hour planetary A index (the official
  daily Ap is published the next day; this is close to it).
- **Geomagnetic state** (NOAA wording): Kp < 3 quiet, < 4 unsettled, < 5
  active, else storm. It colours the status rule.
- **R/S/G**: the current NOAA scale levels. **X-ray**: GOES background class;
  **flare**: the peak class of the latest event.

### The HF band estimate (theoretical, not measured)

The band table is an **estimate** from three numbers, labelled `EST` on the
matrix and `bands_are_estimates` in `state()`. It is not a propagation
measurement; real conditions depend on path, time, season and antenna.
See [Radio activity](radio-activity.md) for measured reports. Rules, per band group:

1. Base level from the solar flux. Minimum SFI for FAIR / GOOD:

   | Band (m) | Day | Night |
   |---|---|---|
   | 80-40 | 0 / 0 | 0 / 0 |
   | 30-20 | 0 / 70 | 90 / 150 |
   | 17-15 | 90 / 120 | 150 / 200 |
   | 12-10 | 110 / 150 | 200 / 260 |

2. Geomagnetic activity lowers every band one step from Kp 4, two from Kp 6.
3. By day, a radio blackout lowers every band one step at R2 and makes every
   band POOR from R3.

If a location is set, the current column (day or night, by solar elevation at
that location) is underlined.

## Formula 1 (unofficial)

The Formula 1 app is **unofficial**: it is not associated with Formula 1
companies or the FIA. It shows no logos, only plain team names, three-letter
driver codes and team colours (from OpenF1's `team_colour`; for Jolpica data,
a small table in `apps/f1/palette.py` with the same values). The country flags
are PixelHub's own 12×8 pixel art.

### Jolpica F1 (season)

```
GET https://api.jolpi.ca/ergast/f1/current.json                       schedule
GET https://api.jolpi.ca/ergast/f1/current/driverstandings.json
GET https://api.jolpi.ca/ergast/f1/current/constructorstandings.json
GET https://api.jolpi.ca/ergast/f1/current/last/results.json
```

Each race carries `date`/`time` (UTC) and blocks `FirstPractice`,
`SecondPractice`, `ThirdPractice`, `SprintQualifying`, `Sprint`, `Qualifying`
with their own `date`/`time`; sprint weekends have FP1, SQ, Sprint, Quali and
Race. Rate limits and terms are from the project's `docs/rate_limits.md` and
`TERMS.md` (non-commercial use, data CC BY-NC-SA 4.0, possible blocking for
abuse). Polled hourly. Jolpica gives session start times only, so "ON NOW"
assumes typical lengths (60 min, sprint qualifying 45, race 120).

### OpenF1 (historical sessions, free)

```
GET /v1/sessions?year=2026&session_name=Race          the season's races (is_cancelled marks dropped rounds)
GET /v1/sessions?meeting_key=1300&session_name=Sprint
GET /v1/meetings?meeting_key=1300                     meeting_name
GET /v1/race_control?session_key=11420                flags, safety car, penalties
GET /v1/intervals?session_key=11420&date>=...&date<...   30-minute windows (a race is ~3 MB)
GET /v1/drivers | position | laps | stints | pit | session_result ?session_key=11420
GET /v1/location?session_key=11420&date>=...&date<...    car x/y, ~3.7 Hz, 2-minute windows
```

- An empty result is `404 {"detail": "No results found."}`; PixelHub treats it
  as an empty list. Filters such as `date>=` are sent as written.
- A round number maps to the n-th non-cancelled `Race` session of the year
  (2026: Bahrain and Saudi Arabia are cancelled, so Las Vegas is round 21, as
  in Jolpica). "Latest" is the last race that ended at least an hour ago.
- `intervals` values are seconds, `null`, or text such as `"+1 LAP"`.
- **Measured for a replayed race** (2026 Las Vegas GP, 50 laps): timing is 13
  requests and 3.6 MB of JSON (decoded) and keeps 2.3 MB in memory; car
  locations are 46 requests and 60 MB of JSON, resampled while streaming to
  one point per car per second (540 kB kept). Peak Python allocation while
  fetching either stays near 23 MB, because each window is parsed, resampled
  and dropped before the next. A replay holds the cache entry for 12 hours;
  changing the sync delay, speed or pause state never refetches. Fetching car
  locations takes a few minutes at OpenF1's free rate limit; turn **Cars on
  the replay map** off to skip it.

### OpenF1 live timing (paid, optional)

**Live timing requires a paid OpenF1 subscription; everything else is free.**
OpenF1 documents (openf1.org/auth.html) an OAuth2 password grant: `POST
https://api.openf1.org/token` with form fields `username` and `password`
returns `{"access_token", "expires_in": "3600", "token_type": "bearer"}`;
requests then send `Authorization: Bearer <token>`. Data counts as live from
30 minutes before a session until 30 minutes after it. PixelHub reads the
login from Settings → API credentials as `openf1_username` and
`openf1_password`, renews the token before it expires, and polls the current
session (`session_key=latest`) every 10 s with 6 requests, asking only for
records newer than the last poll. A missing login shows `NO LOGIN` on the
matrix; a rejected one (HTTP 400/401/403) shows `LOGIN REJECTED` and marks the
app degraded. MQTT/WebSocket streaming is not used. This mode was written from
OpenF1's documentation and tested against mocked responses; it has **not**
been run against the paid service, and car dots are not drawn in live mode.

### Circuit outlines

`scripts/build_f1_data.py` derives one outline per circuit of the season from
OpenF1 car locations over the fastest complete lap of the latest race there
(falling back to earlier races when a session has no location data, as the
2026 Monaco race does), splits it at that lap's measured sector times,
simplifies each sector with Ramer–Douglas–Peucker (tolerance 0.5 % of the
circuit's size, 20–60 points per circuit) and stores them with the raw-to-map
transform in `apps/f1/data/circuits.json` (14 kB), credited to OpenF1. Replay
cars use the same transform. OpenF1's terms allow personal, non-commercial
use and need no credit; PixelHub credits it anyway. Neither source gives
circuit length, so none is shown; lap counts come from the session result.

### Simulated data

The simulated session is the real 2026 Las Vegas Grand Prix from OpenF1
(`providers/f1/data/session_sim.json.gz`, 279 kB: full timing, race control
and car locations thinned to one point per 4 s), labelled `SIM`. The simulated
season is the Jolpica 2026 season recorded on 2026-11-29, moved by whole weeks
so that a race weekend is always coming up. Simulated live timing loops the
bundled race in real time.

### Alternatives

[FastF1](https://github.com/theOehrly/Fast-F1) offers richer timing and
telemetry for offline analysis, but needs pandas and large caches; it is not
used on the device.

## Aircraft overhead

The app works out of the box with **no hardware**: the default source is
adsb.lol over the internet. Sources, chosen in the app's settings:

| Setting | Source | Needs |
|---|---|---|
| `online` (default) | adsb.lol, free | Internet. Optional free key `adsb_lol_api_key` for a higher quota |
| `receiver` | Your own readsb, dump1090-fa or tar1090 | Its `aircraft.json` URL on your network; works offline |
| `opensky` | OpenSky Network, free for non-commercial use | Optional credentials `opensky_client_id` / `opensky_client_secret` |
| `adsbexchange-paid` | ADS-B Exchange | **A paid subscription** and its key `adsbexchange_api_key` |

Credentials go under Settings → API credentials.

**adsb.lol.** `GET https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}`, radius
in nautical miles (0–250). The answer is readsb's "v2" JSON:
`{"ac": [...], "now": <Unix ms>, "total", "ctime", "ptime", "msg"}`; each
aircraft has `hex` and, when known, `flight` (callsign, space-padded), `r`
(registration), `t` (ICAO type), `category` (ADS-B emitter category: `A1`
light … `A5` heavy, `A7` rotorcraft), `lat`/`lon`, `alt_baro` (feet, or the
string `"ground"`), `alt_geom`, `gs` (knots), `track`, `baro_rate`/`geom_rate`
(ft/min), `squawk`, `emergency`, `dbFlags` (bit 0: military), `seen_pos`
(seconds since the position), `dst`/`dir`. The OpenAPI document
(`api.adsb.lol/api/openapi.json`) states the quotas in the table above and
ODbL 1.0 for "the API as well as all data". PixelHub credits adsb.lol in the
app's attribution, its `state()` and the footer (`ADSB.LOL`). The free
`/api/0/routeset` endpoint answered `201` with an empty body when tried, so it
is not used.

**Local receiver.** readsb's `aircraft.json` (README-json.md) is
`{"now": <Unix s>, "messages", "aircraft": [...]}` with the same per-aircraft
keys; older dump1090 builds use `altitude`, `speed` and `vert_rate`, which are
read too. No receiver was reachable during development, so the test fixture is
the real adsb.lol aircraft objects in the documented receiver envelope. The URL
is fetched with `netguard.guarded_client(allow_private=True)`: LAN and loopback
addresses are allowed, cloud-metadata and multicast addresses are not.
`application/json`, `text/json` and `text/plain` answers are accepted.

**OpenSky.** `GET https://opensky-network.org/api/states/all?lamin&lomin&lamax&lomax&extended=1`;
the answer is `{"time": <Unix s>, "states": [[icao24, callsign, country,
time_position, last_contact, lon, lat, baro_altitude_m, on_ground,
velocity_ms, true_track, vertical_rate_ms, sensors, geo_altitude_m, squawk,
spi, position_source, category], ...]}`. Authentication is OAuth2 client
credentials only (basic auth is no longer accepted): a token from
`auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token`
lasts 30 minutes and is renewed after any failed request. OpenSky's data is for
non-commercial use (their terms page could not be fetched from the
verification environment; re-check before relying on it).

**ADS-B Exchange (paid).** Listed by ADS-B Exchange as enterprise access;
`GET https://gateway.adsbexchange.com/api/aircraft/v2/lat/{lat}/lon/{lon}/dist/{nm}`
with `x-api-key` and gzip, answering in the readsb v2 format. Implemented from
the published OpenAPI document only and **not verified against the paid
service**; without a key the gateway answers `403`.

**Routes (optional, off by default).** With *show routes* on, the nearest
airline callsigns (three new lookups per refresh at most) are looked up at
`api.adsbdb.com/v0/callsign/{CALLSIGN}`, which answers origin and destination
airports with names, codes and coordinates (`404 {"response": "unknown
callsign"}` otherwise). Callsign routes are schedules, not flight plans, so a
route is shown only if flying via the aircraft's position is at most 25 % (+60
km) longer than the direct route; the progress bar is the fraction flown along
that path. The route data's owners forbid copying it into other databases, so
answers live in memory for 6 hours and are never stored or exported.

**Airline names** come from a table of about 160 ICAO airline designators
hand-curated by PixelHub (designators are facts; no database was copied).
OpenFlights' airline list was not used, to avoid ODbL share-alike on the
bundled table. Unknown designators show `--`.

**Units.** Distances and the radius follow the unit setting (km, or nautical
miles with imperial units); altitude in metres or feet; ground speed is always
knots (aviation convention). Distance and bearing are great-circle values from
the configured location (haversine, mean Earth radius 6 371.0088 km).

**Events.** With *notify* on, each aircraft entering the notify radius raises
one `aircraft.overhead` event (dedupe key `aircraft:<hex>`), re-armed after it
has been out of the radius for 10 minutes. With *notify movements* on, the
airport board's classifier (`apps/airport_traffic.py`) runs over the three
nearest airports with runways: an arrival on FINAL (within 10 nm, below 3 500
ft above the field, lined up) raises `aircraft.landing` (with the runway and
an `EST` time from distance over ground speed), and a departure still climbing
within 8 nm and below 3 000 ft above the field raises `aircraft.takeoff`. Both
are geometric inferences from ADS-B, not airport data.

**Card layouts** (setting *layout*). *friendly* (default): the airline's name,
the route big (`LHR→JFK`, only with route lookup on and a route that fits;
otherwise type and registration take that line), a friendly type name, and one
status line built only from reported values: the phase from the vertical rate
(`CLIMBING THROUGH 4,100 FT`, `CRUISING AT 36,000 FT`), the route phrase
(`TO <city>`, `OUT OF <city>` early in a climb, `ARRIVING <city> ~25 MIN EST`
when descending past half way and within 400 km: distance over ground speed,
always labelled `EST`), `NEAR <airport>` and distance with direction; the line
keeps the most informative parts that fit. *technical*: labelled compact numbers
(`ALT 9.9KFT`, `SPD 330KT`, `TRK 305° SW`, `VR +1.2KFPM`, type, squawk), in the
unit setting. *classic*: the original card. A `+3` in the header means more
aircraft are in range than take turns; a 1-px line along the bottom edge shows
route progress when it is known.

**Bundled tables, all hand-curated by PixelHub from public facts:** airline
names (about 160 ICAO designators), friendly aircraft type names (about 125 ICAO
type designators, Doc 8643), and a colour swatch per airline for about 35
airlines (the dominant colour of the livery, brightened for LEDs; a plain colour,
no logos or artwork). Unknown airlines get the civil blue; unknown types show
their code.

**"Flying over".** GeoNames' `cities15000` (CC BY 4.0, about 25 000 places, a
3.4 MB download) would need about 250-300 kB compressed even as a name and
position subset, over the 200 kB budget, so it is not bundled. Instead, an
aircraft below 10 000 ft within 12 km of an airport in the bundled OurAirports
table (public domain) is described as `NEAR <airport>` (its name, or its code
when the name is long). Nothing is said about places otherwise.

**Stale and lingering aircraft.** Aircraft whose position the source had not
heard for *max seen seconds* (default 60 s; readsb `seen_pos`, OpenSky
`time_position`) are dropped, and on-ground traffic is hidden by default, so
landed aircraft do not linger. When the whole feed is stale the card is replaced
by `NO FRESH DATA` with the age and error; positions are never frozen on screen.

**Tracked flights** (setting *tracked*, up to 4; `view: track` or `idle:
tracked`). Each entry gives a flight number (`BA118`), an ICAO callsign
(`BAW118`), a registration (`G-ABCD`, or `reg:` before it) or an ICAO address
(`hex:4ca1d3`), plus an optional label, verb and manual route (origin and
destination codes, scheduled departure and arrival as `HH:MM`). A flight number
becomes a callsign through the bundled airline table: the first ICAO designator
for the IATA code, plus the number without leading zeros. Some airlines fly
under callsigns that do not match their flight numbers (for example easyJet's
`EZY48KT`); then the callsign must be given. Verified against the live API and
`api.adsb.lol/api/openapi.json` on 2026-11-29:

* `GET https://api.adsb.lol/v2/callsign/{CALLSIGN}`, `/v2/reg/{REG}` (alias
  `/v2/registration/`) and `/v2/hex/{hex}` (alias `/v2/icao/`) answer the
  point query's envelope, `{"ac": [...], "msg", "now": ms, "total"}`. An
  aircraft that is not being received answers `"ac": []`. Recorded answers are
  in `tests/fixtures/adsblol_*`.
* They are metered like the point query and draw on the same quota of 500
  requests a day per IP (`x-ratelimit-limit: 500, 500;w=86400`). Lookups share the
  `adsb-lol` provider id, so requests are spaced together with the area query.
  Without a key, each tracked flight is polled at most every 5 minutes (default
  6, setting *track poll minutes*). The app reports itself degraded when the
  tracked flights plus the area query would exceed 500 a day (two flights at 6
  minutes plus the area query at 4 minutes come to about 840).
* Routes come from the opt-in adsbdb lookup above, or from the manual fields,
  which take precedence.

Estimates. Distances are great-circle distances from the route's airports
(bundled OurAirports table). Time to touchdown uses reported ground speed
plus 8 minutes for approach. During climb at 300 ft/min or more, known
aircraft use the current speed for the next 200 km, then a representative
family cruise speed if faster. The [model and its EUROCONTROL references](aircraft.md)
are local. PixelHub uses five indicative cruise figures from public aircraft
performance pages, with no runtime request, account or quota. These values
are for display estimates only. The estimate requires an airborne position
no older than 15 minutes and a speed of 120–700 kt. It is marked `EST`.
Early or late is shown only against a scheduled arrival the owner gave (and
not beyond 3 hours). The phase comes from the vertical rate (±300 ft/min).
`near <city>` names the nearest prominent city within 80 km. States: looking (no
answer yet), on the ground, in the air, last seen (more than 15 minutes ago,
with the last position), and landed. Landed means it was seen on the ground
after being airborne, or on the ground within 30 km of the destination. A
landed flight stays on screen for *keep landed minutes* (default 45).

Events, only from what was observed. `aircraft.tracked_departed` fires when the
aircraft was seen on the ground and then airborne; no departure is invented for
a flight first seen in the air. `aircraft.tracked_landing_soon` fires once when
the estimate falls within *landing soon minutes* (default 20).
`aircraft.tracked_landed` fires on landing. Dedupe keys are
`track:<flight>:dep|soon|land`.

**Idle screen** (setting *idle*): *summary* (a small radar of aircraft farther
out and when one was last seen), *clock*, *tracked* (the track page while no aircraft is in range), or *nearest_airport_metar*: the
airport weather app's AviationWeather.gov provider, asked for the three nearest
airports within 80 km in one request every 5 minutes (shared with the airport
weather app when they match), showing the first that has a report. Subscribed
only when this option is chosen.

## Satellite passes

**Elements.** One request per tracked satellite:
`GET https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=json`
answers a one-element list of OMM fields (`OBJECT_NAME`, `OBJECT_ID`, `EPOCH`
in UTC without zone, `MEAN_MOTION` rev/day, `ECCENTRICITY`, `INCLINATION`,
`RA_OF_ASC_NODE`, `ARG_OF_PERICENTER`, `MEAN_ANOMALY` in degrees, `BSTAR`,
`MEAN_MOTION_DOT`, `MEAN_MOTION_DDOT`, `NORAD_CAT_ID`, `ELEMENT_SET_NO`,
`REV_AT_EPOCH`). An unknown number answers `404` `No GP data found`, shown as a
missing satellite. JSON is used instead of TLE because CelesTrak recommends
formats without the five-digit catalogue number limit. CelesTrak's FAQ
(updated 2026-03-26) says data are refreshed every 2 hours, asks clients not
to download more often, and firewalls addresses that keep getting 403/404
answers; PixelHub refreshes every 8 hours and backs off for at least 5 minutes
after a failure. The provider cache serves the last elements while offline,
but the SDK has no app data directory yet, so after a restart without internet
the app waits for its first fetch.

**Propagation.** The `sgp4` package (MIT; C accelerator where available,
pure Python otherwise), imported lazily. Rise, peak and set are found with an
adaptive scan (30 s near the horizon, up to 10 minutes when far below it),
bisection to 1 s and a golden-section search for the peak, in a worker thread
from `update()`, recomputed only when the earliest pass ends or the elements
change (the map track every 20 minutes). TEME is rotated to Earth-fixed axes
with IAU-82 GMST; the observer is a WGS-84 point at sea level. A pass is
**visible** when the satellite is sunlit (outside a cylindrical Earth shadow),
at least 5° up, while the Sun is below −6° (civil twilight) at the observer.
The Sun is the Astronomical Almanac's low-precision series.

**Accuracy.** Cross-checked against Skyfield 1.55 with the JPL DE421
ephemeris (dev-only, not a dependency): 152 passes of ISS, Hubble, SO-50 and
AO-7 over London, Sydney and Denver for 48 hours agreed to within 1 s for rise
and set, 0.4 s for the peak, 0.003° in maximum elevation and 0.13° in rise
azimuth; every visibility flag matched; sub-satellite points agreed to 0.0004°
and the Sun's elevation to 0.003°. Predictions are only as good as the
elements: LEO errors grow to minutes after a week, so the header shows the
elements' age (`TLE 22H`, amber `TLE 6D OLD` after 3 days).

**The curated list** (checked 2026-11-29). NORAD numbers and frequencies are
from the SatNOGS DB (`db.satnogs.org/api/satellites`, `/api/transmitters`,
Libre Space Foundation), bundled with credit; the DB's data licence could not be
confirmed on the live site. "Active" in the DB can be years old, so every entry
also had good SatNOGS Network observations (`network.satnogs.org/api/observations`)
in 2026 and current elements on CelesTrak. Only the ISS is tracked by default;
each satellite costs one CelesTrak request per refresh.

| Group | Satellite (key) | NORAD | Downlink / uplink (MHz), mode | Last good SatNOGS observation |
|---|---|---|---|---|
| Stations | ISS (`iss`) | 25544 | 437.800 / 145.990 FM repeater, CTCSS 67 (APRS 145.825 simplex) | 2026-11-29 |
| Stations | Tiangong / CSS (`css`) | 48274 | 145.985 / 145.850 FM crew voice | 2026-11-15 |
| Weather | Meteor-M N2-3 (`meteor-m2-3`) | 57166 | 137.900 LRPT (HRPT 1700.0) | 2026-11-29 (137.900) |
| Weather | Meteor-M N2-4 (`meteor-m2-4`) | 59051 | 137.900 LRPT (DB also lists 137.100; HRPT 1700.0/1705.0) | 2026-11-29 (137.900) |
| Weather | Metop-B (`metop-b`) | 38771 | 1701.300 AHRPT | 2026-08-05 (AHRPT), 2026-10-20 (other) |
| Weather | Metop-C (`metop-c`) | 43689 | 1701.300 AHRPT | 2026-09-10 (AHRPT), 2026-11-29 (other) |
| Amateur | SO-50 (`so-50`) | 27607 | 436.795 / 145.850 FM, CTCSS 67 | 2026-11-27 |
| Amateur | AO-91 (`ao-91`) | 43017 | 145.960 / 435.250 FM | 2026-11-28 |
| Amateur | PO-101 (`po-101`) | 43678 | 145.900 / 437.500 FM | 2026-11-18 |
| Amateur | AO-27 (`ao-27`) | 22825 | 436.795 / 145.850 FM | 2026-11-25 |
| Amateur | RS-44 (`rs-44`) | 44909 | 435.610 / 145.935 linear, inverting | 2026-11-08 |
| Amateur | FO-29 (`fo-29`) | 24278 | 435.800 / 145.900 linear, inverting | 2026-11-25 |
| Amateur | AO-7 (`ao-7`) | 7530 | 145.925 / 432.125 linear (mode B) | 2026-11-26 |
| Amateur | AO-73 (`ao-73`) | 39444 | 145.950 / 435.130 linear, inverting | 2026-11-28 |
| Amateur | SONATE-2 (`sonate-2`) | 59112 | 145.825 APRS digipeater (SSTV 145.880) | 2026-11-29 |
| Amateur | TEVEL2-1 (`tevel2-1`) | 63217 | 436.400 / 145.970 FM transponder (TEVEL2-2 to -9, NORAD 63213-63239, share it; add them by number) | 2026-11-28 |
| Science | Hubble (`hst`) | 20580 | none (visual passes; never 10 deg up north of about 43 N) | n/a |

**Left out, and why:**

- **NOAA-15, NOAA-18, NOAA-19 (APT 137 MHz).** NOAA's OSPO POES status page
  (checked 2026-11-29) says the POES constellation "has been officially
  decommissioned": NOAA-19 on 13 August 2025 and NOAA-15 on 19 August 2025;
  NOAA-18 is also listed as decommissioned. A few sporadic SatNOGS
  observations are still vetted "good", which does not outweigh the operator's
  statement.
- **FengYun-3D/3E/3F.** Their direct broadcast is X-band (7.79-7.86 GHz) and
  the SatNOGS Network has no observations of it, so activity could not be
  verified; the older L-band FY-3A/B/C are out of service.
- **IO-117 (GreenCube, 53106).** Still heard by SatNOGS (2026-11-20), but
  CelesTrak answered `No GP data found` for it on 2026-11-29, so it cannot be
  propagated. It can be added by number once CelesTrak carries it again.
- **TEVEL 1-8 and SONATE (first)** re-entered in 2024-2025 (SatNOGS DB).
- **Geostationary weather satellites (GOES, Meteosat, Himawari, FengYun-4)**
  do not have passes.

**Simulation** uses real elements recorded from CelesTrak on 2026-11-29 for
every curated satellite (bundled), so passes are reproducible offline; the
header shows the recording's epoch date (`TLE 28 NOV`) with the `SIM` tag.

**Event.** With *notify* on, each pass raises one `satellite.pass` event
*notify minutes* before it rises (dedupe key `satellite:<norad>:<rise>`).

## Airport board

"Have Heathrow as the airport and it shows current arrivals": choose the airport by
ICAO (`EGLL`) or IATA (`LHR`) code. Two tiers:

| Setting | Source | Needs |
|---|---|---|
| `live_source: online` (default) | adsb.lol positions around the airport, classified locally | Nothing (optional free `adsb_lol_api_key`) |
| `live_source: receiver` | Your own readsb/dump1090/tar1090 | Its `aircraft.json` URL |
| `schedule_source: aerodatabox-paid` | AeroDataBox airport FIDS | **An AeroDataBox API key** (`aerodatabox_api_key`); free plan available |

**Airport table.** `scripts/build_airports.py` turns OurAirports' `airports.csv` and
`runways.csv` (public domain, downloaded 2026-11-29 from
`davidmegginson.github.io/ourairports-data/`) into `providers/data/airports.tsv.gz`:
5 034 large and medium airports with an ICAO code (ICAO, IATA, name, municipality,
position, elevation) and the true heading of each open hard runway of 3 000 ft or
more, 173 kB.

**Live traffic is inferred, not scheduled.** One adsb.lol request (the watched
radius, default 60 km, every 4 minutes) serves every page, within the 500-a-day
anonymous quota. Each airborne aircraft is classified by geometry
(`apps/airport_traffic.py`):

- *Arriving*: tracking within 60° of the field, below the altitude gate (default
  10 000 ft above the field), not climbing, and descending or already below 4 000 ft.
  `FINAL` within 10 nm, below 3 500 ft and lined up (with a runway, ±15°, or with the
  field, ±20°); `APPROACH` within 25 nm below 8 000 ft; otherwise `INBOUND`.
- *Departing* (`CLIMBING`): climbing ≥ 300 ft/min, moving away within 60° of the
  outbound bearing, no higher than 2 000 ft + 600 ft per nm from the field.
- *On ground*: reported on the ground within 4 km.
- Nearby airports compete: an arrival belongs to the airport whose approach line fits
  best (cross-track distance plus distance from a 3° glide path), so JFK, LaGuardia and
  Newark do not claim each other's traffic (checked on a recording of all three).
- Time to touchdown is distance over ground speed, shown as minutes under an `EST MIN`
  header and `eta_min_est` in `state()`; it is never presented as a scheduled time.
- *Runway in use* is shown (`RWY 27 EST`) only when aircraft on final line up with a
  runway's published heading; for parallel runways only the number is shown, because
  ADS-B position cannot honestly tell 27L from 27R from the heading alone.
- Airline names come from the shared ICAO designator table; origin and destination,
  with *show routes* on, from adsbdb.com under the same terms as the aircraft app.

**Scheduled board (AeroDataBox, key required).** AeroDataBox was chosen over the
alternatives (checked 2026-11-29):

| API | Airport board endpoint | Free tier | Cost of a board refresh |
|---|---|---|---|
| **AeroDataBox** (chosen) | `/flights/airports/{icao}`: both directions in one call; scheduled, revised and runway times, status (`Boarding`, `GateClosed`, `Delayed`, `Approaching`, `Canceled`, ...), terminal, gate, runway, codeshare status, ATC callsign | RapidAPI Basic: 400 units/month, non-commercial, attribution | 2 units |
| FlightAware AeroAPI | `/airports/{id}/flights/scheduled_departures` etc., 15 flights per "result set" | Personal: $5 usage free per month (personal/academic use only) | $0.005 per result set, several per board |
| AirLabs | `/schedules?dep_iata=` | Free plan exists; quota and terms not stated on the live page (rendered as template placeholders) | 1 request per direction |
| aviationstack | `/flights?dep_iata=` | 100 requests/month, non-commercial | 1 request per direction |

Request: `GET {gateway}/flights/airports/icao/{ICAO}?offsetMinutes=-60
&durationMinutes={60 + refresh + 180, max 720}&direction=Both&withLeg=false
&withCancelled=true&withCodeshared=true&withCargo=false&withPrivate=false
&withLocation=false`. Gateways: `aerodatabox.p.rapidapi.com` (headers
`X-RapidAPI-Key`, `X-RapidAPI-Host`), `prod.api.market/api/v1/aedbx/aerodatabox`
(`x-api-market-key`), `api.aerodatabox.com` (`X-Api-Key`). Times arrive as
`{"utc": "2026-11-29 14:20Z", "local": "2026-11-29 09:20-05:00"}`; the board shows
airport-local time. Codeshare entries (`IsCodeshared`) are folded into their
operating flight. **Expected calls:** 86 400 / refresh seconds a day, 2 units each:

| Refresh | Calls/day | Units/month | Plan |
|---|---|---|---|
| 240 min (default) | 6 | 360 | Free Basic (400) |
| 60 min | 24 | 1 440 | Pro (5 000) |
| 30 min | 48 | 2 880 | Pro |
| 15 min (minimum) | 96 | 5 760 | Pro 2 / Ultra |

Remarks: `CANCELLED` red, `DIVERTED` red, `DLY hh:mm` amber (5 minutes or more
late), `GATE CLSD` amber, `BOARDING` green, `ON TIME` green (only when a revised time
confirms it), `GATE A10`, `DEP hh:mm`, `LND hh:mm`, and `SCHEDULED` when there is no
live information. With a live source too, an arrival shows `FINAL` or `APPROACH`
from ADS-B only when exactly one tracked aircraft has its callsign and no other
scheduled arrival shares it. A missing key shows `NO API KEY`; HTTP 401/403 shows
`KEY REJECTED`. The free plan requires attribution: the footer reads `AERODATABOX`
and `state()`/the app card carry the credit. **Implemented from the OpenAPI document
and tested with a documented-shape payload only; unverified against the real
service.**

**Event.** List flight numbers or callsigns under *watch* (`BA117`, `BAW117`): each
raises one `airport.arrival` event when it is on final (live), or when its scheduled
status becomes `Approaching` (dedupe key `airport:<ICAO>:<flight>`, re-armed after 30
minutes). IATA flight numbers are matched to the callsigns airlines usually use
(`BA117` → `BAW117`) through a small hand-curated designator table; airlines that fly
alphanumeric callsigns need the callsign itself.

## UK rail departures

**Source: Rail Data Marketplace, "Live Departure Board" product** (Darwin LDBWS as
REST/JSON, the replacement for the National Rail OpenLDBWS SOAP service).

- Subscribe (free) on raildata.org.uk; the product's *Specification* tab shows its
  URL and a **consumer key**. Store the key under Settings → API credentials as
  `rdm_ldb_api_key`. It is sent as the `x-apikey` header.
- Base URL (advanced setting, pre-filled):
  `https://api1.raildata.org.uk/1010-live-departure-board-dep1_2/LDBWS`. Other
  projects use `…/1010-live-departure-board-dep/LDBWS` (without a key the gateway cannot tell
  which is current); paste whatever your subscription shows (a full operation URL is trimmed at `/api/`). Only public
  `https` addresses are accepted, fetched through the SSRF guard.
- Request: `GET {base}/api/20220120/GetDepBoardWithDetails/{CRS}?numRows=9
  [&filterCrs=LDS&filterType=to][&timeOffset=n]&timeWindow=120`; arrivals use
  `GetArrBoardWithDetails`, which the departure product does not route: subscribe to
  the arrivals product and paste its URL and key. The product's Swagger document
  (`20220120.LDBWebService`) also lists `GetDepartureBoard`, `GetArrivalBoard`,
  `GetArrivalDepartureBoard`, `GetArrDepBoardWithDetails`,
  `GetNextDepartures[WithDetails]/{crs}/{filterList}`,
  `GetFastestDepartures[WithDetails]/{crs}/{filterList}` and
  `GetServiceDetails/{serviceId}`. Limits from the LDBWS documentation:
  `0 < numRows < 10` for the "WithDetails" operations (150 otherwise),
  `-120 < timeOffset < 120`, `timeWindow` up to 120.
- Answer (`StationBoardWithDetails`): `generatedAt`, `locationName`, `crs`,
  `filterLocationName`, `filtercrs`, `filterType`, `nrccMessages[{"Value": "<html>"}]`,
  `platformAvailable`, `areServicesAvailable`, `trainServices`, `busServices`,
  `ferryServices`. Each service: `std`/`etd` (or `sta`/`eta`), `platform` (only when
  `platformAvailable`), `operator`, `operatorCode`, `isCancelled`, `cancelReason`,
  `delayReason`, `length` (coaches; 0 = unknown), `serviceID`, `origin`/`destination`
  (`locationName`, `crs`, `via`), `subsequentCallingPoints[{callingPoint: [{locationName,
  crs, st, et|at, isCancelled}]}]`, `formation`, `uncertainty`. `etd` is `On time`, a
  time, `Cancelled`, `Delayed` or other text (`No report`), shown as given.
- Without a key the gateway answers `401 {"fault": {"faultstring": "Failed to resolve
  API Key variable request.header.x-apikey"}}`; with a wrong key `401 Invalid ApiKey`
  (both seen live). The app shows `NO KEY` without the credential and `KEY REJECTED`
  on 401/403.
- Licence: Darwin feeds are under "NRE OGL" (OGL v2.0 with NRE amendments); National
  Rail's developer page makes attribution of National Rail as the data provider "a
  requirement of use" and reserves its logos. PixelHub credits "Powered by National
  Rail Enquiries" on the app card, in `state()` and on the disruption page, and draws
  no logos. Darwin APIs are free up to 5 million requests per 4-week railway period.
- **Live departures verified.** Live verification, 2026-11-29 23:18 UTC: the default LDB endpoint returned HTTP 200 for Wandsworth Town (WNT) using an owner-supplied consumer key. The production parser accepted seven services with scheduled/estimated times, destinations and platforms. This verifies live departures and the default URL prefix; arrivals, cancellations and disruption messages were not observed in that response. The credential is stored only in the local instance’s SQLite credential store.
- **Station names.** Stations are configured by CRS code; the board shows
  `locationName` as Darwin returns it. NaPTAN's `RailReferences` (OGL) maps CRS codes
  to names, but only inside the full national NaPTAN download, so no table is bundled.
- **Legacy alternative, not implemented:** OpenLDBWS
  (`lite.realtime.nationalrail.co.uk/OpenLDBWS/`), the SOAP service with a token in a
  SOAP header. RDM is its successor.

Screens: the board (time, destination, platform or `BUS`, expected: `ON TIME` green,
a later time amber, `CANCELLED` red; at 64×32 the time column shows when the train
actually goes, coloured by status), a scrolling "calling at" ticker for the next
service, a service page (expected, platform, operator, coaches, delay or cancel
reason) for the next train and the first disrupted one, and the NRCC messages
(HTML stripped, word-wrapped and paged). *Walk minutes* hides trains leaving before
you could reach the platform. With *notify*, each cancelled or delayed (≥ *delay
minutes*) service on the board raises one `rail.cancelled` / `rail.delayed` event
(dedupe key `rail:<CRS>:<serviceID>:<kind>`). Times are UK local (Europe/London).

## GTFS Realtime transit departures

**Transit departures** is independent of UK rail and TfL. In **Applications →
Transit departures**, leave **Source** on **Demo** for an offline SIM board.
Select the screen in the header first to give it a separate stop. Two screens
can use different platforms while sharing one live download.

- **MassDOT** uses public Boston data. Stop ID `70076` is Park Street toward
  Alewife. For a bus example, `7922` is Arlington Heights Busway. Use the
  exact boarding stop ID in `stops.txt`, including leading zeros. A station
  containing several platforms may have no predictions of its own.
- **Custom** takes an operator's public HTTPS **TripUpdates** protobuf URL
  and optionally a matching static GTFS ZIP URL. Use a short provider
  credit and confirm the operator permits these displays and polling
  intervals. The feed must be directly accessible, without redirects,
  authentication, query strings or private network access. Only use
  public URLs. These settings are included in settings backups.
- An optional name overrides the timetable name. Without a ZIP, set the
  agency time zone explicitly. It defaults to UTC. Only explicit stop IDs
  and absolute departure predictions are usable without a timetable.
  Route IDs are shown when no route name is known.

### Endpoints, access and terms

| Source | Request | Access and refresh |
| --- | --- | --- |
| [MassDOT TripUpdates](https://github.com/mbta/gtfs-documentation/blob/master/reference/gtfs-realtime.md) | GET `https://cdn.mbta.com/realtime/TripUpdates.pb` | Public, no key. PixelHub requests every 30 seconds while subscribed, up to 4 MiB decoded and 25,000 entities per response. |
| [MassDOT schedule](https://github.com/mbta/gtfs-documentation/blob/master/reference/gtfs.md) | GET `https://cdn.mbta.com/MBTA_GTFS.zip` | Public, no key. Once daily while subscribed per timetable URL and stop, including after an uncached start. Maximum 48 MiB compressed, 300 MiB expanded and 25,000 calls at the stop. |

The linked feed documentation gives no numeric CDN quota. These are
PixelHub limits. Check the [MassDOT developer licence](https://www.mass.gov/doc/developers-license-agreement-11132009/download)
before using the preset. Credit MassDOT, preserve the meaning of the data
and avoid marks, logos and any suggestion of endorsement. The provider
can change or withdraw the feeds. No transit data is bundled with PixelHub.

### Reading the display

The app reads [GTFS Realtime 2.0](https://gtfs.org/documentation/realtime/reference/)
full snapshots and matches calls against the
[static schedule](https://gtfs.org/documentation/schedule/reference/).
Only individually reported departures are shown. The app does not build a
complete day timetable, infer downstream delays, or substitute an arrival
for a departure. The optional schedule supplies route names, destinations,
the agency time zone, stop sequences and service dates for interpreting
delays. It supports regular boarding stops and after-midnight service
times. Frequency-based trips require an absolute prediction.

- **EST** marks a predicted local departure time. **--** means there is no
  usable prediction. A cancellation can be matched from the timetable
  even when the operator sends no stop updates. Skipped and cancelled
  calls never show a boarding time.
- Predictions clear when the feed is more than two minutes old. A feed
  clock over two minutes ahead is treated as an error. A stop with no
  current updates can show no departures even when services are scheduled.
- **SIM** marks the offline demo and provider simulations. The dashboard
  state includes stop, time zone, freshness, attribution and individual
  departures. It omits feed URLs.

Verification on 18 December 2026 used public MassDOT downloads and
matched a TripUpdates prediction to the static timetable for stop `7922`.
Both requests succeeded through PixelHub's guarded HTTP transport.
The two-display sharing test used simulated providers. Screens were
inspected in software. No physical transit panel was tested.

## TfL status and arrivals

- `GET https://api.tfl.gov.uk/Line/Mode/tube,dlr,overground,elizabeth-line/Status`
  (one request for every chosen mode): per line `id`, `name`, `modeName`,
  `lineStatuses[{statusSeverity, statusSeverityDescription, reason, validityPeriods}]`.
  A line can have several statuses (a planned closure and the overnight "Service
  Closed"); the worst is shown, ranked by PixelHub from TfL's severity list
  (`/Line/Meta/Severity`: 0 Special Service … 10 Good Service … 20 Service Closed).
- `GET https://api.tfl.gov.uk/StopPoint/{naptanId}/Arrivals`: predictions with
  `lineId`, `lineName`, `modeName`, `stationName`, `destinationName`, `towards`,
  `platformName`, `expectedArrival`, `timeToStation`. Minutes count down from
  `expectedArrival`; under a minute shows `DUE`.
- Both recorded live on 2026-11-29 (a weekend night with planned closures) for the
  tests. Overground lines now carry their 2024 names (Liberty, Lioness, Mildmay,
  Suffragette, Weaver, Windrush).
- **Limits:** anonymous use works but is limited to 50 requests a minute; a free
  account at api-portal.tfl.gov.uk with the "500 Requests per min" product gives an
  `app_key` (store as `tfl_app_key`; sent as a query parameter, never shown).
  Over the limit TfL answers `429`. Answers carry `cache-control: max-age=30`.
- **Terms:** tfl.gov.uk's terms pages sit behind a bot check and could **not** be
  read from the verification environment. According to search-engine extracts of the
  Transport Data Service terms page (not read directly; re-check), the terms are
  based on OGL v2.0 and ask for "Powered by TfL Open Data" and, for OS-derived data,
  "Contains OS data © Crown copyright and database rights" (plus a Geomni notice for
  some datasets). PixelHub shows "Powered by TfL Open Data" in the footer, on the
  app card and in `state()`, and draws no TfL logos or roundels.
- **Line colours** are the RGB values in TfL's Colour Standard (Issue 11,
  `content.tfl.gov.uk/tfl-colour-standard.pdf`), used as plain facts for the 3-px
  bar beside each line. The Northern line's black is drawn dim white (black does not
  light an LED).
- Disruptions come first (worst first, favourites first among equals), then
  favourite lines, then one dim row each for lines closed overnight and lines with
  good service; the reasons of the lines on screen scroll in the footer. With *notify*,
  a favourite line leaving good service raises one `tfl.disruption` event (dedupe key
  `tfl:<line>:<severity>`); overnight "Service Closed" does not, and the event re-arms
  when the line is back to good service.
- **Finding StopPoint ids.** Ask the API in a browser:
  `https://api.tfl.gov.uk/StopPoint/Search/trafalgar?modes=bus` lists matching stops
  with their ids (e.g. `490013766E`), or by position,
  `https://api.tfl.gov.uk/StopPoint?lat=51.5074&lon=-0.1278&stopTypes=NaptanPublicBusCoachTram&radius=200`
  lists each stop with its `indicator` ("Stop N") and routes. Stations use their
  `940GZZLU…` (Underground), `940GZZDL…` (DLR) or `910G…` (rail)
  ids, e.g. `940GZZLUOXC` for Oxford Circus. A search helper in the web UI is out of
  scope: the generic settings form cannot host one.

## Radio: APRS, Meshtastic, MeshCore

All three apps are **receive-only**: PixelHub never transmits, never publishes
to a mesh and sends nothing to APRS-IS except its login line. Protocol details,
what was verified and what was deliberately left out are in
[radio.md](radio.md); the table rows above summarise sources and terms.

- **APRS-IS** (aprs-is.net "Connecting to APRS-IS", "Server-side filter
  commands", "APRS-IS Servers"; aprsc `doc/CONFIGURATION.md`, all read
  2026-11-29): login `user CALL-SS pass -1 vers PixelHub <version> filter …`,
  `-1` being the documented receive-only passcode; the owner's own callsign is
  required (aprs-is.net: the login must be a unique callsign-SSID; PixelHub
  appends a separate SSID, default `PH`). Lines starting with `#` are server
  comments; aprsc sends one every 20 s, so PixelHub treats 90 s of silence as a
  dead link. Lines are at most 512 bytes. Filters used: `r/lat/lon/km` (range),
  `g/CALL*` (messages to you), `b/…` (watch list) plus an optional advanced
  term.
- [Radio activity](radio-activity.md) covers PSK Reporter, WSPR and spot feeds.

## Simulation

Every provider has a deterministic simulated source (same data types, no
network) used when Settings → Data sources says so, globally or per provider.
Simulated data is marked `SIM` on the matrix (a violet tag in the footer, or
in the header on small displays) and in the web UI.

## AI usage

Verified against primary documentation on 2026-12-18. The
[optional collectors](ai-usage.md) run on the owner’s computer. Provider
credentials stay there. PixelHub subscribes only to the configured push
keys. Verification used documented response fixtures, without live
organization credentials.

| Source and endpoint | Access and meaning | Limits and terms |
|---|---|---|
| [OpenAI Costs](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs) • `GET https://api.openai.com/v1/organization/costs` | Bearer organization Admin API key. Current UTC month, daily buckets, USD amounts. API spend is separate from ChatGPT plan usage. | Requests 31 buckets per page, documented maximum 180. Follow account rate limits and the [OpenAI Services Agreement](https://openai.com/policies/services-agreement/). |
| [Anthropic Usage and Cost Analytics](https://platform.claude.com/docs/en/manage-claude/usage-cost-analytics-api) • `GET https://api.anthropic.com/v1/organizations/analytics/cost` | Console Admin API key or eligible Enterprise Analytics key in `x-api-key`. Uses `anthropic-version: 2026-10-21` and `anthropic-beta: analytics-usage-cost-2026-08-24`. Converts USD cents to dollars. | Beta. Current UTC month only, maximum 31 days per request. Provider reporting may lag and exclude commitment fees. Follow organization limits and [Anthropic commercial terms](https://www.anthropic.com/legal/commercial-terms). |
| [OpenRouter credits](https://openrouter.ai/docs/api/api-reference/credits/get-remaining-credits) • `GET https://openrouter.ai/api/v1/credits` | Bearer management key recommended. One read of total purchased credits and total usage, with no reset date. | No fixed request rate assumed. Respect account limits and [OpenRouter terms](https://openrouter.ai/terms). Credits can expire. |
| [Claude Code status line](https://code.claude.com/docs/en/statusline) and [monitoring](https://code.claude.com/docs/en/monitoring-usage) | User-supplied local status-line JSON. Five-hour and seven-day rate limits are optional. Only explicitly reported values are read. OpenTelemetry includes sessions and token counters, with approximate cost, and is not required. | No network request to Claude from this mode. Availability depends on the user’s plan and session. Use only authorized output under the applicable [Anthropic terms](https://www.anthropic.com/legal/). |
| [Codex non-interactive JSON output](https://developers.openai.com/codex/noninteractive/) | User-supplied `codex exec --json` output. Counts tokens in completed turns for the supplied run. No account quota is inferred. | No network request to OpenAI from the collector in this mode. Normal Codex usage and [OpenAI terms](https://openai.com/policies/terms-of-use/) apply to the run. |

API services may be paid. The collector performs one report per invocation
and accepts up to eight pages, each at most 1 MiB with a 12-second network
timeout. It refuses redirects and stops on errors including HTTP 429.
Wait for the provider’s retry interval before trying again. The hub’s
`POST /api/push/<key>` requires a scoped token, allows 16 KiB per request
and 12 KiB of structured data, and permits a burst of ten followed by
one request every two seconds per key.

## Air quality

Verified against the [Open-Meteo air quality documentation](https://open-meteo.com/en/docs/air-quality-api),
[API terms](https://open-meteo.com/en/terms) and [pricing](https://open-meteo.com/en/pricing)
on 2026-12-18. A live request for a public London coordinate returned numeric
indices, four pollutant concentrations in µg/m³ and a Unix timestamp.

```
GET https://air-quality-api.open-meteo.com/v1/air-quality
    ?latitude=51.51&longitude=-0.13&timeformat=unixtime
    &current=european_aqi,us_aqi,pm2_5,pm10,nitrogen_dioxide,ozone
```

No key on the public endpoint. Non-commercial use only, under 600 requests
per minute, 5,000 per hour, 10,000 per day and 300,000 per month. Commercial
deployments require a subscription and a separate customer endpoint, which
this app does not use. PixelHub requests each distinct location every
30 minutes, normally 48 requests per day.

Air quality data by [Open-Meteo](https://open-meteo.com/en/docs/air-quality-api)
and [CAMS ENSEMBLE](https://atmosphere.copernicus.eu/air-quality).
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). PixelHub selects
and rounds current values and labels the index bands. These are model
estimates, not readings from a sensor at the chosen address.

## Calendar agenda

Reviewed [RFC 5545](https://www.rfc-editor.org/rfc/rfc5545.html)
on 2026-12-18, especially content lines (§3.1), dates, times and recurrence
rules (§3.3), events (§3.6.1) and exclusions (§3.8.5). The owner supplies
the endpoint as a secret calendar subscription URL in Settings. There is no
fixed external calendar service or account integration.

PixelHub issues a read-only HTTPS GET to the published calendar URL.
Authentication is the private subscription link, with no cookies, account
logins, additional headers or redirects. Use only calendars you are allowed
to access and display. The publishing service controls its limits, terms and
permission to redistribute events. PixelHub limits responses to 1 MiB and
refreshes every ten minutes with a minimum five-minute retry delay.
Verified with synthetic iCalendar fixtures and a guarded mock HTTP transport.
No private calendars were accessed.

## Markets

Reviewed 2026-12-18. Each screen selects one source. All key names below are
credentials in **Settings**. Never put an API key in a ticker or display name.

| View | GET request and authentication | Limits, terms and verification |
|---|---|---|
| FX | [Frankfurter v2](https://frankfurter.dev/) `https://api.frankfurter.dev/v2/rates?providers=ecb&base=GBP&quotes=EUR,USD`, no key | Daily reference rates. No daily or monthly quota, abuse protection applies. [ECB reuse conditions](https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html) require accurate reproduction and source credit. PixelHub credits the European Central Bank via Frankfurter, polls every six hours and rounds display values. Live request verified. |
| Cryptocurrency | [CoinGecko Demo simple price](https://docs.coingecko.com/demo/reference/simple-price) `https://api.coingecko.com/api/v3/simple/price` with `ids`, `vs_currencies`, `include_24hr_change=true` and `include_last_updated_at=true`. Send `coingecko_demo_key` in `x-cg-demo-api-key`. | [Demo plan](https://www.coingecko.com/en/api/pricing) for testing and exploration, 100 requests/minute and 10,000 credits/month. One request every ten minutes per distinct list and currency, around 4,464 per 31 days. [Powered by CoinGecko](https://www.coingecko.com/en/api). [Licensing and attribution](https://support.coingecko.com/articles/1043089972-what-are-the-differences-between-commercial-and-custom-licenses) apply. No redistribution or commercial use assumed. Verified against primary docs and fixtures, no personal key used. |
| Stock and index | [Alpha Vantage](https://www.alphavantage.co/documentation/) `https://www.alphavantage.co/query` with `function=GLOBAL_QUOTE` or `function=INDEX_DATA&interval=weekly`, `symbol` and the `alpha_vantage_key` credential as `apikey`. | End-of-day stock quotes, weekly index closes. Index access can require a premium plan. [Standard free allowance](https://www.alphavantage.co/support/) of 25 requests/day shared by all users of a key. One request per symbol every six hours. [Personal, non-commercial use](https://www.alphavantage.co/terms_of_service/) unless separately licensed. Verified live with public IBM and DJI weekly demo queries. |
| Exchange | [Twelve Data market state](https://twelvedata.com/docs/markets/market-state) `https://api.twelvedata.com/market_state?code=XNYS`, using the `twelve_data_key` credential in [Authorization](https://twelvedata.com/docs/introduction/libraries) as `apikey <key>`. | [Basic plan](https://twelvedata.com/pricing) for personal non-commercial use. 8 credits/minute, 800/day. Each fetch costs one credit. Five-minute polling uses about 288 credits/day per distinct exchange. Do not redistribute. Live response verified with the provider's demo header and XNYS code. Countdowns are estimates from reported durations. |

Repeated screens with identical requests share a fetch. Additional screen
settings, retries and other applications can use more of each account's quota.
These are delayed informational views. Check data licensing before displaying
prices or schedules outside your own private installation.

### Natural Earth maps and place names

At build time only, [the basemap builder](../scripts/build_basemap.py) reads
`https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_{scale}_{layer}.geojson`
for scales `110m` and `50m` and layers `admin_0_countries`, `coastline`,
`admin_0_boundary_lines_land`, `lakes` and `populated_places_simple`.
These are static files, with no API key or published data-service quota.
Use a local copy with `--source` for repeat builds. The [public-domain
terms](https://www.naturalearthdata.com/about/terms-of-use/) and source files
were checked on 2026-12-18. Display devices and browser maps use the bundled
data and make no calls to Natural Earth or external tile providers.

## Uptime and infrastructure

These integrations were checked against primary documentation on 2026-12-18.
The local aggregate collector was exercised on a development host. Tests for
external services use response fixtures, a mock transport and a mock TCP
connection. No private deployment, account or live service check was needed.

| Source | Endpoint and access | Limits and terms |
|---|---|---|
| HTTP and TCP | A single owner-specified GET URL or TCP host and port. No redirects or login. TCP connects, sends nothing and closes. | One check per minute per target with a six-second timeout. Use only explicitly authorized health endpoints. The host's policy applies. |
| [Uptime Kuma metrics](https://github.com/louislam/uptime-kuma/wiki/Prometheus-Integration) | GET `/metrics`. The optional [metrics API key](https://github.com/louislam/uptime-kuma/wiki/Prometheus-API-Keys) is a Basic password with empty username over HTTPS. [Metric definitions](https://github.com/louislam/uptime-kuma/blob/master/server/prometheus.js) supply monitor status and response milliseconds. | One check per minute. 1 MiB response limit. Use an authorized deployment and keep metrics private. |
| [GitHub Actions runs](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository) | GET `https://api.github.com/repos/{owner}/{repo}/actions/runs?per_page=1`, optional branch. Public repositories allow anonymous access. Use a fine-grained token with Actions read permission for selected private repositories. | [REST limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) are typically 60 requests/hour per IP unauthenticated or 5,000/hour per authenticated user, shared with other applications. Every five minutes per repository and branch, at least 65 seconds between app requests. [GitHub API terms](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#h-api-terms) apply. |
| [System totals](https://psutil.readthedocs.io/stable/) | Local CPU, memory, root drive and boot time from psutil. No network, credentials or host identification. | Sampled every 30 seconds. Restricted counters are unavailable. |
| [Prometheus](https://prometheus.io/docs/prometheus/latest/querying/api/) | GET `/api/v1/query?query=…` on the configured server. Use a read-only query endpoint returning a scalar or one vector sample. | Operator-managed access, quota and usage policy. |
| [Grafana](https://grafana.com/docs/grafana/latest/developer-resources/api-reference/http-api/api-legacy/other/) | GET `/api/health` for database health and version. Follow deployment authentication policy. | Operator-managed, legacy health API. |
| [Kubernetes](https://kubernetes.io/docs/reference/kubernetes-api/apps/deployment-v1/) | GET `/apis/apps/v1/namespaces/{namespace}/deployments/{name}/status`. Grant only read access to the chosen deployment status. | Cluster authorization, quotas and operator policy apply. |
| [Proxmox VE node status](https://github.com/proxmox/pve-manager/blob/master/PVE/API2/Nodes.pm) | GET `/api2/json/nodes/{node}/status`. Use a token restricted to `Sys.Audit` on that node. CPU is a [ratio](https://github.com/proxmox/pve-common/blob/master/src/PVE/ProcFSTools.pm). | Operator-managed, read-only authorization. |
| [Docker Engine list response](https://github.com/moby/moby/blob/v27.5.1/api/swagger.yaml) | Use a filtered export of the `GET /v1.47/containers/json` response. No daemon connection. Only `Names` and `State` are needed. | An administrator must authorize the export. Never expose or mount the Docker socket. |

Prometheus, Grafana, Kubernetes, Proxmox and Docker summaries use existing
[custom sources](custom-sources.md) with deployment-specific access and
terms. The HTTP JSON source uses GET, optional stored credential headers,
a 256 KB cap and at least 30 seconds between requests. A webhook or an
administrator's local JSON export can supply the same response shape offline.

### Energy flow · local meters

[Energy flow](energy.md) reuses the owner's connections. No hosted energy service,
additional account or public data licence is involved. The owner controls access,
broker limits and rights to the readings. One shared subscription per sensor or topic.

- [Home Assistant WebSocket](https://developers.home-assistant.io/docs/api/websocket/)
  at `/api/websocket`, [REST](https://developers.home-assistant.io/docs/api/rest/)
  fallback at `/api/states/{entity_id}`, long-lived access token from Settings.
  [Sensor units](https://developers.home-assistant.io/docs/core/entity/sensor/)
  must describe power or battery percentage. Event-driven updates, 30 s REST fallback.
- [Victron Venus OS MQTT](https://github.com/victronenergy/dbus-flashmq)
  uses local broker authentication and `N/<portal>/system/0/` followed by
  `Dc/Pv/Power`, `Dc/Battery/{Power,Soc}`, `Ac/{Grid,Consumption}/L{1,2,3}/Power`.
  Read the JSON `value` in W or %. The shared connection publishes the optional
  `R/<portal>/keepalive` every 30 s. No writes to device settings.

Checked the primary documentation and simulated payloads. Real installation checks
are tracked in ph-sfh.

### Wake-on-LAN

The [manual control](wake.md) sends one 102-byte UDP broadcast to
`255.255.255.255:9`. The payload follows the [Microsoft NDIS magic
packet description](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntddndis/ns-ntddndis-_ndis_pm_parameters)
checked 2026-12-18. Six FF bytes precede sixteen copies of the individual
adapter address. The broadcast has no authentication or reply. Use it only
on networks and computers you control. There is no third-party service,
cloud account, quota or data licence. PixelHub applies its management
action limits and a ten-second interval per running app instance.
Simulation never opens a socket. Verification used mocked UDP and
deterministic rendering. No physical wake-up was attempted.

### News feeds · RSS and Atom

PixelHub makes an HTTP(S) GET to the feed address saved in Custom sources.
On 2026-12-18 the guarded reader and news display were checked with live
[RSS from NASA](https://www.nasa.gov/feed/) and
[Atom releases from uv](https://github.com/astral-sh/uv/releases.atom).
Both checks used a single public request without credentials. These test
URLs are not bundled subscriptions. PixelHub limits each feed to 1 MB
and 30 entries, with a 15-minute default interval and a five-minute minimum.
Publisher quotas and permissions vary. Check the applicable
[NASA usage guidance](https://www.nasa.gov/nasa-brand-center/images-and-media/)
and [GitHub terms](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service)
before reuse. No third-party stories are bundled with the app.

### Hacker News top stories

The [News & feed ticker](feeds.md) uses the [official public Firebase v0
API](https://github.com/HackerNews/API), checked 2026-12-18. No key or
login is required. GET `https://hacker-news.firebaseio.com/v0/topstories.json`
returns ranked IDs. GET `https://hacker-news.firebaseio.com/v0/item/{id}.json`
returns each item. PixelHub keeps only story titles, never visits destination
URLs, and shares a single snapshot. At most ten item requests follow each
index request, two at a time, every ten minutes while in use. Responses are
capped at 32 KiB for the index and 128 KiB per item. A refresh times out
after 20 seconds. Retries start at one minute and back off.

The API publishes no rate limit. The API repository's MIT licence does
not relicense submitted content or linked articles. Respect the [Y Combinator
terms](https://www.ycombinator.com/legal/#tou) and publisher rights. No site
scraping. Verification used primary documentation, a live top-stories and
item fetch on 2026-12-18, HTTP fixtures and local simulation. [OPML](https://2005.opml.org/spec2.html) import uses the local
file only. The ordinary RSS/Atom source policy applies when using a feed.

### Mountain conditions · summit estimates and Veneto avalanche bulletins

Checked primary documentation and live anonymous requests on 18 December 2026.
The Python clients validated 72 hourly records and eight English bulletin zones.
Both providers poll every 30 minutes while subscribed and expire after one hour.
See [Mountain conditions](mountains.md) for interpretation and safety limits.

- Weather data by [Open-Meteo.com](https://open-meteo.com/en/docs).
  `GET https://api.open-meteo.com/v1/forecast` with latitude, longitude, elevation,
  `timeformat=unixtime`, `timezone=GMT`, `forecast_days=3` and hourly
  `temperature_2m,freezing_level_height,wind_speed_10m,wind_gusts_10m,precipitation_probability`.
  No key. [Free API terms](https://open-meteo.com/en/terms) cover non-commercial
  use only, under 600 requests/min, 5,000/hour, 10,000/day and 300,000/month per IP.
  CC BY 4.0. PixelHub converts units, evaluates complete hourly runs and calculates
  [NWS wind chill](https://www.weather.gov/media/epz/wxcalc/windChill.pdf).
- [AINEVA open data](https://bollettini-en.aineva.it/more/open-data) for Veneto.
  `GET https://bollettini.aineva.it/albina_files/latest/IT-34_en_CAAMLv6.json`,
  English CAAML v6, no key, no published numerical limit found. One shared
  document for all selected zones. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  PixelHub summarises the maximum of the selected zone's active ratings.
  Consult the [full bulletin](https://bollettini-en.aineva.it/) before travelling.

## Space

The [Space app](space.md) has three independent, keyless views.

- **Launch Library 2** by [The Space Devs](https://thespacedevs.com/llapi).
  `GET https://ll.thespacedevs.com/2.3.0/launches/upcoming/?format=json&mode=list&limit=5`.
  The public tier allows 15 requests per hour without a key. PixelHub shares
  a ten-minute schedule with a five-minute minimum between attempts.
  [Terms](https://github.com/TheSpaceDevs/Tutorials/blob/main/faqs/faq_TSD.md)
  allow using the data and sharing derived work. They discourage forwarding
  unmodified data and welcome credit. No images or third-party artwork are
  used. Verified on 2026-12-18 against [the API documentation](https://ll.thespacedevs.com/docs)
  and five records from the requested development host `lldev.thespacedevs.com`.
  The development data may be stale. Production launches were not polled for testing.
- **NOAA SWPC OVATION**. `GET https://services.swpc.noaa.gov/json/ovation_aurora_latest.json`.
  [Forecast description and grid](https://www.swpc.noaa.gov/products/aurora-30-minute-forecast).
  One global grid every ten minutes. No key, no published request quota,
  public-domain US government data credited to NOAA SWPC. Read locally at
  the nearest degree without sending a location. Checked 65,160 live grid
  cells and both UTC timestamps on 2026-12-18.
- **Solar activity** uses the same four NOAA SWPC products documented above
  for HF conditions, with no extra polling when both apps are active.
  All four live responses were parsed successfully on 2026-12-18.

## Radio activity

The [Radio activity app](radio-activity.md) is receive-only. Each live view
requires the station owner's callsign in the app settings. Simulation sends
nothing. Sources and terms checked on 2026-12-18.

- **PSK Reporter** (`psk-reporter`). Unauthenticated HTTPS
  `GET https://retrieve.pskreporter.info/query` with `senderCallsign`,
  `mode=FT8`, `flowStartSeconds=-3600`, `rptlimit=100` and `rronly=1`.
  The [developer guide](https://pskreporter.info/pskdev.html) recommends
  at least five minutes between queries and warns that heavy users may
  be blocked. PixelHub polls every ten minutes with a five-minute minimum
  per provider. The live query returned a valid empty XML response.
  Non-empty rows were tested with fixtures. No bulk redistribution licence
  is assumed.
- **WSPRnet via WSPR Live** (`wspr-live`). Unauthenticated
  `GET https://db1.wspr.live/?query=…` using the documented read-only
  ClickHouse interface. Fixed query of `wspr.rx` for one validated
  `tx_sign`, supported bands and the last hour, newest 100 rows at most.
  The [service rules and API reference](https://wspr.live/) require
  **non-commercial use and results freely accessible to everyone**.
  Keep queries efficient and filter on time and band. No numerical
  request quota is published. PixelHub polls every ten minutes with a
  five-minute minimum. Two live rows validated against the response model
  from a limited time and band query. Raw reports may contain errors.
- **DXSpider and Reverse Beacon Network** (`dx-spider`). Public plain-text
  TCP to `dxc.hamserve.uk:7300`. The [G1FEF node operator](https://g1fef.co.uk/connecting-to-a-dxspider-cluster-node/)
  allows readers to log in with their own callsign. Posting requires
  registration and is unsupported. PixelHub sends only the callsign and
  [`set/skimmer`](https://wiki.dxcluster.org/wiki/How_to_connect). It uses
  the downstream cluster [recommended for end users by RBN](https://beta.reversebeacon.net/pages/Telnet%2Bservers%2B30).
  One shared connection per callsign, 180-second idle timeout, retry
  backoff from one to 15 minutes. No numerical quota or separate
  redistribution licence was found. Spots use
  [DX cluster frequencies in kHz](https://www.dxcluster.org/usermanual_en-4.html)
  and the [skimmer marker](https://www.dxatlas.com/cwskimmer/Files/CwSkimmer.pdf#page=74).
  Checked with protocol documentation and simulated sockets. Live login
  requires the station owner's callsign and consent.

### Fitness · personal Strava TCX imports

Verified the [Strava export instructions](https://support.strava.com/en-us/articles/15401919-how-do-i-export-my-strava-data),
[Garmin TCX v2 schema](https://www8.garmin.com/xmlschemas/TrainingCenterDatabasev2.xsd)
and [Strava API Agreement](https://www.strava.com/legal/api) on 18 December 2026.
Strava limits API data to the consenting athlete. This app uses the owner's exported
TCX files locally. No Strava API endpoint, login, key, polling or quota applies.
Use only your own data, on a private display, subject to [Strava's terms](https://www.strava.com/legal/terms).

The [Fitness importer](fitness.md) sends 1–80 session summaries per run to
`POST /api/push/{key}` with a scoped PixelHub token in `X-PixelHub-Token`.
Only sport, start timestamp and lap distance and time totals leave the computer.
No track points or account data are needed. Checked against synthetic TCX files.
Personal export validation is tracked in ph-4ow.

## Forza Motorsport Data Out

[Forza Support](https://support.forza.net/hc/en-us/articles/21742934024211-Forza-Motorsport-Data-Out-Documentation)
documents one-way UDP at 60 Hz and the Dash fields.
[SimHub](https://github.com/SHWotever/SimHub/wiki/Sharing-UDP-data-with-other-applications)
documents forwarding the game's original UDP payload. Both checked 2026-12-18.
Use your own licensed game and session. There is no vendor API credential,
cloud query or published request quota. No rights to republish game assets
are assumed. The local receiver accepts the 331-byte format on loopback UDP
port 5300. Local UDP is unauthenticated. The bridge uses a revocable PixelHub
token at `/api/bridge/v1/stream` or `/api/bridge/v1/messages`, subject to
the normal 30 telemetry messages per second server limit.

An independent check of the [public FMDatasport sample](https://github.com/ESQVR/FMDatasport)
compared speed to the local velocity magnitude and lap time to elapsed
milliseconds. [ForzaTelemetryReader](https://github.com/grimsi/ForzaTelemetryReader)
also documents metres per second. No sample bytes or parser code are bundled.
[Setup and live verification](forza.md) require the owner's game.

### Now playing · local players

[Now playing](music.md) reads an owner's [Home Assistant media player](https://developers.home-assistant.io/docs/core/entity/media-player/)
via the shared connection (`/api/websocket`, event updates, or
`GET /api/states/{entity_id}` every 30 s in fallback). Long-lived token in Settings.
Owner-controlled limits and media rights apply. A local player can instead push
to `POST /api/push/{id}` with a scoped `X-PixelHub-Token`. Only owner-provided
inline pixel covers are accepted. There are no album image requests.

Service review on 18 December 2026, **no direct requests implemented**.

- [Spotify currently playing](https://developer.spotify.com/personal/documentation/web-api/reference/get-the-users-currently-playing-track)
  uses `GET /v1/me/player/currently-playing` with OAuth scope
  `user-read-currently-playing`. [Rate limits](https://developer.spotify.com/documentation/web-api/concepts/rate-limits)
  include burst controls and unpublished quota buckets shared across personal apps.
  HTTP 429 carries Retry-After. [Policy](https://developer.spotify.com/policy)
  and [design rules](https://developer.spotify.com/documentation/design)
  require official marks and links to the content.
- [Last.fm recent tracks](https://www.last.fm/api/show/user.getRecentTracks)
  uses `GET https://ws.audioscrobbler.com/2.0/?method=user.getrecenttracks` with
  username and API key. [Terms](https://www.last.fm/api/tos) require a **paid
  Pro account** for this use and limit ordinary access to small personal,
  non-commercial projects, 2 requests/s averaged over five minutes and 50,000
  requests/calendar month across the owner's accounts. They also require linked
  attribution and separate artwork rights.

The non-interactive panels cannot provide the required links. Permissions
and account checks are tracked in ph-6o9. No streaming-service marks, account
tokens, protected covers or playback sessions are used.

### Independent Meshtastic gateway design

[The optional gateway boundary](meshtastic-gateway.md) uses the existing
[Meshtastic JSON topic](https://meshtastic.org/docs/software/integrations/mqtt/),
`<root>/2/json/<channel>/<gateway-id>`, on an owner-managed MQTT broker.
Use a TLS-verified read-only account scoped to selected topics. This is a
push stream with the broker's limits and PixelHub's 64 KiB message limit.
No hosted service, channel credentials or radio commands are involved.
The [protobuf repository](https://github.com/meshtastic/protobufs) and
[official Python client](https://github.com/meshtastic/python) use GPL-3.0
and remain outside the PixelHub distribution. Confirm permission for all
forwarded readings. Checked the official documentation and licence notices
2026-12-18. The proposed JSON boundary passed a synthetic consumer test.
No external gateway is bundled or live-tested.

## Living city and new live boards

[Living city](living-city.md) uses the existing Open-Meteo forecast and,
when enabled, the adsb.lol point endpoint documented above. No new
credentials are required. The traffic query uses the Aircraft app's default
metric radius of 25 km and four-minute interval. Matching subscriptions
share requests. The scene only draws a jet for recent local traffic within
10 km. Other moving elements are artwork. The location is sent only to
enabled live sources. Weather and aircraft use their existing simulation
providers. No commercial rights are implied.

| Display | Origin and access | Policy and verification |
| --- | --- | --- |
| Weather radar | [RainViewer](https://www.rainviewer.com/api/weather-maps-api.html) public GET at `https://api.rainviewer.com/public/weather-maps.json`, radar and coverage PNGs from `https://tilecache.rainviewer.com`. No key. | Personal and educational use only. Credit RainViewer. Ten-minute polling while active, cached coverage. Verified a live London composite and mask. |
| Marine radar | Owner-controlled AIS-catcher `/api/v1/vessels?view=brief` or a local JSON file or webhook. No PixelHub vendor account. | Use authorised receivers only. Custom HTTP minimum 30 seconds. Check local redistribution rights. Tested with fixtures using the documented schema. |
| Live sports | [OpenLigaDB](https://www.openligadb.de/nutzungsbedingungen) GET at `https://api.openligadb.de/getmatchdata/{league}` and `/getlastchangedate/{league}/{season}/{group}`. No key. Also accepts a custom scoreboard. | ODbL 1.0. Community scores can lag. At least 61 seconds between checks during play and up to six hours between checks otherwise. Live Bundesliga round verified. |

See [Radar and sports](radars-sports.md) for the exact tile formats, usage
limits, attribution, supported score formats and setup instructions.

## Gaming and media

| Service | Requests and access | Limits and terms |
|---|---|---|
| [Steam Web API](https://partner.steamgames.com/doc/webapi_overview) | HTTPS GET on `api.steampowered.com` at `/ISteamUser/GetPlayerSummaries/v2`, `/IPlayerService/GetRecentlyPlayedGames/v1` and optionally `/ISteamUserStats/GetPlayerAchievements/v1`. User key via `x-webapi-key`, player ID and up to 99 explicitly chosen profiles. | At most three requests per five-minute refresh before retries. [Valve terms](https://steamcommunity.com/dev/apiterms) specify 100,000 requests per day. Use your own key and permission from each participant. |
| [Plex](https://developer.plex.tv/pms/) | HTTPS GET `/status/sessions` on your server, with `X-Plex-Token` and a client identifier. | Every 30 seconds. No universal quota documented. [Plex terms](https://www.plex.tv/about/privacy-legal/plex-terms-of-service/) apply. |
| [Jellyfin](https://github.com/jellyfin/jellyfin/tree/master/Jellyfin.Api/Controllers) | HTTPS GET `/Sessions` or `/Items/Latest` on your server using MediaBrowser authorization. | Sessions every 30 seconds or recent additions every five minutes. No universal quota documented. Follow server access rules and get consent before displaying shared activity. |

These integrations were checked against primary documentation and offline
responses. [Entertainment setup](entertainment.md) covers permissions, expiry,
local PC readings and optional push data. Living city reuses the Open-Meteo and
adsb.lol sources above. Household stores manually entered data locally.

## Optional layout catalogues

**Dashboards → Marketplace → Online** initiates a single anonymous HTTPS
GET when the user requests a load or refresh. The PixelHub collection
uses [the reviewed source file](https://raw.githubusercontent.com/tyleruk2000/pixel-hub/270fa837a7a2268f8021c3196245ab08abd238c8/community/layouts.json)
from this MIT repository. The file was retrieved live and checked through
the hub. See [GitHub raw files](https://docs.github.com/en/repositories/working-with-files/using-files/viewing-and-understanding-files)
and [acceptable use](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies).
No fixed raw-file quota is assumed. The hub never polls the catalogue.
It accepts 1–32 layouts, limits the response to 512 KiB and stops after 12
seconds. A supplied community link uses the same contract and its publisher's
terms. The host sees the hub's connection address. No saved credentials,
location, dashboard data or login session are sent.

## Tidevale Gazette

The [optional editor](tidevale-ai.md) is off by default. It sends one
[Ollama generation request](https://docs.ollama.com/api/generate) per active
world day to `POST http://127.0.0.1:11434/api/generate`. The URL is fixed.
The [local API](https://docs.ollama.com/api/authentication) needs no key.
PixelHub disables environment proxies and redirects, imposes a 20-second
total timeout and accepts at most 16 KiB of uncompressed JSON. The local
server runs on the owner’s hardware. PixelHub uses no paid inference API.

Only fixed, fictional headline candidates are supplied to the model. No
names, raw events, credentials or location data go into the prompt.
[Structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
constrain the response. PixelHub also checks both selections against the
current day’s candidates before inserting the original story text locally.
The local tags [qwen3:0.6b](https://ollama.com/library/qwen3:0.6b) and
[qwen3:1.7b](https://ollama.com/library/qwen3:1.7b) use Apache 2.0.
PixelHub bundles neither the models nor Ollama. To disable cloud features
across Ollama itself, see [Ollama’s local-only setting](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).

Verified 20 December 2026 with both installed models on a local Mac.
The smaller model was also checked through Tidevale on all five display
layouts. Tests use mock responses for malformed output, redirects,
response limits, timeouts and restart behaviour.
