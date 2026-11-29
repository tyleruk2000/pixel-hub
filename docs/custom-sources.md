# Custom sources, dashboard tiles and the feed ticker

Your own data, configured in the web UI: **Settings → Custom sources**, the
**Dashboard tiles** app's editor and the **Feed ticker** app. MQTT and Home
Assistant are in [mqtt.md](mqtt.md).

## Kinds of source

| Kind | How data arrives | Limits |
|---|---|---|
| **Webhook** | Another system POSTs to `/api/hooks/<id>` | JSON or `text/plain` UTF-8, 64 KB, burst of 10 then one every 2 s per hook |
| **HTTP JSON** | PixelHub GETs a URL every *n* s (≥ 30) | JSON content types only, 256 KB, 3 redirects, 10 s |
| **RSS / Atom** | PixelHub GETs a feed every *n* s (≥ 300) | RSS 2.0, RSS 1.0, Atom; 1 MB; up to 30 items |
| **Local file** | PixelHub reads a file every *n* s (≥ 5) | JSON or text, 256 KB, only under `<data dir>/sources/` |

Values are kept in memory only. A source's status (last success, errors,
next attempt) is listed with the apps that use it under Settings → Data
sources, and simulation mode applies to these sources like any other.

### Webhooks

Saving a new webhook creates a random token and shows the full URL **once**;
only its SHA-256 is stored. **New token** replaces it (the old one stops at
once). Send it in a header or, for senders that cannot set headers, the query:

```sh
curl -X POST http://pixelhub.local:8080/api/hooks/washer \
  -H 'X-PixelHub-Token: <token>' -H 'Content-Type: application/json' \
  -d '{"status": "Rinse, 12 min left", "power": 412}'
```

Answers: `202` accepted, `403` wrong token, `404` no such hook, `413` too
large, `415` not JSON/text, `429` slow down (with `Retry-After`). The hook needs
no session and its token reaches nothing else. The latest delivery is the
source's value (stale after *Stale after*, default an hour). With *Raise an
event* each delivery raises `webhook`/`hook.<id>` (title: the source name, or
an expression such as `message | truncate(40)`); triggers on the Automation
page decide what happens.

### HTTP JSON and RSS: the SSRF guard

URLs go through `pixelhub.providers.netguard`: public addresses only unless
the source says *This is on my local network*; cloud metadata, multicast and
broadcast addresses are refused always; every redirect is checked again; the
connection goes to the address that was checked. GET only, with optional
headers whose values come from stored credentials (`Authorization` +
prefix `Bearer ` + credential `inverter.token`). Query strings may hold keys:
URLs appear in status keys only as a hash.

### RSS / Atom: defused XML

Feeds are parsed with the standard library's expat and no external
dependency, refusing any document that declares entities in its DTD
(billion laughs, quadratic blow-up), external entities (XXE) and parameter
entities, nested more than 32 deep or larger than 1 MB. Titles and summaries
lose HTML. A feed's value is
`{"title": "...", "items": [{"title", "link", "published", "summary"}]}`.

### Local files

`path` is relative to the `sources` folder in the data directory, letters,
digits, `.`, `_`, `-` and `/` only, no `.` or `..` parts; it is resolved again
on every read and a symlink pointing outside the folder is refused.

## The extraction language

Tiles and webhook event titles read values with a tiny language: a **path**,
then **filters** separated by `|`. It is parsed by PixelHub's own parser into
lookups and calls into a fixed table of pure functions: there is no `eval`, no
template engine, no attribute access, nothing else to call.

```
value                         {"value": 936}                 → 936
data.temp | number | round(1) {"data": {"temp": "21.46"}}    → 21.5
items[0].title | upper        RSS items                      → "FIRST STORY"
readings[-1]                  {"readings": [1, 2, 3]}        → 3
["odd key"].v                 {"odd key": {"v": 5}}          → 5
state | number                Home Assistant entity          → 21.5
attributes.unit_of_measurement                               → "°C"
power | scale(0.001) | fixed(2) | unit(" kW")  {"power": 1234} → "1.23 kW"
state | map("on", "OPEN", "off", "SHUT", "?")                → "OPEN"
ts | date("%H:%M")            ISO-8601 or Unix time (s or ms) → "12:00" (display zone)
missing.path | default("--")                                 → "--"
```

Empty, or `$`, is the whole value. A missing key or index gives *missing*
(drawn as `--`), never an error.

| Filter | Does |
|---|---|
| `round(digits=0)` | round a number |
| `fixed(digits=1)` | number as text with fixed decimals |
| `scale(factor, offset=0)` | `value * factor + offset` |
| `number` | text such as `"21.5"` to a number |
| `abs` | drop the sign |
| `unit("W")` | append text |
| `default(x)` | `x` when missing, null or empty |
| `map(from, to, …, [otherwise])` | replace known values (compared as text) |
| `date("%H:%M")` | format a time; `%a %A %b %B %d %H %I %j %m %M %p %S %y %Y %z %Z %%` only |
| `upper`, `lower` | case |
| `truncate(n)` | first *n* characters |
| `first`, `last`, `len`, `join(", ")` | lists |

Limits: 256 characters, 16 path parts, 8 filters, 16 arguments, strings of 64
characters, numbers up to 10¹⁵; results are cut at 256 characters. Errors
name the position (`unknown filter 'eval' (at character 9)`). A filter given a
value of the wrong type gives *missing*.

## Dashboard tiles

The **Dashboard tiles** app has its own editor (Applications → Dashboard
tiles): up to six pages of one to six tiles. Each tile has a source (MQTT
topic, Home Assistant entity with a search box, or a custom source), a value
expression with a live preview of the current value, and one of five styles:

| Style | Shows |
|---|---|
| Big value | value and unit |
| Value + history | value and a sparkline (48 samples over the window, in memory) |
| Gauge | value and a bar from min to max |
| On / off | a lamp and ON/OFF (your values, words and colours) |
| Text | a few lines of text |

**Thresholds** colour a value green, amber or red (*high is bad* or *high is
good*); the page's status rule takes the worst colour. *Raise an event on red*
raises `tiles`/`threshold` (priority high, title like `Battery 12 %`) when a
fresh value enters red; add a trigger on the Automation page to take over the
display. Stale values are grey and never raise events.

Pages rotate every *Seconds per page*. Below 96×48 pixels a page is shown two
tiles at a time. Presets start a page for common setups: *Energy* (Home
Assistant or Victron Venus OS), *Indoor / outdoor temperature*, *Smart home
status*.

In simulation mode every source produces a slowly varying number from 0 to
100; paths are skipped and formatters still apply.

`GET /api/apps/tiles/state` returns every tile's text, number, level, freshness
and history for dashboards.

## Feed ticker

The **Feed ticker** app shows an RSS/Atom source's headlines one at a time
(*paged*) or as a scrolling line (*scroll*), with the feed's title (or your
label) in the header. Any other custom source works too: set *Expression* to
the text or list to show.
