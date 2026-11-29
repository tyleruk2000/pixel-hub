# Data sources

Every external service PixelHub's built-in apps use, what it costs and what
its terms ask of us. Each entry was checked against the live service and its
published documentation on the date given; terms change, so re-check before
relying on them commercially. PixelHub sends a generic `User-Agent`
(`PixelHub/<version>`) and no personal data.

| Source | Used by | Auth | Cost | Rate limit | Licence / attribution | Verified | Notes |
|---|---|---|---|---|---|---|---|
| [Open-Meteo forecast API](https://open-meteo.com/en/docs) `api.open-meteo.com/v1/forecast` | Weather (`open-meteo`) | None | Free for **non-commercial** use only; paid plans for commercial use | < 600/min, 5 000/h, 10 000/day, 300 000/month per IP | Data CC BY 4.0: show "Weather data by Open-Meteo.com" with a link next to the data | 2026-11-29 | No severe-weather alerts are offered, so none are shown. PixelHub polls every 15 min per location (~96 calls/day) |
| [AviationWeather.gov Data API](https://aviationweather.gov/data/api/) `aviationweather.gov/api/data/metar`, `/taf` | Airport weather (`aviationweather`) | None | Free | 100 requests/min; asks for a custom User-Agent and requests "limited in scope and frequency"; `204` means no data | NWS information is public domain; credit the source, do not imply NWS endorsement | 2026-11-29 | One request per product covers all stations (up to 10); polled every 5 min. Not for flight planning |
| [NOAA SWPC services](https://www.swpc.noaa.gov/content/data-access) `services.swpc.noaa.gov` | HF conditions (`noaa-swpc`) | None | Free | None published | Public domain (NOAA); credit NOAA SWPC, do not imply endorsement | 2026-11-29 | Four small JSON products per refresh, every 15 min |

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
Measured sources (PSK Reporter, WSPR, reverse beacon networks) are planned
separately. Rules, per band group:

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

## Simulation

Every provider has a deterministic simulated source (same data types, no
network) used when Settings → Data sources says so, globally or per provider.
Simulated data is marked `SIM` on the matrix (a violet tag in the footer, or
in the header on small displays) and in the web UI.
