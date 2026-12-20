# HTTP API

Everything the web UI does goes through this API, so it can also be scripted.
The OpenAPI description is served at `/api/openapi.json` and browsable at
`/api/docs`.

## Conventions

- **Management access.** Anyone who can reach the server can request a
  management session. Restrict it to trusted clients. The management UI
  sends `POST /api/session` with `{}` automatically. Scripts should do this
  once and reuse the returned `pixelhub_session` cookie. It is `HttpOnly`,
  `SameSite=Strict` and also `Secure` over HTTPS. Management endpoints
  return `401` without a valid session. Sessions expire after 30 days. At
  128 active sessions, a new session displaces the oldest one. Public
  routes, device tokens,
  scoped push keys and dashboard display links have separate access rules.
- **Writes are JSON only.** `POST`, `PUT` and `DELETE` must send
  `Content-Type: application/json` (also when there is no body), or get `415`.
  A request whose `Origin` names another host, or whose `Sec-Fetch-Site` is
  `cross-site`/`same-site`, gets `403`. With the `SameSite=Strict` cookie this
  stops other web pages from driving PixelHub through your browser. No CORS
  headers are ever sent.
- **Errors** are `{"detail": "message"}`, or for validation errors
  `{"detail": [{"loc": ["body", "field", …], "msg": "…", "type": "…"}]}` with
  status `422`. App config errors use `loc` `["body", "config", <field>]`.
- **Bodies** are capped at 1 MiB (`413`).
- Times are ISO 8601 with offset.

```bash
# Open a session and keep the cookie, then change the brightness.
curl -c jar -H 'Content-Type: application/json' -d '{}' http://pi:8080/api/session
curl -b jar -X PUT -H 'Content-Type: application/json' \
     -d '{"width":128,"height":64,"brightness":40,"rotation":0}' http://pi:8080/api/display/settings
```

## Session

| Method and path | Body | Result |
|---|---|---|
| `GET /api/session` *(public)* | | `{setup_required, authenticated}` |
| `POST /api/session` *(public)* | `{}` | Creates or reuses a management session and returns `{setup_required, authenticated: true}` |
| `POST /api/setup` | `{}` | Marks first-run preferences complete. Safe to repeat. Returns `{setup_required: false, authenticated: true}` |
| `DELETE /api/session` | `{}` | `204` ends this session. Opening the management UI can start another |

Setup is optional. The initial `setup_required` flag controls the first-run
prompt only. To save location and time preferences, use
`PUT /api/settings/general` before marking setup complete. Upgrades from an
existing admin account skip the prompt. Session and setup requests accept no password fields.

## Display (public, read-only)

| Method and path | Result |
|---|---|
| `GET /api/health` | `{status: "ok"|"degraded", version}`; callers with a management session also get `apps` (health per app), `problems` (plugins that failed to load, stored configs that no longer validate) and `provider_errors` (`"key: message"` for each subscribed data provider whose last fetch failed; any makes the status `degraded`) |
| `GET /api/display` | `{width, height, rotation, brightness, logical_width, logical_height, active_app, protocol}`. `width`/`height` are the panel as wired; `logical_*` the upright size apps render at |
| `GET /api/display/frame.png?app=&orientation=` | The current frame as PNG. `app` previews a catalogue app; `orientation=panel` turns it as a rotated panel receives it |
| `WS /ws/display` | The live frame stream, below |

## Dashboards

