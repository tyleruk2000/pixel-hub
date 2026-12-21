# Writing plugins

An app is a Python class that renders to an RGB canvas. PixelHub ships
[built-in apps](../README.md#included-apps) and loads local apps from the
`plugins` folder in its [data directory](configuration.md#the-data-directory).
The built-in weather app is an example of provider subscriptions and native
layouts. [Weather source](../src/pixelhub/apps/weather.py)

> **Plugins are trusted code.** A plugin is ordinary Python, imported into the
> PixelHub process with the same privileges as the service: it can read and
> write files, open network connections and run programs. It is **not**
> sandboxed. Only install plugins you have written or reviewed yourself.

The plugin API may change before a 1.0 release. See the
[community registry design](plugin-registry.md) for the proposed distribution
and review process. Installation is currently manual.

## Start with a working sign

From the repository root, use [Cookiecutter](https://cookiecutter.readthedocs.io/en/2.6.0/)
to create a separate development data directory. The generator runs a
[local validation hook](../templates/plugin/hooks/pre_gen_project.py).
Choose a unique ID of 2–40 lowercase letters, digits and single hyphens,
starting with a letter. The template uses the file name as the app ID.

```sh
uvx --from cookiecutter==2.6.0 cookiecutter --default-config --no-input templates/plugin app_id=studio-sign
uv run python pixelhub-studio-sign/check.py
uv run pixelhub --data-dir pixelhub-studio-sign apps
uv run pixelhub --data-dir pixelhub-studio-sign render --app studio-sign --out studio.png
```

Open `studio.png`. The sign shows **Hello** in amber under **STUDIO**.
The generated `check.py` loads the plugin through the registry and checks
its default pixels at 128×64, 64×32, 792×272 e-paper and 800×480 colour.
For a mismatch it saves an `.actual.png` beside the script. Review each
changed layout before updating the examples with `check.py --record`.
On Linux see the [text shaping requirements](development.md#backend).

Edit `pixelhub-studio-sign/plugins/studio-sign.py`. The settings schema
controls the form, `state()` supplies dashboard values, and `render()`
draws the matrix and high-resolution layouts. To try the form, start
`uv run pixelhub --data-dir pixelhub-studio-sign run` after building the
[web UI](development.md#requirements). In **Apps**, choose your display,
open **Studio Sign** and edit the message. Choose whether the display
uses shared settings or its own copy.

To install, copy only the reviewed plugin file to the running hub’s
`<data dir>/plugins/` and restart the service. Keep the generated
development database and reference images outside that directory.
Maintainers can run `make plugin-check` to exercise generation, registry
discovery, the four image comparisons and a CLI preview in a temporary
directory.

## The contract

Use `pixelhub.sdk` for the public plugin contract. The worked sunrise
example also reuses a built-in provider from `pixelhub.providers`, whose
implementation can change with PixelHub.

An app subclasses `AppPlugin[ConfigT]` and provides:

| Member | Required | Purpose |
|---|---|---|
| `manifest` | yes | An `AppManifest`: id, name, version and timing (below) |
| `Config` | no | A Pydantic model for the app's settings. The web UI turns its JSON schema into a form (see [Settings](#settings-and-the-web-ui)). Default: `NoConfig` (no settings) |
| `render(canvas, ctx)` | yes | Draw the current state. **Synchronous, no I/O.** Use `ctx.now`, never the system clock, so output is deterministic and testable |
| `async start(ctx: AppContext)` / `async stop()` | no | Acquire resources when the first consumer starts using the app and release them when the last leaves. Subscribe to providers and read credentials in `start(ctx)`. [Data providers](#data-providers-credentials-and-freshness) |
| `async update(ctx: UpdateContext)` | no | Fetch or compute data and keep it on `self`. Runs once after `start(ctx)` and repeats if `manifest.refresh_interval` is set |
| `state()` | no | Return a JSON-serialisable view model for browser dashboards and the management endpoint `GET /api/apps/<id>/state` |
| `async on_action(action_id, ctx: AppContext)` | no | Run a named control from `manifest.actions`. [Actions](#actions-buttons-for-your-app) |
| `on_input(event)` / `next_change(ctx: RenderContext)` | no | Handle device input or report the next expected frame change for e-paper scheduling. [Render profiles and input](#other-displays-render-profiles-and-input) |
| `health()` | no | Return `HealthStatus.ok()`, `.degraded(msg)` or `.failed(msg)` for the app card and the detailed health response for management sessions |

PixelHub validates your settings with `Config` and passes the result to
`__init__(config)`, available as `self.config`. If you override `__init__`,
call `super().__init__(config)`.

A display session, dashboard feed, automation event trigger or action can
keep an app running. Rendering happens on frame boundaries aligned to the
wall clock (every `frame_interval` seconds, so a one-second clock ticks on
the second) or as soon as possible after `ctx.request_render()`. A frame is
sent to displays only if its pixels changed.

### Manifest fields

| Field | Default | Notes |
|---|---|---|
| `id` | required | Lowercase slug, 2–40 characters, e.g. `countdown` or `bus-times`. Must be unique |
| `name` | required | Human-readable name |
| `version` | required | Semantic version, e.g. `0.1.0` |
| `description`, `author` | `""` | Shown in the UI |
| `icon` | `"app"` | Icon name for the web UI (a built-in pictogram: `clock`, `grid`, `app`) |
| `icon_art` | `None` | Your own 7×7 LED pictogram for the web UI: 7 strings of `#` (lit) and `.` |
| `category` | `"other"` | Catalogue section: `utilities`, `weather`, `aviation`, `radio-space`, `transport`, `sport`, `diagnostics`, `other` |
| `attribution`, `attribution_url` | `""`, `None` | Credit a data source requires; shown (linked) with the app in the web UI. Also put it in `state()` |
| `min_width`, `min_height` | `8` | Smallest canvas the app supports; smaller requests are refused |
| `refresh_interval` | `None` | Seconds between `update()` calls; `None` runs it once at start |
| `frame_interval` | `1.0` | Seconds between frames, from `0.02` (50 fps) to `3600` |
| `display_modes` | `("matrix",)` | `matrix` enables pixel rendering. Dashboard widgets can read `state()` from any app without the `dashboard` flag |
| `profiles` | `("matrix",)` | Native layouts. Include `matrix`, plus `eink` or `colour` where implemented |
| `suits` | `()` | Display technologies recommended in the web UI. An empty value uses the technologies covered by the native profiles |
| `required_providers` | `()` | Ids of the data providers the app subscribes to; `ctx.subscribe` refuses others. The web UI lists them for simulation switches and status |
| `actions` | `()` | Up to 16 named controls implemented by `on_action`. [Actions](#actions-buttons-for-your-app) |

### Drawing

`render` receives a `Canvas` of `ctx.width` × `ctx.height` pixels. Integer
coordinates start at (0, 0) in the top left. The canvas clips drawing at its
edges. Colours are `(r, g, b)` tuples of 0–255. Matrix pixel primitives and
bitmap fonts write exact RGB values without anti-aliasing or blending.

| Method | Draws |
|---|---|
| `fill(color)` | The whole canvas |
| `pixel(x, y, color)` | One pixel |
| `hline(x, y, length, color)`, `vline(...)` | A line |
| `rect(x, y, width, height, color, *, filled=False)` | An outlined or filled rectangle |
| `text(x, y, text, font, color, *, align=Align.LEFT, scale=1, spacing=0)` | One line of text; `y` is the top of the line box; returns the advance width |
| `blit(bitmap, x, y, color, scale=1)` | The set bits of a 1-bit `Bitmap` |

Fonts are bundled BDF bitmap fonts loaded with `load_font(name)` (cached after
the first call): `tom-thumb` (3×5), `4x6`, `5x8`, `6x10`, `7x13B`, `9x18B`,
`10x20`. A font has `line_height`, `text_width(text, scale)` and
`ink_box(text, scale)` (the exact bounding box of the lit pixels, for tight
layouts).

For colour settings, annotate a config field as `ColorValue`: users can then
write `"#ffb000"` or a palette name (`amber`, `phosphor`, `ice`, `red`,
`green`, `blue`, `white`, …), and it reaches your code as an RGB tuple.

### System-wide preferences

The owner sets location, time zone, units and 12/24-hour clock in Settings.
`AppContext`, `UpdateContext` and `RenderContext` carry them as
`ctx.preferences` (a frozen `Preferences`).

| Attribute | Type | Notes |
|---|---|---|
| `timezone` | `tzinfo` or `None` | `None` means the host's local zone |
| `hour_format` | `12` or `24` | |
| `units` | `"metric"` or `"imperial"` | |
| `location` | `Location(name, latitude, longitude)` or `None` | `None` until the owner enters coordinates |
| `localize(now)` | method | `now` in the configured zone |

Follow them by default and let your own config override them only where that
makes sense, as the clock does: its `timezone` and `hour_format` fields are
optional and fall back to the preferences. A change of preferences re-renders
every running app at once; `update()` sees it at its next run.

### Settings and the web UI

Each app's page in the UI shows a form generated from `Config`'s JSON schema,
with your field `description`s as help text and Pydantic's validation errors
next to the fields. Use plain types where you can: `str`, `int`/`float`
(with `ge`/`le` bounds), `bool`, `Literal[...]` or an `Enum`, `ColorValue`
for colours and `TimeZoneName` (from `pixelhub.sdk`) for IANA zones; make a
field optional (`X | None = None`) to offer "default". Anything else (lists,
nested models) is edited as JSON. Saved settings take effect immediately: the
running instance is stopped and a new one is created with the new `Config`.

Design apps to adapt to the canvas size they are given, and follow the
[matrix design language](design-language.md) for layout and colour.

## Data, providers, credentials and freshness

Apps that show external data follow one pattern; the SDK does the shared parts.

1. **A provider** (`pixelhub.sdk.Provider`) fetches and validates the data and
   has a deterministic simulated source. Reuse a built-in one (`open-meteo`,
   `aviationweather`, `noaa-swpc`) or write your own; see
   [providers.md](providers.md) and record the source's terms in
   [data-sources.md](data-sources.md).
2. **`start(ctx)`** subscribes: `self._sub = ctx.subscribe(MyProvider(...))`.
   List the provider's `id` in `manifest.required_providers`. Each new snapshot
   re-renders the app. Read location and units from `ctx.preferences` (let your
   config override them), and credentials with `ctx.secret("name")` (never log
   them or put them in `state()`). A change of location or credentials in the
   web UI restarts the app, so `start()` always sees current values.
3. **`stop()`** closes the subscription.
4. **`render()`** reads `self._sub.snapshot` (a `Snapshot` with `value`,
   `fetched_at`, `age(now)`, `is_stale(now)`, `simulated`, or `None` before any
   data) and draws inside the shared frame. Missing values are drawn as `--`;
   nothing is ever made up. No location configured? Show `SET LOCATION` and
   where to set it, as the weather app does, rather than guessing.
5. **`state()`** returns the same data as plain JSON, with `simulated`,
   `fetched_at` and the attribution, for the API and browser dashboards.

| `AppContext` member | Purpose |
|---|---|
| `now`, `preferences` | Time and the owner's location, zone, units, clock format |
| `subscribe(provider, *, render_on_change=True)` | A `DataSubscription[T]`: `.snapshot`, `.status()`, `.key`, `.close()` |
| `subscribe_source(ref, *, render_on_change=True)` | Subscribe to an owner-configured MQTT topic, Home Assistant entity or custom source |
| `watch_topics(topic_filter, on_message=None, *, raw=False, maxsize=256)` | Receive an MQTT stream by callback or async iteration. [MQTT streams](#mqtt-streams-every-message-on-a-topic-filter) |
| `secret(name)` | A stored credential or `None` |
| `is_simulated(provider_id)` | Effective source mode including overrides. Check in `start` before requiring credentials for a demo. |
| `all_simulated` | True when the app declares providers and all are in simulation mode. |
| `request_render()` | Re-render now |
| `emit_event(kind, title, ...)` | Notify automation of an app event. [Raising events](#raising-events) |
| `storage`, `cache` | Persistent JSON state and optional file cache. [Storage](#storage-state-that-survives-restarts) |
| `source` | `start` for startup or `api`, `mqtt` or `input` for an action |

### The shared frame

`draw_frame` implements the [design language](design-language.md) frame once:
header (title left, context right), the 1-px status rule, the dim footer rule
and the footer line. It returns the body `Rect` to draw in.

```python
from pixelhub.sdk import Freshness, draw_data_notice, draw_frame
from pixelhub.sdk.screen import ALERT, CAUTION, GOOD

data = Freshness.of(self._sub, ctx.now)            # or Freshness.combine(a, b)
body = draw_frame(canvas, ctx, title="TRAINS", context="KX", rule=GOOD,
                  footer="NEXT 18:04 PLATFORM 3", data=data)
if draw_data_notice(canvas, body, data):           # "WAITING FOR DATA" / "NO DATA ..."
    return
```

- `rule` is the status colour: `ACCENT` (neutral, default), `GOOD`, `CAUTION`,
  `ALERT` or any RGB with a meaning (the airport app uses flight-category
  colours).
- With `data`, stale data turns the rule grey and replaces the footer with
  `DATA 14M OLD`; simulated data adds a violet `SIM` tag. Below 48 px of
  height the footer is dropped (`frame_layout(w, h).compact`) and these
  markers move into the header; below 24 px there is no frame and a corner
  pixel carries them. Drop secondary rows yourself when `compact`.
- A footer longer than the line scrolls; give the app a `frame_interval`
  around `0.1` if it shows a ticker, else leave footers short.
- Body at 128×64: `Rect(2, 9, 124, 46)`; at 64×32: `Rect(1, 8, 62, 24)`.
- Semantic colours live in `pixelhub.sdk.screen`: `TEXT`, `LABEL` (dim),
  `FAINT`, `BAND`, `ACCENT`, `GOOD`, `CAUTION`, `ALERT`, `STALE`, `SIM`.
- `draw_notice(canvas, body, "SET LOCATION", ["IN THE WEB UI"])` for empty states.

### Widgets (`pixelhub.sdk.widgets`)

| Function | Draws |
|---|---|
| `draw_rows(canvas, rect, [Row(label, value, color)], label_font=, value_font=, row_height=)` | Key/value rows: dim labels, values in one aligned column, `None` as `--` |
| `draw_table(canvas, rect, [Column(width, align)], rows, font=, row_height=, page=, header=)` | A table paged (never scrolled) to fit, alternate faint bands, page dots; returns the page count. Cells are `str`, `Cell(text, color)` or `None` (`--`) |
| `page_index(now, seconds, count)` | Which page to show now (deterministic from `ctx.now`) |
| `draw_progress(canvas, rect, fraction, color)` | A 1–2 px bar |
| `draw_compass(canvas, cx, cy, radius, direction_from, color=)` | Wind arrow (pointing downwind) on a dotted ring; `None` = calm/variable |
| `draw_sparkline(canvas, rect, values, color)` | A thin line; `None` breaks it |
| `draw_bars(canvas, rect, values, colors, hi=)` | Vertical bars (one colour or one per bar) |
| `PixelArt(rows, palette).draw(canvas, x, y, scale=1)` | Multi-colour sprites from text art; `PixelArt.mono(rows, color)` for `#`/`.` art |
| `screen.draw_ticker(canvas, rect, text, font, color, now=ctx.now, speed=15)` | Horizontally scrolling text clipped to `rect` |
| `screen.fit_text(text, font, width)`, `screen.largest_font(text, width, names)` | Text fitting |

### Worked example: a sunrise app on the Open-Meteo provider

A complete plugin using a built-in provider, the frame and a widget. Save as
`plugins/sunrise.py`:

```python
"""Today's sunrise and sunset for the configured location."""

from __future__ import annotations

from typing import Any

from pixelhub.providers.openmeteo import ATTRIBUTION, ATTRIBUTION_URL, Forecast, OpenMeteoForecast
from pixelhub.sdk import (
    AppCategory, AppContext, AppManifest, AppPlugin, Canvas, DataSubscription, Freshness,
    NoConfig, RenderContext, Row, draw_data_notice, draw_frame, draw_notice, load_font,
)
from pixelhub.sdk.screen import CAUTION
from pixelhub.sdk.widgets import draw_rows


class SunriseApp(AppPlugin[NoConfig]):
    manifest = AppManifest(
        id="sunrise", name="Sunrise", version="0.1.0", category=AppCategory.WEATHER,
        min_width=64, min_height=32, required_providers=(OpenMeteoForecast.id,),
        attribution=ATTRIBUTION, attribution_url=ATTRIBUTION_URL,
        icon_art=("...#...", "#..#..#", ".#####.", "##...##", ".#####.", "#######", "......."),
    )

    def __init__(self, config: NoConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[Forecast] | None = None

    async def start(self, ctx: AppContext) -> None:
        loc = ctx.preferences.location
        if loc is not None:
            self._sub = ctx.subscribe(OpenMeteoForecast(loc.latitude, loc.longitude))

    async def stop(self) -> None:
        if self._sub is not None:
            self._sub.close()
            self._sub = None

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        day = snap.value.daily[0] if snap and snap.value.daily else None
        return {
            "sunrise": day.sunrise.isoformat() if day and day.sunrise else None,
            "sunset": day.sunset.isoformat() if day and day.sunset else None,
            "simulated": bool(snap and snap.simulated),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "attribution": ATTRIBUTION,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if self._sub is None:
            body = draw_frame(canvas, ctx, title="SUN", rule=CAUTION)
            draw_notice(canvas, body, "SET LOCATION", ["IN THE WEB UI"])
            return
        data = Freshness.of(self._sub, ctx.now)
        body = draw_frame(canvas, ctx, title="SUN", context="TODAY", data=data)
        snap = self._sub.snapshot
        if snap is None:
            draw_data_notice(canvas, body, data)
            return
        day = snap.value.daily[0] if snap.value.daily else None
        local = ctx.preferences.localize
        def hhmm(at): return local(at).strftime("%H:%M") if at else None  # noqa: E704
        font = load_font("5x8")
        draw_rows(canvas, body.inset(1, 1), [
            Row("RISE", hhmm(day.sunrise if day else None), CAUTION),
            Row("SET", hhmm(day.sunset if day else None)),
        ], label_font=load_font("4x6"), value_font=font, row_height=10)


PLUGIN = SunriseApp
```

Test it with `pixelhub.sdk.testing.AppTester` and recorded data (below). After
saving a location in Settings, run
`pixelhub render --app sunrise --simulate --out sun.png` with the same data
directory to see it with simulated data.

## Example: a countdown

This complete plugin shows the number of days until a date. Save it as
`countdown.py` in the `plugins` folder of the data directory, for example
`~/.local/share/pixelhub/plugins/countdown.py` on Linux:

```python
"""Countdown: days left until a date. An example PixelHub plugin."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.sdk import (
    Align,
    AppManifest,
    AppPlugin,
    Canvas,
    ColorValue,
    Preferences,
    RenderContext,
    UpdateContext,
    load_font,
)
from pixelhub.sdk.screen import fit_text


class CountdownConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="NEW YEAR", min_length=1, max_length=20)
    target: date = date(2027, 1, 1)
    color: ColorValue = (120, 200, 255)


class CountdownApp(AppPlugin[CountdownConfig]):
    manifest = AppManifest(
        id="days-left",  # the built-in countdown app already uses "countdown"
        name="Countdown",
        description="Days left until a date.",
        version="0.1.0",
        author="You",
        min_width=64,
        min_height=32,
        refresh_interval=60.0,  # update() once a minute
        frame_interval=60.0,  # the picture changes at most once a minute
    )
    Config = CountdownConfig

    def __init__(self, config: CountdownConfig) -> None:
        super().__init__(config)
        self._days: int | None = None

    def _days_left(self, now: datetime, preferences: Preferences) -> int:
        today = preferences.localize(now).date()  # the owner's time zone
        return max(0, (self.config.target - today).days)

    async def update(self, ctx: UpdateContext) -> None:
        # Fetch or compute data here. This example needs no I/O.
        self._days = self._days_left(ctx.now, ctx.preferences)

    def state(self) -> dict[str, Any]:
        return {
            "label": self.config.label,
            "target": self.config.target.isoformat(),
            "days": self._days,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        # Synchronous, no I/O; use ctx.now, never the system clock.
        days = self._days_left(ctx.now, ctx.preferences)
        large = canvas.width >= 128 and canvas.height >= 48
        label_font = load_font("6x10" if large else "4x6")
        number_font = load_font("10x20" if large else "7x13B")
        color = self.config.color
        dim = (color[0] // 2, color[1] // 2, color[2] // 2)

        unit = "DAY" if days == 1 else "DAYS"
        label = fit_text(self.config.label, label_font, canvas.width)
        rows = [(label, label_font, dim), (str(days), number_font, color)]
        if large:
            rows.append((unit, label_font, dim))
        gap = 2
        height = sum(font.line_height for _, font, _ in rows) + gap * (len(rows) - 1)
        y = (canvas.height - height) // 2
        for text, font, ink in rows:
            canvas.text(canvas.width // 2, y, text, font, ink, align=Align.CENTER)
            y += font.line_height + gap


PLUGIN = CountdownApp
```

Points to note:

- `PLUGIN = CountdownApp` at module level is how PixelHub finds the class.
- `render()` computes from `ctx.now` instead of relying on `update()` having
  run, so the frame is correct even for one-off renders. The date is taken in
  the owner's time zone (`ctx.preferences.localize`).
- It uses two rows at its 64×32 minimum and adds a unit label when the
  canvas has room for larger fonts.

## Raising events

An app that notices something worth interrupting the display for (an aircraft
overhead, a safety car, a service down) raises an event through the
`AppContext` it got in `start()`; keep the context and call it from `update`
or a subscription callback:

```python
ctx.emit_event(
    "aircraft.overhead",          # kind: a lower-case slug (dots, dashes, underscores)
    "BAW123 overhead",            # title, up to 48 characters: the alert screen shows it large
    detail="A320 3,200 FT 4 KM N", # optional footer line, up to 96 characters
    priority="high",              # low, normal, high, critical, or 0-100
    hold_s=60,                    # optional: how long it stays relevant
    dedupe_key="aircraft:4ca1d3", # optional: repeats extend one interruption
)
```

The event's source is your app's id. The owner's event triggers choose which
events interrupt, for how long, how often, and whether your app or the alert
screen is shown. An app remains active in the background while a trigger
listens to it. Invalid event fields raise `pydantic.ValidationError`.
[Automation](automation.md)

## Actions: buttons for your app

Controls such as *Start*, *Pause* or *Next phase* are **actions**. Declare them in
the manifest and implement `on_action`:

```python
from pixelhub.sdk import ActionError, AppAction

manifest = AppManifest(
    ...,
    actions=(
        AppAction(id="start", label="Start", icon="play", when="can_start", input="select"),
        AppAction(id="pause", label="Pause", icon="pause", when="can_pause", input="select"),
        AppAction(id="reset", label="Reset", icon="reset", when="can_reset"),
    ),
)

async def on_action(self, action_id: str, ctx: AppContext) -> None:
    if action_id == "start":
        self.running_since = ctx.now
        ctx.storage.set("running_since", ctx.now.isoformat())
    elif ...:
        ...
    else:
        raise ActionError(f"unknown action {action_id}")

def state(self) -> dict[str, Any]:
    return {"can_start": self.running_since is None, "can_pause": ..., "can_reset": ...}
```

- `id` is a slug, `label` the button text (up to 24 characters), `icon` an
  optional hint for the UI (`play`, `pause`, `stop`, `reset`, `next`, `plus`,
  `minus`; unknown names show no icon). At most 16 actions.
- `when` names a key of your `state()`: the action is offered (and accepted)
  only while that value is truthy. Without `when` it is always offered.
- `input` binds a display input (`select`, `next`, `previous`, `back`, `home`,
  `refresh`): when a touch screen or button sends it and `on_input` returns
  False, the first *available* action bound to it runs. So one `select` can be
  Start or Pause depending on the state, and most apps need no `on_input`.

Where they appear: buttons on the app's page and on the Overview while the app
is on the main display, `POST /api/apps/{id}/actions/{action}`
([api.md](api.md#apps)), the MQTT `set/action` command
([mqtt.md](mqtt.md#commands-off-by-default)) and display input. PixelHub checks
that the action exists and is offered, starts your app for the duration if no
display shows it (so `on_action` always runs after `start`), runs actions one
at a time, renders again afterwards and records an `app.action` event.
Actions are rate limited per app (10 at once, then 2 per second). `ctx` is a
fresh `AppContext`: `ctx.source` says where it came from (`api`, `mqtt`,
`input`), and subscriptions made with it last until the app stops. Raise
`ActionError("message")` to refuse; the API answers `409` with the message.

Use `ctx.storage` for action state, such as a running timer's timestamp.
Storage carries over when a settings save replaces your app instance.
`AppTester.action("start")` runs an action in tests the way PixelHub does.

Removing a settings field later? Old stored configs still contain it, and
configs use `extra="forbid"`; drop the old names before validation so they
keep loading:

```python
@model_validator(mode="before")
@classmethod
def _legacy(cls, data: Any) -> Any:
    return drop_fields(data, "command")   # from pixelhub.sdk
```

## Push keys: reading what people push

`ctx.subscribe_source(CustomSourceRef(source="build"))` on a push key
(list `"push"` in `required_providers`) gives its latest document;
`pixelhub.sdk.push.read_push(snapshot.value, ctx.now)` turns it into a
`PushReading` (`value`, `text`, `title`, `unit`, `level`, `progress`, `items`,
`icon`, `data`, `received_at`, `expires_at`, `expired`). Draw an `expired`
reading as `--`. The `data` object is free-form JSON (12 KB) for apps that
define their own shape; validate it with your own Pydantic model. See
[custom-sources.md](custom-sources.md#push-keys-the-easiest-way-to-put-something-on-a-display).

## MQTT streams: every message on a topic filter

List `"mqtt"` in `manifest.required_providers` for both subscription types.
`subscribe_source` gives the newest value of one exact topic. `watch_topics`
delivers every matching message on a filter, such as gateway packets on
`msh/EU_868/2/json/#`.

```python
from pixelhub.sdk import AppContext, TopicMessage
from pixelhub.sdk.sources import MqttRef

async def start(self, ctx: AppContext) -> None:
    self.temperature = ctx.subscribe_source(MqttRef(topic="sensors/kitchen/temperature"))
    self.watch = ctx.watch_topics("sensors/+/motion", self.on_message)

def on_message(self, message: TopicMessage) -> None:
    ...  # message.topic, message.value (JSON or text), message.received_at
```

- `+` and `#` work as in MQTT. Every app watching the same filter shares one
  broker subscription on PixelHub's connection (Settings → MQTT). Callbacks
  run synchronously on the event loop. Call `ctx.request_render()` when a
  message changes what the app should show.
- Without a callback, `ctx.watch_topics(filter, maxsize=256)` queues messages
  for `async for message in watch:`; when the queue is full the oldest is
  dropped (`watch.dropped` counts them).
- `raw=True` adds `message.payload`, the bytes as received, for binary
  protocols; `value` is always the payload decoded as JSON, else UTF-8 text.
  Payloads over 64 KiB are dropped by the client.
- Watches close by themselves when your app stops (`watch.close()` sooner).
- While the `mqtt` provider is simulated (Settings → Data sources) nothing is
  delivered and `ctx.topic_link().simulated` is true; offer simulated data the
  usual way, through your own provider's `simulated()`.
- `ctx.topic_link()` is the connection itself (`connected`, `last_error`,
  `await changed()`, `watch(...)`), for providers that run their own listen
  loop (see `pixelhub/providers/mqtt_stream.py`). Where PixelHub has no MQTT
  client (`AppTester`, `pixelhub render`) both raise `RuntimeError`.

## Storage: state that survives restarts

`ctx.storage` (an `AppStorage`, in every `AppContext`) is a small key/value
store for your app's own state: a timer's anchor, a replay position, the last
data fetched so the app works offline after a restart.

```python
async def start(self, ctx: AppContext) -> None:
    self.storage = ctx.storage
    self.best = ctx.storage.get("best", 0)       # JSON values; a default if absent

async def update(self, ctx: UpdateContext) -> None:
    if self.score > self.best:
        self.best = self.score
        self.storage.set("best", self.best)       # in memory now, on disk soon
```

- Values are JSON (`dict`, `list`, `str`, numbers, `bool`, `None`), copied in
  and out. Keys: letters, digits, `.`, `_`, `:`, `-`, up to 64 characters.
  Limits: 16 KiB per value, 256 KiB and 200 keys per app; going over raises
  `StorageError` and changes nothing.
- Reads and writes are in memory. PixelHub writes changes to its database in
  **one batch a minute after the first change**, when the app stops and when
  PixelHub shuts down, so calling `set` every second costs the SD card one
  write a minute. `await ctx.storage.flush()` writes at once, for something
  that must not be lost to a power cut.
- The same storage object serves every instance of your app, so settings
  changes keep it. Settings backups omit app storage. A restore on another
  machine starts the app with fresh storage.
- `ctx.cache` is a directory for larger files (`<data dir>/cache/<app id>`,
  owner-only): `cache.write(name, data)` (atomic), `cache.read(name)`,
  `cache.age(name)` in seconds, `cache.delete(name)`. Names are plain file
  names (letters, digits, `.`, `_`, `-`). It holds at most 32 MiB; writing past
  that removes the oldest files first, so treat it as a cache. It is `None`
  where PixelHub runs without a data directory. It is not in backups either.

## Dashboards: your state in a browser

Browser dashboards ([dashboards.md](dashboards.md)) show `state()` with web
widgets; any app works at once through the App screen widget, and the Value
widget can show any number or word from your state by its path. Keep `state()`
JSON-serialisable and under 256 KiB; keys that look secret (`token`,
`password`, `api_key`…) are always removed. Mark personal top-level keys so
public dashboards leave them out:

```python
class DiaryApp(AppPlugin[DiaryConfig]):
    sensitive_state: ClassVar[tuple[str, ...]] = ("entries",)
```

Call `ctx.request_render()` when your data changes: dashboards pick the new state
up at once instead of at their next 2-second check.

## Other displays: render profiles and input

Besides the LED matrix, PixelHub drives e-paper and colour screens.
`RenderContext.profile` identifies the layout the server chose. Every app
declares `matrix` in `manifest.profiles`. Add `eink` or `colour` for native
layouts on those displays. For a profile you omit, the engine renders the
matrix layout and scales it. [Devices](devices.md)

Branch on `ctx.profile` to draw a native layout.

```python
manifest = AppManifest(..., profiles=(RenderProfile.MATRIX, RenderProfile.EINK),
                       suits=("led_matrix", "eink"))

def render(self, canvas: Canvas, ctx: RenderContext) -> None:
    if ctx.profile is RenderProfile.EINK:
        canvas.fill((255, 255, 255))   # black ink on white; changes at most once a minute
        canvas.scaled_text(20, 120, "21:47", 96, (0, 0, 0), weight="semibold", crisp=True)
        return
    ...  # the matrix layout
```

`Canvas.scaled_text` (IBM Plex Sans) is for these profiles only; matrix
layouts keep bitmap fonts. `ctx.capabilities` describes the display the
session was started for. Displays using the same app instance, size, profile and
announcement scope share a render session; custom per-display app settings create
a private instance.
Two optional hooks: `next_change(ctx)` returns when your frame will next
change (sleeping e-paper wakes then; the clock returns the next minute), and
`on_input(event)` receives named actions (`next`, `previous`, `select`,
`back`, `home`, `refresh`; taps carry upright `x`/`y`) from touch screens and
buttons; return True to re-render (unhandled input runs a bound action, see
[Actions](#actions-buttons-for-your-app)). See `pixelhub/apps/clock.py` and
`clock_hires.py` for a complete example.

### High-resolution helpers

Native layouts should not re-implement the basics. The SDK has a style system
for both looks ([design language](design-language.md#high-resolution-design-language)):

```python
from pixelhub.sdk.hires import Metrics, draw_text, style_for
from pixelhub.sdk.page import draw_page, draw_page_data_notice, next_minute
from pixelhub.sdk.panels import stack, value_tile

def render(self, canvas: Canvas, ctx: RenderContext) -> None:
    if ctx.profile is RenderProfile.MATRIX:
        ...  # the LED layout
        return
    style = style_for(ctx)                 # paper or the colour instrument panel
    data = Freshness.of(self._sub, ctx.now)
    body = draw_page(canvas, ctx, style, title="Garden", context="Sensors",
                     footer="Local sensors", data=data, updated=fetched_at)
    if draw_page_data_notice(canvas, style, body, data):
        return
    m = Metrics.of(canvas.width, canvas.height)   # type scale and spacing for this size
    left, right = stack(body, [1.0, 1.0], gap=m.gap, vertical=m.tall)
    value_tile(canvas, style, left, "Soil", "41", unit="%")
    value_tile(canvas, style, right, "Air", "18.5", unit="°C")

def next_change(self, ctx: RenderContext) -> datetime | None:
    return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None
```

| Module | Main helpers |
|---|---|
| `sdk.hires` | `Style.paper()`/`Style.colour()`/`style_for(ctx)`, `style.tone(...)`, `style.signal(rgb)`; `Metrics.of(w, h)` (`em`, `margin`, `gap`, `title`, `label`, `small`, `tall`, `wide`, `label_for(style)`); `draw_text(canvas, style, x, y, text, size=, color=, weight=, align=, tracking=)` (``y`` is the baseline), `draw_label`, `draw_fitted(..., width=, size=, min_size=)` (shrink, then ellipsis), `fit_size`, `ellipsize`, `wrap`, `cap` |
| `sdk.page` | `draw_page`, `draw_page_notice`, `draw_page_data_notice`, `section_label`, `chip`, `clock_text`, `updated_text`, `next_minute`, `next_boundary`, `quantise`, `burn_in_offset`, `apply_burn_in_shift` |
| `sdk.panels` | `stack(rect, [px or share, ...], gap=, vertical=)`, `grid`, `panel`, `value_tile`, `table(canvas, style, rect, [HCol(...)], rows, size=)` with `HCell(text, emphasis)`, `big_number` |
| `sdk.charts` | `line_chart`, `bar_chart`, `gauge(..., fraction=)`, `compass_rose`, `Polar.fit(rect)` + `polar_grid`, `Scale` |
| `sdk.vector` | `Pen(canvas, style, rect)`: anti-aliased on colour (4x supersampled), 1-bit on paper: `line`, `dashed`, `polygon`, `circle`, `arc`, `rect`, `shaded` (gradient fill); `Pattern` fills; `polar`, `mix`, `vertical_gradient` |
| `sdk.icons` | `draw_icon(canvas, style, IconName.RAIN, x, y, size=)`, `moon_outline` |
| `sdk.labels` | `place_labels(requests, bounds, gap=, obstacles=)`: greedy, deterministic, no overlaps |
| `sdk.flaps` | `draw_flaps(canvas, style, rect, text, cells=, board=, key=, now=)`: returns True while flipping (call `ctx.request_render()`) |
| `sdk.mapping` | Projections: `EquirectView(lon0, lat_ts, lat_c, scale, cx, cy)` (`xy`, `latlon`) and `AzimuthalView(lat0, lon0, scale_px_per_km, cx, cy)` (azimuthal equidistant: true distance and direction from the centre); `fit_equirect(points, rect, pad=, min_span=)`, `fit_azimuthal(points, rect, pad=, centre=)`; `great_circle(a, b, n)`, `central_angle`, `wrap`, `unwrap(points, reference)` (continuous longitudes across the antimeridian), `split_antimeridian(points)`, `clip_polygon(points, box)` (Sutherland-Hodgman). Pure maths, no drawing |
| `sdk.maplayer` | `draw_basemap(canvas, style, rect, view, scale="110m"\|"50m", look=)`: sea, land fill (dotted on paper), coastlines, lakes, islands and borders from the bundled Natural Earth vectors, cached per view and size; `draw_places(canvas, style, rect, view, size=, limit=, obstacles=)` places city names with `place_labels` and returns their boxes; `map_look(style)` |
| `sdk.basemap` | `basemap(scale)`: the decoded bundle (`land`, `coast`, `borders` rings as (lon, lat); `places` with name and rank). Rebuilt with `scripts/build_basemap.py` |
| `world_map` (matrix only) | The coarse land bitmap used by the 128x64 satellites map |

`AppTester.render(w, h, profile=RenderProfile.EINK)` renders a native layout in
tests, and `AppTester.render_context(...)` gives the context for `next_change`.

## Loading a plugin

Put the file (or package) in `<data dir>/plugins/` and restart PixelHub;
plugins are discovered at start-up. It appears under Applications in the web
UI, enabled, with a settings form built from `CountdownConfig`. Set the label,
date and colour there; the preview beside the form shows the result.

Check that it loaded, and render a frame without starting the server:

```console
$ uv run pixelhub apps
clock            1.0.0    enabled   Clock  [builtin]
testpattern      1.0.0    enabled   Test pattern  [builtin]
days-left        0.1.0    enabled   Countdown  [/home/you/.local/share/pixelhub/plugins/countdown.py]

$ uv run pixelhub render --app days-left --at 2026-11-28T09:41:00Z --out countdown.png
wrote countdown.png (128x64, days-left)
```

`render` uses the settings saved in the UI. With the defaults this shows
`NEW YEAR`, `34` and `DAYS`. Try `--width 64 --height 32` for the compact
layout. With the service running, choose **Show now** on the app's page, add
it to the rotation playlist, or open `/display/days-left` to preview it.

### Discovery rules

Each entry in a plugin directory is loaded if it is a `.py` file, or a package
(a directory with `__init__.py`; use this for plugins with several modules).
Names starting with `_` or `.` are ignored. Entries load in alphabetical
order.

### When something is wrong

- **A plugin that fails to import**, lacks `PLUGIN`, is not a valid
  `AppPlugin`, or reuses an existing app id is skipped. The service still
  starts; the problem is logged, listed by `pixelhub apps` (`problem …`), and
  shown in the UI under Settings → diagnostics.
- **Settings that no longer validate** (say, after you change `Config`) do
  not stop PixelHub: the app starts with its defaults and the problem is
  reported in the UI (Settings → diagnostics) until you save new settings.
  Invalid input in the form is rejected field by field and never stored.
- **An exception in `render()`** is caught: the display shows an error card,
  the app's health becomes `degraded` with the error, an `app.error` event is
  raised, and other apps keep running. The app's page shows its recent log
  lines, including anything you log with `logging.getLogger(__name__)`.
  `pixelhub render` writes the error card and exits with status 1.

## Testing your app

`pixelhub.sdk.testing.AppTester` runs the lifecycle with fixed time and fixed
provider data, no server or network:

```python
from datetime import UTC, datetime, timedelta

from pixelhub.sdk import Location, Preferences
from pixelhub.sdk.testing import AppTester, snapshot

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

async def test_sunrise_renders() -> None:
    forecast = ...  # e.g. parse_forecast_json(recorded_response) or SimulatedForecast(...).sample(NOW)
    tester = AppTester(
        SunriseApp(NoConfig()), now=NOW,
        preferences=Preferences(location=Location("London", 51.5, -0.1)),
        data={"open-meteo": snapshot(forecast, NOW - timedelta(minutes=5))},
    )
    await tester.start()                      # start(ctx) + one update()
    canvas = tester.render(128, 64)           # or render(64, 32, now=...)
    assert canvas.image.getbbox() is not None
```

`data` maps provider ids to a value (a fresh live snapshot), a `Snapshot`
(control age and `simulated=True`), `None` (waiting) or an exception (failed
fetch). `tester.subscriptions[id]` shows what the app subscribed to, and
whether it closed it.

Render at a fixed time and compare pixels. The quickest check is
`pixelhub render --at …`. For apps without data, construct the app and a
canvas directly:

```python
from datetime import UTC, date, datetime

from pixelhub.sdk import Canvas, RenderContext

from countdown import CountdownApp, CountdownConfig


def test_shows_days_left() -> None:
    app = CountdownApp(CountdownConfig(target=date(2026, 12, 25)))
    now = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    canvas = Canvas(128, 64)
    # now, width, height, brightness, request_render callback
    app.render(canvas, RenderContext(now, 128, 64, 100, lambda: None))
    assert canvas.image.getbbox() is not None  # something was drawn
    assert canvas.get_pixel(0, 0) == (0, 0, 0)
```

PixelHub's own tests compare renders with reference PNGs (see
[development.md](development.md#tests)); the same approach works for plugins.
