# Data providers

`pixelhub.providers` owns all external data access. Apps never fetch in
`render()`; they subscribe to a provider through the `ProviderManager` and read
the latest `Snapshot`. One fetch and one cache entry serve every app that wants
the same data.

## Writing a provider

```python
from collections.abc import Hashable
from datetime import datetime, timedelta

import httpx
from pydantic import BaseModel, ConfigDict

from pixelhub.providers import Provider, get_json


class Current(BaseModel):
    model_config = ConfigDict(frozen=True)  # snapshots are shared: keep values immutable

    temperature_c: float


class SimulatedCurrent:
    def sample(self, now: datetime) -> Current:
        return Current(temperature_c=10.0 + now.hour % 12)  # depends only on `now`


class Weather(Provider[Current]):
    id = "weather"
    refresh_interval = timedelta(minutes=10)
    stale_after = timedelta(minutes=30)          # must be >= refresh_interval
    timeout = timedelta(seconds=10)              # default
    min_request_interval = timedelta(seconds=2)  # optional, across all keys of this id
    source = "api.example.com"                   # label on live snapshots

    def __init__(self, latitude: float, longitude: float) -> None:
        self.latitude, self.longitude = latitude, longitude

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (round(self.latitude, 2), round(self.longitude, 2))

    async def fetch(self, client: httpx.AsyncClient) -> Current:
        return await get_json(client, "https://api.example.com/current", Current,
                              params={"lat": self.latitude, "lon": self.longitude})

    def simulated(self) -> SimulatedCurrent:
        return SimulatedCurrent()
```

Rules:

- **Key.** `provider.key` is `ProviderKey(id, params)`. Instances with equal
  keys must be interchangeable; the manager keeps the first one. Round
  parameters (as above) so near-identical requests share one entry. Two
  different classes using one id are rejected.
- **`fetch` raises on any failure.** `get_json` streams the body with a byte cap
  (1 MB default), calls `raise_for_status()` and validates with your Pydantic
  model. An HTTP error, a timeout, an oversize body and a `ValidationError` all
  count as failed fetches. Never return placeholder data.
- **`simulated()` is required** (architecture §5): a deterministic source of the
  same type, used in simulation mode, demos and tests.
- Settings are checked when first subscribed: positive durations,
  `stale_after >= refresh_interval`, `source` may not be `"simulated"`.
  `backoff_base` (5 s) and `backoff_max` (15 min) can also be overridden.

## Using a provider from an app

Apps never see the manager. They declare the provider ids they use in the
manifest and subscribe through the `AppContext` passed to `start()`:

```python
from pixelhub.sdk import AppContext, AppManifest, AppPlugin, DataSubscription, Freshness, draw_frame

class MyApp(AppPlugin[MyConfig]):
    manifest = AppManifest(id="my-app", ..., required_providers=("weather",))

    async def start(self, ctx: AppContext) -> None:
        loc = ctx.preferences.location             # None until set in Settings
        self._weather: DataSubscription[Current] | None = (
            ctx.subscribe(Weather(loc.latitude, loc.longitude)) if loc else None
        )

    async def stop(self) -> None:
        if self._weather is not None:
            self._weather.close()

    def render(self, canvas, ctx) -> None:
        data = Freshness.of(self._weather, ctx.now)  # OK / STALE / WAITING / ERROR, age, simulated
        body = draw_frame(canvas, ctx, title="WEATHER", data=data)  # stale marker + SIM tag
        snapshot = self._weather.snapshot if self._weather else None   # Snapshot[Current] | None
        ...
```

- `ctx.subscribe(provider)` refuses a provider whose `id` is not in
  `manifest.required_providers` (so the web UI can list every app's sources
  before they run). New data calls the app's `request_render()` unless
  `render_on_change=False`.
- Subscribe in `start()`, close in `stop()`. The engine also closes anything
  left open after `stop()`, and records which keys each app used, for the
  status shown with the app.
- `start()` runs again when the owner changes the location in Settings or a
  stored credential: subscribe from the current `ctx.preferences` and
  `ctx.secret(name)`; there is nothing to watch.
- Read `subscription.snapshot` in `render()`, `update()` or `state()`; never
  fetch there.