Browser dashboards (`/api/dashboards…`, `WS /ws/dashboard`): management,
display links, display-side actions and the state stream are described in
[dashboards.md](dashboards.md#api).

## Apps

| Method and path | Body | Result |
|---|---|---|
| `GET /api/apps` | | Catalogue: `[{id, manifest, source, config_schema, config, enabled, health, running, active, renderable, providers, actions}]`. `manifest` includes `category`, `icon_art`, `required_providers`, `attribution`, `attribution_url` and `actions`; `providers` is the `ProviderStatus` of each data-provider key the app used in its current or last run; `actions` is `[{id, label, icon, input, available}]`, `available` saying whether the app offers it now |
| `GET /api/apps/{id}` | | One app, same shape |
| `PUT /api/apps/{id}/config` | `{config: {…}}` | Validated against the app's schema, stored (only values that differ from defaults) and applied live: a running app restarts with the new settings and every viewer sees the next frame. Returns the app |
| `PUT /api/apps/{id}/enabled` | `{enabled}` | Disabled apps are skipped by rotation and cannot be selected. Returns the app |
| `POST /api/apps/{id}/actions/{action}` | `{}` | Runs an app action (a button such as Timers' `start`; see [plugins.md](plugins.md#actions-buttons-for-your-app)), starting the app meanwhile if no display shows it. `{app, action, running, state, actions}`. `404` unknown app or action, `409` not offered now, app disabled, or refused by the app (`detail` says why), `429` with `Retry-After` past 10 actions at once or 2 per second per app |
| `GET /api/apps/{id}/logs` | | The app's last 100 log lines (memory only), oldest first: `[{at, level, message}]` |
| `GET /api/apps/{id}/state` | | `{app, running, state}`: the app's view model |

## Data providers

| Method and path | Body | Result |
|---|---|---|
| `GET /api/providers` | | `{simulate, providers: [{id, mode, simulated, apps, entries}]}`: every provider id an installed app declares; `mode` is the override (`default`, `live`, `simulated`), `simulated` what it uses now, `entries` one `ProviderStatus` per cached key |
| `GET /api/settings/data` | | `{simulate, providers: {id: "live"|"simulated"}}` |
| `PUT /api/settings/data` | same | Global simulation switch and per-provider overrides (at most 100). Applied live; providers that change mode drop their cached data. Included in backups |

`ProviderStatus` is `{key, provider_id, state, source, subscribers, stale,
last_success, last_attempt, last_error, consecutive_failures, next_attempt}`
with `state` one of `idle`, `pending`, `ok`, `stale`, `error`, and `source`
`"simulated"` for simulated data (see [providers.md](providers.md)).

`config_schema` is the app's JSON Schema. Fields with `"format": "color"` take
`#rrggbb` or a palette name; `"format": "timezone"` an IANA zone name.

## Display settings and selection

| Method and path | Body | Result |
|---|---|---|
| `GET /api/display/settings` | | `{width, height, brightness, rotation}` |
| `PUT /api/display/settings` | same | Width and height 8–512, brightness 0–100, rotation 0/90/180/270. Applied live: display clients get a new hello. `422` if the idle clock would not fit, or if the LED panel output is on and the size differs from its layout |
| `POST /api/display/active` | `{app}` | Shows the app now and pins it until the next schedule boundary (`pin.until`; `null` when nothing is scheduled to change). Ends diagnostics and non-critical interruptions; later events still interrupt. Returns the scheduler status. `422` if the app is disabled or does not fit |
| `DELETE /api/display/active` | | Ends the pin: the schedule decides again. Returns the scheduler status |
| `GET /api/display/clients` | | Connected stream clients: `[{id, kind, app, address, user_agent, connected_at}]`; `kind` is `main`, `preview` or `monitor` |

## LED panel (HUB75)

| Method and path | Body | Result |
|---|---|---|
| `GET /api/display/panel` | | The LED panel settings (below) |
| `PUT /api/display/panel` | same | Saves them. While `enabled`, the display's `width`/`height` are set to the panel layout (`cols × chain_length` by `rows × parallel`). Brightness, rotation, `colour` and `enabled` (once the driver is running) apply live; the other options take effect after a restart. `422` for invalid values |
| `GET /api/display/panel/status` | | `{state, message, library_version, running_as, restart_required, restart_reasons, active, frames_shown, frames_dropped}`. `state`: `not_installed`, `disabled`, `running` or `error`; `restart_reasons` lists the settings that differ from those the driver started with; `active` is those settings (or `null`) |
| `POST /api/system/restart` | `{}` | `202 {restarting: true}`: PixelHub exits with status 75 and systemd, or a container's restart policy when PixelHub is the container's main process, starts it again. `409` otherwise ("restart it yourself") |

Panel settings, named after the driver's `RGBMatrixOptions`:

| Field | Values (default) |
|---|---|
| `enabled` | `false` |
| `hardware_mapping` | `adafruit-hat` (default), `adafruit-hat-pwm`, `regular` |
| `rows`, `cols` | rows per panel 8–64, even (`64`); columns per panel 16–256 (`64`) |
| `chain_length`, `parallel` | 1–16 (`2`); 1–3, and 1 for the Adafruit mappings (`1`) |
| `gpio_slowdown` | 0–10 (`2`) |
| `panel_type` | `""` (default), `FM6126A`, `FM6127` |
| `row_address_type`, `multiplexing` | 0–5 (`0`); 0–30 (`0`) |
| `pwm_bits`, `pwm_lsb_nanoseconds` | 1–11 (`11`); 50–3000 (`130`) |
| `led_rgb_sequence` | a permutation of `RGB` (`RGB`) |
| `disable_hardware_pulsing` | `false` |
| `colour` | `{red, green, blue}` gains 0–100 % (`100`), `gamma` 0.5–3.0 (`1.0`); panel output only |

## Displays and devices

Network devices use their own API under `/api/device/v1` (bearer tokens, no
cookies), specified in [display-protocol.md](display-protocol.md). The
endpoints below manage them; see [devices.md](devices.md).

| Method and path | Body | Result |
|---|---|---|
| `GET /api/targets` | | Every display, the main one first: `[{id, name, group, kind, profile, model, technology, status, app, assignment, settings, effective, telemetry, capabilities, recommended, configured_apps, available_apps, next_switch, next_app, schedule_rule}]`. `kind` is `main`, `device` or `virtual`; `status` `online`, `sleeping`, `offline`, `pending` or `revoked`; `effective` what the server uses now (`pixel_format`, `compression`, `mode`, `brightness`, `max_frame_rate`, `render_profile`, `logical_width`, `logical_height`); `telemetry` the device's last report (`last_seen`, `address`, `rssi_dbm`, `battery_pct`, `firmware_version`, `last_frame_at`, …); `recommended` the apps with a layout for its technology |
| `GET /api/targets/profiles` | | Built-in display profiles: `[{id, label, description, technology, native_width, native_height, orientation, colour, render_profile}]` |
| `GET /api/targets/panorama/preview/{scene}` | Optional `panels` from 1 to 4 | Fixed lighting PNG, 160 pixels per panel by 90 high. Uses the Living city scene IDs in the configuration schema. No location lookup, external requests or assignments. |
| `POST /api/targets/panorama` | `{panels: [{id, expected_assignment}], scene?, clock?, weather?, aircraft?}` | Save Living city left to right and return the ordered targets. Requires 2–4 distinct independent colour screens of equal logical dimensions and profile. Defaults to skyline with clock and weather. A changed assignment returns `409` and invalid combinations return `422` before any change. |
| `POST /api/targets/virtual` | `{profile, name?}` | `201`, the new virtual display. `profile` is a listed id or any `<led\|eink\|lcd\|oled\|amoled>-<W>x<H>[-portrait]`; `422` otherwise. At most 32 displays |
| `GET /api/targets/{id}` | | One display |
| `GET /api/targets/{id}/apps/{app}/config` | | Effective app configuration `{config, inherited}` for this display |
| `PUT /api/targets/{id}/apps/{app}/config` | `{config}` | Validate and save an independent full app configuration for a paired or virtual display; returns `{config, inherited: false}`. `409` for main, `422` for invalid app settings. Shared app config and other displays stay unchanged |
| `DELETE /api/targets/{id}/apps/{app}/config` | `{}` | Remove the custom configuration and resume the latest shared defaults; returns `{config, inherited: true}`. `409` for main |
| `GET /api/targets/{id}/apps/{app}/actions` | | Read the saved instance's `{inherited, revision, actions}` without starting it. An inherited app shares state with every display using its defaults. Each action includes its current availability. |
| `POST /api/targets/{id}/apps/{app}/actions/{action}` | `{inherited, revision}` | Send both fields from the GET response after confirming any shared action. Returns updated controls. A stale instance or scope gives `409`. Uses the same error codes and per-app rate limit as shared actions. |
| `PUT /api/targets/{id}` | `{name?, group?, settings?, assignment?, expected_assignment?}` | `settings`: `{orientation, brightness (null follows main), refresh_interval_s, max_frame_rate, pixel_format, compression, transport ("auto" or a value the display supports), dither, accept_input}`; `assignment`: `{kind: "main"}`, `{kind: "app", app}`, `{kind: "playlist", playlist}` or `{kind: "weekly", default, rules}`. Omitted fields retain their values. For `main` only `name` (required) and `group` apply. A stale `expected_assignment` returns `409`. Invalid fields return `422` with a location |
| `DELETE /api/targets/{id}` | | `204`; revokes a device's token first. `409` for `main` |
| `POST /api/targets/{id}/revoke` | `{}` | Deletes the device's token and closes its connection (`4001`). `409` if it has none |
| `POST /api/targets/{id}/commands` | `{command, value?, duration_s?, pattern?}` | `set_brightness`, `restart`, `identify`, `refetch_config` (protocol §10): sent at once over a push connection, else in the next config. Returns the command with its id |
| `POST /api/targets/{id}/test-pattern` | `{duration_s}` (5–600) | Shows the test pattern on this display only, then its assignment again |
| `POST /api/targets/{id}/input` | `{events: [{kind: "tap"\|"long_press"\|"swipe"\|"action", x?, y?, direction?, name?}]}` | Input from the emulator in upright coordinates; mapped as protocol §9.2. `{results}` |
| `GET /api/targets/{id}/frame.png` | | The current frame, upright, as its pixel format shows it |
| `GET /api/targets/{id}/diagnostics` | | `{statuses: [{at, report}], log, pending_commands}` (last 20 reports, 50 log lines) |
| `GET /api/devices/pending` | | Devices waiting to pair: `[{pairing_id, model, reported_id, technology, native_width, native_height, firmware_version, address, created_at, expires_at}]`. Codes are never listed |
| `POST /api/devices/approve` | `{code, name, group?, replace?}` | Pairs the device showing `code` (case and `-` ignored). `replace`: a display whose settings and assignment move over (it is removed). `422` if no device waits with that code |
| `DELETE /api/devices/pending/{pairing_id}` | | `204`; the device is told `pairing_rejected` |
| `GET /api/settings/discovery` | | `{mdns, status: {state, message, service}}`; `state` `off`, `not_installed`, `advertising` or `error` |
| `PUT /api/settings/discovery` | `{mdns}` | Advertise `_pixelhub._tcp` by mDNS (optional `mdns` extra). Applied live |

Paired and virtual screens report the enabled apps that fit their current view in
`available_apps`. The `schedule_rule` field identifies the active independent rule.
When known, `next_switch` gives the next time the assignment is reevaluated and
`next_app` predicts the app at that point. A rule boundary can keep the same app.
Use the automation status for the main display and screens following it.

A weekly assignment accepts the same `default` and `rules` shapes as automation.
It references the shared playlist library. Send the last assignment as
`expected_assignment` to protect concurrent edits. Updating a schedule needs
only those two fields. A request to delete a playlist used by another screen
returns `422` with the names of the affected screens.

`/ws/display` also streams one display (public, read-only): `?target=<id>`,
or a profile that exists only for the preview: `?profile=eink-792x272`
(`&app=`, `&o=` for the mounting). Frames are upright RGB888 at the display's
logical size, already quantised through its pixel format; the hello adds
`display: {id, name, kind, model, technology, colour, render_profile,
orientation, native_width, native_height, pixel_format,
min_refresh_interval_s, touch}`.

## Automation

See [automation.md](automation.md) for the model and precedence.

| Method and path | Body | Result |
|---|---|---|
| `GET /api/automation` | | `{settings, status, timezone, sun}`. `sun` is today's `{date, sunrise, sunset, polar}` at the configured location, or `null` without one |
| `PUT /api/automation` | the `settings` document | Replaces it, validated and applied live. Returns the same as `GET`. `422` with per-field `loc`, e.g. `["body","rules",2,"end"]`, also for ids that point nowhere (`["body","default","playlist"]`), duplicate ids, apps that are not installed, and sunrise/sunset steps without a location |

`settings`:

| Field | Shape |
|---|---|
| `playlists` | up to 20 × `{id, name, default_dwell_s (5–86400), items: [{app, duration_s \| null}] (≤ 50)}` |
| `default` | `{kind: "playlist", playlist}` or `{kind: "app", app}`: shown when no rule applies |
| `rules` | up to 50, priority order: `{id, name, enabled, days: ["mon"…"sun"], start: "HH:MM", end: "HH:MM", target}`; `end` ≤ `start` runs into the next day, equal means 24 h |
| `triggers` | up to 30, first match wins: `{id, name, enabled, source \| null, kind \| null, min_priority (0–100 or low/normal/high/critical), action: {kind: "app", app \| null} \| {kind: "alert"}, hold_s (5–3600), max_hold_s (≥ hold_s), cooldown_s, debounce_s, suppress_at_night, days, active_from \| null, active_until \| null, announce_s (0–30), until_clear, ends_kind \| null}` |
| `takeovers` | `{min_gap_s (0–3600)}`: minimum time between takeovers |
| `night` | `{enabled, start, end, brightness: 0–100 \| null, app \| null}` |
| `brightness` | `{enabled, points: [{at: "time" \| "sunrise" \| "sunset", time, offset_min (±180), brightness}] (1–12)}` |

Ids are `[a-z0-9-]`, up to 40 characters, chosen by the client.

`status` (also returned by `POST /api/display/active`, the diagnostics
endpoints and `POST /api/events`):
`{active, mode, reason: {label, until, returns_to}, since, next_change_at, next_app, override, interruption, queued, pending (an announced takeover, with `starts_at`), playlist, playlist_index, rule, pin, night, brightness}`.
`mode` is `event`, `override` (diagnostics), `pin`, `night`, `schedule`,
`default` or `idle`. `reason.label` explains it for people
(`Schedule: Morning`, `Event: Aircraft overhead`); `next_app` is what is
expected at `next_change_at`; `brightness` is the level the display runs at
now. `interruption` and each `queued` entry are
`{source, kind, title, detail, priority, priority_name, trigger, trigger_name, app, arrived, until}`
plus `starts_at` (announced only) (`app` `alert` is the takeover screen). `app.switched` events carry the reason
in their message: `Showing Weather (Schedule: Morning)`.

## Events (integrations and webhooks)

| Method and path | Body | Result |
|---|---|---|
| `POST /api/events` | `{source = "api", kind, title, detail?, priority? = "normal", hold_s?, dedupe_key?, clear?}` | Raises an event as an app would (`ctx.emit_event`). `{outcome, trigger, status}`; `outcome` is `shown`, `announced`, `queued`, `extended`, `cleared` (`clear: true` ended something), `stayed`, `debounced`, `cooldown`, `quiet`, `unmatched` or `dropped`. `kind` is a lower-case slug (`service-down`, `f1.safety_car`); `title` up to 48 characters, `detail` 96 |
| `DELETE /api/events/active` | | `204`; ends the current interruption (a queued one may follow). `404` if none |
| `POST /api/events/pending/stay`, `POST /api/events/pending/go` | | The takeover being announced (`status.pending`, with `starts_at`): *stay* cancels it, *go* shows it now. Returns the scheduler status; `404` if nothing is announced |

```bash
curl -b jar -H 'Content-Type: application/json' \
     -d '{"source":"homelab","kind":"service-down","title":"NAS offline","detail":"HTTP 503","priority":"high"}' \
     http://pi:8080/api/events
```

## Integrations: MQTT, Home Assistant, custom sources

Session and CSRF rules as everywhere; details in [mqtt.md](mqtt.md) and
[custom-sources.md](custom-sources.md). Passwords and tokens are stored as
credentials (`mqtt.password`, `mqtt.broker.password`, `homeassistant.token`)
and never returned, except a newly generated broker password or webhook token,
shown once.

| Method and path | Body | Result |
|---|---|---|
| `GET /api/integrations/mqtt` | | `{settings, status, broker, client_installed, broker_installed, password_set, broker_password_set}`; `status.state` is `disabled`, `unavailable`, `connecting`, `connected` or `error`, with messages/s, cached topics and subscriptions |
| `PUT /api/integrations/mqtt` | the settings | Saved and applied live (reconnects, starts or stops the bundled broker). Commands, events and discovery need `publish_state` |
| `POST /api/integrations/mqtt/test` | `{settings, password?}` | Connects once (own client id, not saved): `{ok, message, elapsed_ms}` |
| `POST /api/integrations/mqtt/broker/password` | `{password?}` (8–128; empty generates) | `{username, password}` once; the broker restarts with it |
| `PUT /api/integrations/mqtt/inspector` | `{pattern}` (`+`/`#` allowed) | Watches the pattern for 2 minutes after the last read; `409` if MQTT is not connected |
| `GET /api/integrations/mqtt/inspector` | | `{pattern, messages: [{topic, payload, size, retained, received_at}]}`, newest message per topic, at most 50 |
| `DELETE /api/integrations/mqtt/inspector` | | `204` |
| `GET /api/integrations/homeassistant` | | `{settings: {enabled, url, allow_private, verify_tls}, status, token_set}` |
| `PUT /api/integrations/homeassistant` | the settings | Saved and applied |
| `POST /api/integrations/homeassistant/test` | `{settings, token?}` | `GET /api/config` once: `{ok, message}` |
| `GET /api/integrations/homeassistant/entities?q=` | | `[{entity_id, name, state, unit}]`, at most 50; `502` if Home Assistant cannot be read |
| `GET /api/integrations/sources` | | `{sources: {sources: [...]}, states: [{id, kind, webhook_path, last_delivery}], new_tokens}` (webhook `token_hash` is always empty here) |
| `PUT /api/integrations/sources` | `{sources: [...]}` | Replaces every custom source; existing webhooks keep their tokens, new ones get one in `new_tokens` (once) |
| `POST /api/integrations/sources/{id}/token` | | `{token, webhook_path}`; the old token stops working |
| `GET /api/integrations/presets` | | Tile pages to start from (`energy-ha`, `energy-victron`, `climate-ha`, `smart-home-ha`) |
| `POST /api/integrations/preview` | `{source: {kind: "mqtt", topic} \| {kind: "homeassistant", entity_id} \| {kind: "custom", source}, expression}` | `{ok, text, value, raw, received_at, error, kind}`: the expression applied to the source's current value (custom HTTP/RSS/file sources are fetched at most every 30 s for this). `422` for an invalid expression, with its position |

### Webhooks and push keys (no session)

| Method and path | Body | Result |
|---|---|---|
| `POST /api/hooks/{id}` | JSON or `text/plain`, ≤ 64 KB; token in `X-PixelHub-Token` or `?token=` | `202 {"status": "accepted"}`; `403` wrong token, `404` unknown hook, `413`, `415`, `429` with `Retry-After` |
| `POST /api/push/{id}` | `{value?, text?, title?, unit?, level?, progress?, items?, ttl?, icon?, data?}` as JSON, a form or `text/plain`, ≤ 16 KB; token in `X-PixelHub-Token`, `Authorization: Bearer` or `?token=`; `?ttl=` | `202 {"status": "accepted", "expires_at"}`; `403`, `404`, `413`, `422` (which field), `429` with `Retry-After`. See [custom-sources.md](custom-sources.md#push-keys-the-easiest-way-to-put-something-on-a-display) |
| `POST /api/notify` | `{title, detail?, kind = "notify", priority?, hold_s?, dedupe_key?, clear?}` (or `text/plain` as the title); a push key's token with *may raise notifications* | Raises `push`/`<kind>`: `{outcome}`. `403` without the scope, `422`, `429` |
| `POST /api/goto/{app}` | a push key's token with *may change what the display shows* (off by default) | Like `POST /api/display/active`: `{status: "shown", app}`. `403` without the scope, `404` unknown app, `422` disabled or too large, `429` |

## Sim bridge

Management (session and CSRF like everything above); the bridge's own endpoints
take only a bridge token. See [sim-bridge.md](sim-bridge.md).

| Method and path | Body | Result |
|---|---|---|
| `GET /api/sim-bridge` | | `{protocol, ingest_path, max_tokens, bridges: [{id, name, created_at, connected, transport, address, bridge_version, last_message_at, last_message_age_s, accepted, dropped, invalid, last_error, sims: [{sim, running, version, last_message_at}]}]}` |
| `POST /api/sim-bridge/tokens` | `{name}` | `201 {bridge, token}`: the token is shown once. `409` past 8 tokens |
| `DELETE /api/sim-bridge/tokens/{id}` | `{}` | `204`; the bridge's sockets close (4001). `404` unknown |
| `GET /api/bridge/v1/info` *(public)* | | `{server: "pixelhub", version, protocol, max_message_bytes, max_batch, rates}` |
| `WS /api/bridge/v1/stream` | `Authorization: Bearer phsb1_…` on the upgrade | `401`/`429`/`409` before upgrading; then a `welcome` and one JSON message per text frame from the bridge |
| `POST /api/bridge/v1/messages` | `{messages: [...]}` (1–32, 256 KB); bearer token | `{accepted, dropped, invalid, errors}`; `401`, `413`, `415`, `422` |

## Diagnostics

| Method and path | Body | Result |
|---|---|---|
| `POST /api/diagnostics/test-pattern` | `{duration_s}` (5–600, default 30) | Shows the test pattern app (even if disabled) as a temporary override, then returns to what was showing. Non-critical events wait meanwhile. Returns the scheduler status |
| `DELETE /api/diagnostics/test-pattern` | | `204`; ends the override early |

## System and events

| Method and path | Result |
|---|---|
| `GET /api/system` | Version, host name, platform, Python, uptime, CPU %, load, memory (PixelHub's RSS and the host's), free space on the data directory's disk, network interfaces. Sampled on request |
| `GET /api/events` | The last 200 events, newest first: `[{id, at, kind, level, message, app, repeats}]`. Kinds: `app.switched`, `app.error`, `app.action` (an app action ran, with where from), `display.connected`, `display.disconnected`, `display.panel`, `settings.changed`, `auth`, `automation` (each event received, with its outcome). Identical events within 10 s are merged (`repeats` counts them, same `id`) |
| `WS /ws/events` | Session cookie and same origin required (closes with `1008` otherwise). Sends `{"type":"snapshot","events":[…]}`, then `{"type":"event","event":{…}}` for each new or merged event |

## Settings

| Method and path | Body | Result |
|---|---|---|
| `GET /api/settings/general` | | `{location: {name, latitude, longitude}, timezone, units, hour_format}` |
| `PUT /api/settings/general` | same | `timezone` is an IANA name or `null` (the host's zone); `units` `metric`/`imperial`; `hour_format` 12/24; latitude and longitude both or neither. Applied live |
| `GET /api/settings/secrets` | | `[{name, is_set: true, updated_at}]`. Values are never returned |
| `PUT /api/settings/secrets/{name}` | `{value}` | `204`. Names: letters, digits, `.`, `_`, `-`, up to 64; values up to 4096 characters |
| `DELETE /api/settings/secrets/{name}` | | `204`, or `404` |
| `GET /api/settings/backup` | | A JSON download of all settings except secrets (version 4: adds `mqtt`, `homeassistant`, `custom_sources` with empty webhook token hashes, `discovery`, `network` and `tls`; version 3 added `main_target` and `targets`; version 2 `automation`; version 1 backups restore with their playlist as "Default") |
| `GET /api/settings/backup/contents` | | `{version, included, excluded}`: what a backup holds and leaves out, in words, for the UI to show before downloading |
| `POST /api/settings/restore` | a backup (version 1–4) | Validates everything first, then replaces settings in one transaction and applies them. `{restored_apps, skipped_apps, restored_sections, unchanged_sections, notes}`: sections an older backup lacks are left as they are and listed in `unchanged_sections`; `notes` says what to do next (credentials to set again, webhooks that need a new token, an imported certificate to upload) |

## Network and HTTPS

| Method and path | Body | Result |
|---|---|---|
| `GET /api/settings/network` | | `{settings: {public_url, flasher_url}, address: {url, source, container}, restart}`. `address` is the public address in use: `source` `setting`, `bind`, `detected`, `local` or `container` (then `url` is `null`: inside a container PixelHub cannot know its LAN address). `restart` is `systemd`, `container` or `null` (what `POST /api/system/restart` relies on) |
| `PUT /api/settings/network` | `{public_url, flasher_url}` | `public_url`: `http(s)://host[:port]` or empty; `flasher_url`: an http(s) URL or empty. Applied live to help text and mDNS TXT `url` |
| `GET /api/settings/https` | | `{settings: {enabled, port, mode}, installed, state, message, certificate, ca, imported, warnings}`; `state` `off`, `not_installed`, `no_certificate`, `serving`, `not_running` (restart required) or `error`; certificates as `{subject, issuer, dns_names, ip_addresses, not_before, not_after, fingerprint_sha256}`. Never a key |
| `PUT /api/settings/https` | `{enabled, port (1–65535, default 8443), mode: "generated" \| "imported"}` | Saved and applied: the HTTPS listener starts, moves or stops in place. In backups |
| `POST /api/settings/https/import` | `{certificate, private_key}` (PEM, ≤ 64 KiB each) | Validated (parses, key matches, in date) and stored; `{status, warnings}` (names it lacks, chain order). `422` with the reason. The key is write-only |
| `DELETE /api/settings/https/import` | | `204`, or `404` |
| `POST /api/settings/https/regenerate` | `{new_ca}` | A new server certificate now; with `new_ca` a new local CA too (every device must trust it again) |
| `GET /api/settings/https/ca.crt` | | The local CA certificate as `application/x-x509-ca-cert` (PEM) to install as trusted; `404` before one exists. See [https.md](https.md) |

## `/ws/display`

Public and read-only; messages from the client are ignored.

Query: `app` (preview one catalogue app; without it the client follows the main
display), `w` and `h` (8–512; override the size), `monitor=1` (a preview
inside the management UI: listed as `monitor`, no connect events).

1. Text `{"type":"hello","protocol":1,"width":W,"height":H,"app":ID,"brightness":B}`.
2. Binary frames of exactly `W*H*3` bytes, RGB888 row-major: the latest frame
   at once, then one per change.
3. A new hello whenever the shown app (main display only), the size or the
   brightness changes; the frames after it match it.

Invalid parameters, an unknown app or a size the app cannot render close the
socket with `1008` and a reason; server shutdown closes with `1001`.
