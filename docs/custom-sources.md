# Custom sources, dashboard tiles and the feed ticker

Your own data, configured in the web UI: **Settings → Custom sources** (including push keys), the
**Dashboard tiles** app's editor and the **News & feed ticker** app. MQTT and Home
Assistant are in [mqtt.md](mqtt.md).

## Kinds of source

| Kind | How data arrives | Limits |
|---|---|---|
| **Webhook** | Another system POSTs to `/api/hooks/<id>` | JSON or `text/plain` UTF-8, 64 KB, burst of 10 then one every 2 s per hook |
| **Push key** | Anything POSTs a value, text, level or progress to `/api/push/<id>`; optionally notifies or changes the screen | JSON, a form or `text/plain`, 16 KB, burst of 10 then one every 2 s per key |
| **HTTP JSON** | PixelHub GETs a URL every *n* s (≥ 30) | JSON content types only, 256 KB, 3 redirects, 10 s |
| **RSS / Atom** | PixelHub GETs a feed every *n* s (≥ 300) | RSS 2.0, RSS 1.0, Atom; 1 MB; up to 30 items |
| **Local file** | PixelHub reads a file every *n* s (≥ 5) | JSON or text, 256 KB, only under `<data dir>/sources/` |

Source values stay in memory by default. Webhooks can retain a last reading and sparkline tiles save recent numeric history. A source's status (last success, errors,
next attempt) is listed with the apps that use it under Settings → Data
sources, and simulation mode applies to these sources like any other.

### Webhooks

**Keep last reading after restart** is off by default. Turn it on to keep
one small delivery in SQLite. The original arrival time determines
freshness. Restoring the value does not replay the webhook event.
The encoded JSON record, including metadata, must fit in 8,000 bytes.
Larger deliveries still work live and replace any previously saved value
with an empty cache. Turning retention off, replacing the token or removing
the source clears the saved value. Leave it off for sensitive payloads.
Push keys do not retain their raw payloads.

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

### Push keys: the easiest way to put something on a display

A push key is a webhook with a fixed, friendly shape, so a one-line `curl`,
a Home Assistant automation or a CI job can show a number without any
expression. Create one under **Settings → Custom sources** (*Push key*); like
a webhook its token is shown **once** and only its SHA-256 is stored, and
**New token** revokes the old one at once. The token goes in
`X-PixelHub-Token`, `Authorization: Bearer <token>` or `?token=`.

```sh
TOKEN=...   # from Settings → Custom sources
curl -X POST http://pixelhub.local:8080/api/push/solar -H "X-PixelHub-Token: $TOKEN" \
  -H 'Content-Type: application/json' -d '{"value": 3.42, "unit": "kW", "level": "ok"}'
curl -X POST "http://pixelhub.local:8080/api/push/door?ttl=600" -H "X-PixelHub-Token: $TOKEN" \
  -H 'Content-Type: text/plain' -d 'OPEN'              # expires after 10 minutes
curl -X POST http://pixelhub.local:8080/api/push/build -H "X-PixelHub-Token: $TOKEN" \
  -d 'title=Deploy&progress=72&level=warn'            # an HTML form works too
```

| Field | Meaning |
|---|---|
| `value` | The reading: a number, a short text (64) or true/false |
| `text` | A line or two of text (256), shown when there is no `value` |
| `title` | What it is (48); the tile's label when the tile has none |
| `unit` | e.g. `kWh`, `%` (8) |
| `level` | `info` (white), `ok` (green), `warn` (amber), `error` (red); default `info` |
| `progress` | 0–100: the tile draws a bar |
| `items` | Up to 10 short strings (repeat `items=` in a form, or `items=a,b`) |
| `ttl` | Seconds (up to 30 days) until the value expires and draws as `--`; also `?ttl=` |
| `icon` | A hint for displays that draw icons (a slug) |
| `data` | A JSON object (12 KB) for apps that read structured data |

A bare JSON number or string is the `value`; `text/plain` is the `text`.
Answers: `202 {"status": "accepted", "expires_at"}`, `403` wrong or missing
token, `404` no such key, `413` over 16 KB, `422` invalid (with the field),
`429` slow down (with `Retry-After`). The stored document has every field
(null when not sent) plus `received_at` and `expires_at`; the key's *stale
after* (default an hour) greys it out if nothing new arrives.

