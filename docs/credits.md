# Credits and artwork

What PixelHub draws with, where it came from, and under which licence.

## Bundled third-party material

| What | Where in the repo | Source | Licence |
|---|---|---|---|
| IBM Plex Sans (Regular, SemiBold) | `src/pixelhub/render/fonts/IBMPlexSans-*.ttf` | IBM Plex project | SIL Open Font License 1.1 (`IBMPlexSans-OFL.txt`) |
| Bitmap fonts (`tom-thumb`, X11 misc-fixed) | `src/pixelhub/render/fonts/*.bdf` | See `src/pixelhub/render/fonts/README.md` | Public domain; tom-thumb MIT / CC0 / CC-BY 3.0 |
| World vector basemap (`basemap_110m.bin` 31 KiB, `basemap_50m.bin` 180 KiB) | `src/pixelhub/sdk/data/` | [Natural Earth](https://www.naturalearthdata.com/) 1:110m and 1:50m countries, coastlines, land boundaries, lakes, lake islands and populated places from [natural-earth-vector](https://github.com/nvkelso/natural-earth-vector/tree/master/geojson), retrieved 2026-12-18. `scripts/build_basemap.py` simplifies, quantises and compresses the geometry | [Public domain](https://www.naturalearthdata.com/about/terms-of-use/), checked 2026-12-18 |
| World land mask (124×46, 62×24) | `src/pixelhub/apps/world_map.py` | Rasterised by PixelHub from Natural Earth 1:50m land polygons | Public domain |

## Transit data and software

The optional Boston departures preset uses data from MassDOT under the
[developer licence](https://www.mass.gov/doc/developers-license-agreement-11132009/download).
The [GTFS Realtime Python bindings](https://github.com/MobilityData/gtfs-realtime-bindings)
use Apache-2.0 and [Protocol Buffers](https://github.com/protocolbuffers/protobuf)
uses BSD-3-Clause. Both are installed dependencies. The bus icon and
departure boards are original PixelHub artwork.

## PixelHub's own artwork

These are drawn in this repository from Pillow primitives and are covered by
the project's licence:

- **Aircraft side elevations** (`apps/aircraft_profiles/`): generic profiles by
  type family, built from smooth curves with proportions from published
  dimensions (overall lengths, fuselage fineness, fin height, engine placement).
  Dimensions are plain facts; no drawing, three-view or livery was traced or
  copied. The fin and cheatline take the airline's accent swatch (a plain
  colour); there are no logos and no livery patterns.
- **Top-view silhouettes and arrows** for the LED matrix (`apps/aircraft_art.py`).
- **Weather, sun and wind icons** (`sdk/icons.py`), both the paper line art and
  the flat colour versions.
- **Skies, maps, charts, boards** (`apps/aircraft_scene.py`, `sdk/charts.py`,
  `sdk/flaps.py`, `sdk/mapping.py`, `sdk/maplayer.py`). The map styling, route
  lines and markers are PixelHub's own; only the outlines come from Natural Earth.

## Options considered and not adopted (2026-11-29)

- **Openly licensed aircraft drawings.** Searches found side-view silhouettes on
  aggregator sites labelled CC0 (freesvg.org) whose original source and author
  could not be verified, silhouettes under CC BY-SA (Wikimedia/Vikidia) and a set
  under CC BY-NC-SA (plane-watch `pw-silhouettes`). None met the bar
  (verified public domain, CC0 or CC-BY, generic rather than type-exact), so the
  drawings stay PixelHub's own.
- **Icon families.** Meteocons (MIT) was evaluated for weather icons; its styles
  rely on gradients and animation and would need a full SVG renderer to look
  right. The bundled icons were redrawn flatter and more muted instead. Lucide
  (ISC), Tabler (MIT) and Phosphor (MIT) remain good candidates if line icons
  are wanted later: bundle only the paths used, with their licence notices.
- **Rasterisers.** Pillow with 4× supersampling (`sdk.vector.Pen`) gives clean
  anti-aliased curves on colour screens and exact 1-bit output on paper, with no
  new runtime dependency on a Raspberry Pi Zero 2 W. `skia-python` (BSD) has no
  armv7 wheels and is large; `cairosvg` needs the cairo system library (LGPL);
  `aggdraw` and `resvg` bindings add native builds for little gain here.

## Ideas from other projects

- **PhoneBox** ([project site](https://ersinkoc.github.io/phonebox/),
  [ersinkoc/phonebox](https://github.com/ersinkoc/phonebox), MIT,
  Copyright (c) 2026 Ersin KOÇ), an app that turns an old phone into a desk
  display. PixelHub's **push keys** (`POST /api/push/<key>` with `value`,
  `ttl` and a "pushed value" tile, `POST /api/notify`, `POST /api/goto/<app>`)
  and **calm takeovers** (a countdown on the current screen before switching,
  with Stay and Go now) are inspired by its push API and page countdown. They
  are written from scratch for PixelHub's trigger model, tokens and design
  language: no PhoneBox code, text, branding or artwork was copied.
  The **dashboard designer** ([dashboards.md](dashboards.md)) took its
  interaction ideas from PhoneBox's page editor after studying its live demo:
  a device-shaped canvas, landscape and upright layouts where the upright one is
  packed automatically from the landscape one until the owner moves a widget,
  a categorised searchable widget palette, per-page tabs and a live preview with
  unsaved changes. The grid maths (push-down collisions, the order-keeping
  upright packing), the editor and every widget were written from scratch in
  TypeScript for PixelHub; no PhoneBox code was ported.


## Mountain forecasts

[Open-Meteo](https://open-meteo.com/) provides forecast data and
[AINEVA](https://bollettini-en.aineva.it/more/open-data) provides regional
avalanche ratings under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
PixelHub converts units, calculates wind chill and summarises active ratings.
See [data sources](data-sources.md) for terms and update intervals.

## OLED panel references

- The LilyGO 1.91-inch V2.0 QSPI profile uses panel and wiring information
  from [LilyGo-AMOLED-Series](https://github.com/Xinyuan-LilyGO/LilyGo-AMOLED-Series/tree/1f2f3fb67c646e1f8c5184a1640a4f1acc27d6f4).
  Copyright © 2023 TTGO. [MIT notice](../firmware/src/boards/oled/THIRD_PARTY.md).
- The SSD1306 profile follows the [Solomon Systech datasheet](https://cdn-shop.adafruit.com/datasheets/SSD1306.pdf)
  and [Adafruit breakout documentation](https://learn.adafruit.com/monochrome-oled-breakouts/wiring-128x64-oleds).
  The [Adafruit reference driver](https://github.com/adafruit/Adafruit_SSD1306)
  was consulted for panel settings. Neither board links a third-party graphics
  driver. Both use the Arduino core and ESP-IDF listed in [firmware licensing](../firmware/LICENSING.md).

## City, radar, scores and entertainment

Skyline, Harbour and Summit use original PixelHub pixel art. Optional
conditions come from [Open-Meteo](https://open-meteo.com/) and aircraft
reports from [adsb.lol](https://www.adsb.lol/).

Weather radar data by [RainViewer](https://www.rainviewer.com/), for personal
or educational use. Sports results from [OpenLigaDB](https://www.openligadb.de/)
are available under [ODbL 1.0](https://www.openligadb.de/lizenz). Simulated
previews use generated test data. [Radar and sports](radars-sports.md) covers
the source limits and attribution.

Steam data is supplied by Valve via the [Steam Web API](https://steamcommunity.com/dev/apiterms).
PixelHub is independent of Valve. [Entertainment setup](entertainment.md)
covers privacy, service terms and authorised use of Plex and Jellyfin.