`on_change` (for direct manager users) runs synchronously in the event loop
when there is new data: the first snapshot, a value different from the
previous one (`!=`), or fresh data after the previous snapshot had gone stale.
Repeated identical fetches only update `fetched_at`. Exceptions in callbacks
are logged and contained. `Subscription` is also a context manager.

### Credentials

`ctx.secret("name")` returns a credential the owner stored under Settings →
API credentials, or `None`. Pass it to your provider's constructor; keep it
out of `params` (so it never appears in status keys), logs and `state()`.
`describe_error` already strips request URLs, so keys in query strings do not
leak into status messages. The built-in providers need no credentials.

## Lifecycle and freshness

- **Polling only while subscribed.** An entry starts polling with its first
  subscriber and stops (its task is cancelled) when the last one closes.
- **Cache survives unsubscribe.** An idle entry keeps its last snapshot and its
  schedule: re-subscribing within `refresh_interval` serves the cached snapshot
  and does not refetch early (apps in a rotation do not hammer APIs). Overdue
  data is fetched immediately.
- **Bounded memory.** One snapshot per key. At most `max_entries` (64) keys; when
  a new key is added, least-recently-used *idle* entries are evicted. Subscribed
  entries are never evicted (the cap is exceeded with a warning instead).
- **Schedule.** After success the next fetch is `refresh_interval` later. After
  the *n*-th consecutive failure it is
  `min(backoff_base * 2**(n-1), backoff_max)` scaled by a random factor in
  [0.5, 1.0) ("equal jitter"). A 429 or 503 with `Retry-After` (seconds or
  HTTP-date) waits at least that long, clamped to one hour. Success resets the
  count.
- **Timeout.** `provider.timeout` bounds the whole `fetch`, measured on the
  injected clock. The shared client's own socket timeouts (30 s, connect 10 s)
  are only a backstop.
- **Rate limit.** `min_request_interval` spaces requests across all keys with
  the same provider id (e.g. many locations against one API).
- **Last-known-good.** A failure never clears the snapshot. Apps keep showing
  it, and `is_stale` flips once it is older than `stale_after`.

`Snapshot` fields: `value`, `fetched_at` (aware), `source`, `stale_after`;
helpers `age(now)` (never negative), `is_stale(now)` (`age > stale_after`),
`simulated`.

### Status (for health and UI)

`manager.statuses()`, `manager.status(key)` and `subscription.status()` return a
frozen, JSON-serialisable `ProviderStatus`:

| field | meaning |
|---|---|
| `state` | `idle` (no subscribers), `error` (last attempt failed; snapshot may still be served), `pending` (no data yet), `stale` (succeeded but data older than `stale_after`), `ok` |
| `stale` | a snapshot exists and is stale (independent of `state`) |
| `last_success`, `last_attempt`, `next_attempt` | aware datetimes; `next_attempt` is None while idle |
| `last_error`, `consecutive_failures` | short message (no request URLs, so API keys in query strings do not leak) and count |
| `source`, `subscribers`, `key`, `provider_id` | for display |

## Running the manager

PixelHub creates one manager per process (in the hub, with the engine's
clock), starts it with the service and closes it on shutdown; apps only see
`AppContext`. To run one yourself (tests, scripts):

```python
manager = ProviderManager(
    clock=clock,               # anything with now() and async sleep_until(); the engine's Clock fits
    simulate=False,            # True = global simulation mode, or a set of provider ids
    max_entries=64,
    user_agent="PixelHub/0.1.0",  # default; generic, no personal data
)
manager.start()        # inside the running loop; subscribe() may be called before
manager.set_simulation(True, {"aviationweather": False})  # at runtime: default + per-id overrides
...
await manager.aclose() # cancels and awaits every task, closes the HTTP client
```

There is one shared `httpx.AsyncClient` (8 connections, 4 keep-alive, no
redirect following), created lazily on the first live fetch, so pure
simulation never builds one. Tests pass `transport=httpx.MockTransport(...)`, a
virtual clock and `rng=lambda: 1.0` (no jitter); nothing sleeps for real.
`get_json(..., no_content=EMPTY)` returns `EMPTY` for an HTTP 204 (APIs that
answer "nothing to report" that way); otherwise a 204 is a failed fetch.

### In the service

- **Settings → Data sources** (`GET/PUT /api/settings/data`, stored as the
  `data` setting and in backups): a global "use simulated data" switch and a
  per-provider override (`live` or `simulated`).