**Showing it.** In the **Dashboard tiles** editor pick the key as a tile's
source and the **Pushed value** style: the value and unit (or the text, or the
list), coloured by `level` (a tile's own thresholds win when set), a bar for
`progress`, `--` once `ttl` has passed. Any other style works too, with an
expression such as `value` or `items | join(", ")`.

**Notifications (`POST /api/notify`).** With *May raise notifications* on,
the same token raises an event: `{title, detail?, kind = "notify", priority? =
"normal", hold_s?, dedupe_key?, clear?}` with the limits of `POST /api/events`
(JSON, a form, or `text/plain` as the title). The source is always `push`;
add a trigger on the Automation page (source `push`) to decide what happens.
The answer is `{outcome}` (`shown`, `announced`, `queued`, `cleared`, …).
`clear: true` with the same title or `dedupe_key` ends it early, so a trigger
marked *only while it lasts* stays up exactly as long as the condition.

**Changing the screen (`POST /api/goto/<app>`).** With *May change what the
display shows* on (off by default: anyone holding the token can then pick the
screen), it is *Show now* for that app, until the next schedule boundary.

Turn either scope on only for keys that need it; they share the key's rate
limit. A key never reaches settings, credentials or anything else.

A shell function:

```sh
pixelhub_push() {  # pixelhub_push <key> <value> [unit] [level]
  curl -fsS -X POST "http://pixelhub.local:8080/api/push/$1" \
    -H "X-PixelHub-Token: $PIXELHUB_TOKEN" -H 'Content-Type: application/json' \
    -d "{\"value\": $2, \"unit\": \"${3:-}\", \"level\": \"${4:-info}\"}"
}
pixelhub_push washer 12 min ok
```

Home Assistant (`configuration.yaml`; keep the token in `secrets.yaml` as
`pixelhub_auth: "Bearer <token>"`), then call `rest_command.pixelhub_push`
from an automation:

```yaml
rest_command:
  pixelhub_push:
    url: "http://pixelhub.local:8080/api/push/{{ key }}"
    method: POST
    headers:
      Authorization: !secret pixelhub_auth
    content_type: "application/json"
    payload: '{"value": {{ value | tojson }}, "unit": "{{ unit | default('') }}", "ttl": 3600}'
```

A GitHub Actions step (the token in a repository secret; the display must be
reachable from the runner, e.g. a self-hosted runner on your network):

```yaml
- name: Show the build on PixelHub
  if: always()
  run: |
    curl -fsS -X POST "$PIXELHUB_URL/api/push/build" \
      -H "Authorization: Bearer $PIXELHUB_TOKEN" -H 'Content-Type: application/json' \
      -d "{\"title\": \"${GITHUB_REPOSITORY#*/}\", \"value\": \"${{ job.status }}\",
           \"level\": \"${{ job.status == 'success' && 'ok' || 'error' }}\", \"ttl\": 86400}"
  env:
    PIXELHUB_URL: ${{ vars.PIXELHUB_URL }}
    PIXELHUB_TOKEN: ${{ secrets.PIXELHUB_TOKEN }}
```

In simulation mode a push key produces a slowly varying percentage with a
progress bar and a level that follows it.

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

![SIM · Two progress rings for disk and cache use](../tests/golden/tiles_ring_800x480_colour.png)

The **Dashboard tiles** app has its own editor (Applications → Dashboard
tiles): up to six pages of one to six tiles. Each tile has a source (MQTT
topic, Home Assistant entity with a search box, or a custom source), a value
expression with a live preview of the current value, and one of six styles:

| Style | Shows |
|---|---|
| Big value | value and unit |
| Value + history | value and a sparkline (up to 48 timestamped samples over the configured window) |
| Gauge | value and a bar from min to max |
| On / off | a lamp and ON/OFF (your values, words and colours) |
| Text | a few lines of text |
| Pushed value | a push key's value, text or list, `level` colour, `progress` bar and `ttl` (above) |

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

A **Value + history** tile keeps the recent numeric samples per app instance
in SQLite. The source, expression and display settings identify a series.
A changed tile starts fresh. Old samples expire from the chart even if
the source stops sending data. Simulation never contributes to live history.
Settings backups exclude both caches. Writes are batched for up to a minute
and flushed on normal shutdown, so a sudden power loss can lose recent samples.

## News & feed ticker

![SIM · Two Hacker News headlines in large type](../tests/golden/feed_hn_800x480_colour.png)

The **News & feed ticker** app shows an RSS/Atom source's headlines one at a time
(*paged*) or as a scrolling line (*scroll*), with the feed's title (or your
label) in the header. [Choose a saved feed](feeds.md) by name for each display.
For other custom sources, set *Expression* to
the text or list to show.