- **`GET /api/providers`**: every provider id an installed app declares, its
  mode, whether it is simulated now, the apps using it and each cached key's
  `ProviderStatus`. Each app in `GET /api/apps` carries `providers`, the
  statuses of the keys it used in its current or last run.
- **Health**: a subscribed key whose last attempt failed is listed in
  `GET /api/health` → `provider_errors` and makes the status `degraded`.
- `pixelhub render --app weather --out w.png [--simulate]` waits (up to 15 s)
  for the app's providers before taking the frame.

## Simulation and replay

With `simulate=True` (or the provider's id in `simulate`) the manager calls
`provider.simulated().sample(now)` on the same schedule instead of fetching.
Snapshots and statuses carry `source == "simulated"`, so UIs can show a SIM
badge. No network access happens.

`set_simulation(default, overrides)` switches at runtime. Entries whose mode
changes drop their cached snapshot and fetch status (live and simulated data
are never mixed, and nothing stale from the other mode is shown) and, if
subscribed, attempt again at once; it returns whether anything changed so the
caller can re-render.

`Replay` plays recorded `(timestamp, value)` samples against the clock, e.g.
for historical race playback:

```python
replay = Replay(samples, started_at=clock.now(), speed=1.0, delay=timedelta(seconds=8))
replay.latest(now)            # (timestamp, value) | None
replay.position(now)          # origin + (now - started_at - delay) * speed
async for ts, value in replay.play(clock):  # current sample, then each one when due
    ...
```

`delay` may be changed while playing (to match a delayed broadcast); `play`
picks it up the next time it wakes. A simulated source can be built from a
replay: `def sample(self, now): return replay.latest(now)`, falling back to an
explicit "no data" value of your output type.

## User-supplied URLs: the SSRF guard

`pixelhub.providers.netguard` is for URLs typed in by users (custom JSON sources).
Fetch them with a `guarded_client(...)` and `fetch_json(...)`, never with the
shared provider client.

- Only `http`/`https` with a host. Every redirect hop is checked again; at most
  `max_redirects` (3) hops.
- The host is resolved once per request and **all** answers must be public
  (`ipaddress.is_global`, not multicast). IPv4-mapped, NAT64, 6to4 and Teredo
  IPv6 addresses are judged by the IPv4 address inside them. Mixed answers
  (one public, one private) are refused.
- `allow_private=True` is an explicit per-source opt-in for LAN devices (a local
  dump1090, a Home Assistant box). It admits loopback, RFC 1918, link-local,
  CGNAT and unique-local addresses. Multicast, unspecified, `255.255.255.255`
  and cloud-metadata addresses (`169.254.169.254`, `169.254.170.2`,
  `fd00:ec2::254`) stay blocked. Loopback includes PixelHub's own API. Keep
  this opt-in in the management UI and limit access to trusted clients.
- **DNS rebinding.** `GuardedTransport` rewrites the request to the IP address
  it just validated and keeps the original `Host` header and TLS SNI, so the
  certificate is still checked against the hostname. Nothing resolves the name
  a second time between the check and the connect. If one address refuses the
  connection, the next validated one is tried.
- `fetch_json` accepts `application/json` and any `+json` type (configurable),
  and reads at most `max_bytes` (1 MB) of the *decoded* body: an oversize
  `Content-Length` is refused up front, a streamed body is cut off, and gzip
  bombs are caught too.

Known limits: connection pooling is keyed by IP, so two hostnames on the same
validated IP may share a keep-alive connection. Addresses are tried in resolver
order with no Happy-Eyeballs racing. IPv6 zone ids (`fe80::1%eth0`) are
rejected. Environment proxies are ignored (`trust_env=False`), because a proxy
would resolve names itself and pinning would mean nothing. The public/private
classification relies on the Python `ipaddress` tables, which differ slightly
between patch releases.

## Push providers and owner-configured sources

Data that arrives by itself (MQTT, Home Assistant, webhooks) uses
`PushProvider`: implement `async listen(sink)` instead of `fetch` and call
`sink.value(value, at)` for each value, `sink.fail(message)` while the link is
down (the last value stays and goes stale) and `sink.ok()` when it is back.
The manager runs `listen` while the key is subscribed, cancels it after the
last unsubscribe, restarts it with backoff (2 s doubling to 30 s) if it raises
or returns, and samples `simulated()` on `refresh_interval` in simulation mode.

Apps use owner-configured sources through a `SourceRef`
(`pixelhub.sdk.sources`: `MqttRef`, `HomeAssistantRef`, `CustomSourceRef`) and
`ctx.subscribe_source(ref)`, listing the provider ids they may resolve to
(`SOURCE_PROVIDERS`) in `required_providers`; values are JSON, read with
`pixelhub.sdk.extract`. See [mqtt.md](mqtt.md) and
[custom-sources.md](custom-sources.md).

## Built-in providers

| Module | Class (`id`) | Value | Refresh / stale after |
|---|---|---|---|
| `pixelhub.providers.openmeteo` | `OpenMeteoForecast(lat, lon)` (`open-meteo`) | `Forecast`: `current`, 24 `hourly`, 6 `daily` | 15 min / 1 h |
| `pixelhub.providers.aviationweather` | `AviationWeatherReports(stations, with_taf=True)` (`aviationweather`) | `StationReports`: `metars`, `tafs`, `metar(icao)`, `taf(icao)` | 5 min / 30 min |
| `pixelhub.providers.swpc` | `SpaceWeatherProvider()` (`noaa-swpc`) | `SpaceWeather`: SFI, Kp (+24 h history), A, R/S/G, X-ray, flare | 15 min / 1 h |
| `pixelhub.providers.adsb` | `AdsbLolTraffic(lat, lon, radius_nm, api_key=, poll=, routes=)` (`adsb-lol`), `ReceiverTraffic(url, lat, lon, radius_nm)` (`adsb-receiver`), `AdsbExchangeTraffic(..., api_key=)` (`adsbexchange`, paid) | `Traffic`: `aircraft`, `observed_at`, `routes` | 4 min (3 min floor without a key) / 12 min; receiver 5 s / 1 min; ADSBx 30 s / 3 min |
| `pixelhub.providers.opensky` | `OpenSkyTraffic(lat, lon, radius_nm, client_id=, client_secret=)` (`opensky`) | `Traffic` | 5 min anonymous, 1 min with credentials |
| `pixelhub.providers.celestrak` | `CelestrakElements(norad_ids)` (`celestrak`) | `ElementSet`: OMM `elements`, `missing` ids | 8 h / 2 days |
| `pixelhub.providers.aerodatabox` | `AeroDataBoxFids(airport, api_key=, gateway=, refresh=)` (`aerodatabox`, **key required**) | `Schedule`: `departures`, `arrivals` (`ScheduledFlight`) | 4 h default (15 min floor) / 3x refresh |
| `pixelhub.providers.raildata` | `RailDataBoard(crs, api_key=, base_url=, kind=, ...)` (`raildata-ldb`, **key required**; user-supplied base URL through the SSRF guard) | `StationBoard`: `services`, `messages` | 60 s / 5 min |
| `pixelhub.providers.tfl` | `TflLineStatus(modes, app_key=)` (`tfl-status`), `TflArrivals(stop_id, app_key=)` (`tfl-arrivals`) | `LineStatus`, `StopArrivals` | 2 min / 15 min; 30 s / 3 min |

Each module also exports its parsing functions (`parse_forecast_json`,
`parse_metar_json`, `parse_taf_json`, `parse_payloads`), the simulated source
and its `ATTRIBUTION`/`ATTRIBUTION_URL`. Endpoints, terms and derived values
are documented in [data-sources.md](data-sources.md). Plugins may subscribe
to these too (list the id in `required_providers`); equal keys share one
fetch with the built-in apps.

### Adding a provider: checklist

1. Verify the API live: endpoint, parameters, response shape, licence,
   attribution, rate limits, commercial terms. Add a row to
   [data-sources.md](data-sources.md).
2. Frozen Pydantic models for what apps get; a separate permissive model for
   the wire format; a pure `parse_*` function.
3. Record a real response into `tests/fixtures/` and test parsing from it,
   plus the request shape with `httpx.MockTransport`.
4. A deterministic `simulated()` source that exercises every state your app
   draws (all icons, all categories).
5. Polite `refresh_interval`, `min_request_interval` if many keys hit one
   host, `backoff_base` of 30 s or more for public services.
