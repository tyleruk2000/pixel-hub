# Writing plugins

An app is a Python class that draws to a small RGB canvas. PixelHub ships two
built-in apps (`clock` and `testpattern`, in `src/pixelhub/apps/`) and loads
more from local plugin directories you configure.

> **Plugins are trusted code.** A plugin is ordinary Python, imported into the
> PixelHub process with the same privileges as the service: it can read and
> write files, open network connections and run programs. It is **not**
> sandboxed. Only install plugins you have written or reviewed yourself.

This guide describes the SDK as shipped in Phase 1. The plugin API is new and
may change before a 1.0 release (Phase 2 adds system-wide preferences such as
time zone and location to the contexts); this guide will be updated with it.

## The contract

Import from `pixelhub.sdk` only. Other PixelHub modules are internal.

An app subclasses `AppPlugin[ConfigT]` and provides:

| Member | Required | Purpose |
|---|---|---|
| `manifest` | yes | An `AppManifest`: id, name, version and timing (below) |
| `Config` | no | A Pydantic model for the app's settings. Its JSON schema is published at `GET /api/apps`. Default: `NoConfig` (no settings) |
| `render(canvas, ctx)` | yes | Draw the current state. **Synchronous, no I/O.** Use `ctx.now`, never the system clock, so output is deterministic and testable |
| `async update(ctx)` | no | Fetch or compute data and keep it on `self`. Runs once after `start()`, then every `manifest.refresh_interval` seconds |
| `state()` | no | A JSON-serialisable view model, served at `GET /api/apps/<id>/state` (and later used by the native dashboard) |
| `async start()` / `async stop()` | no | Acquire and release resources when the app gains its first viewer and loses its last |
| `health()` | no | Return `HealthStatus.ok()`, `.degraded(msg)` or `.failed(msg)`; shown in `GET /api/health` |

PixelHub validates your settings with `Config` and passes the result to
`__init__(config)`, available as `self.config`. If you override `__init__`,
call `super().__init__(config)`.

An app runs only while something displays it. Rendering happens on frame
boundaries aligned to the wall clock (every `frame_interval` seconds, so a
one-second clock ticks exactly on the second) or as soon as possible after
`ctx.request_render()`. A frame is sent to displays only if its pixels
changed.

### Manifest fields

| Field | Default | Notes |
|---|---|---|
| `id` | required | Lowercase slug, 2–40 characters, e.g. `countdown` or `bus-times`. Must be unique |
| `name` | required | Human-readable name |
| `version` | required | Semantic version, e.g. `0.1.0` |
| `description`, `author` | `""` | Shown in the UI |
| `icon` | `"app"` | Icon name for the web UI |
| `min_width`, `min_height` | `8` | Smallest canvas the app supports; smaller requests are refused |
| `refresh_interval` | `None` | Seconds between `update()` calls; `None` runs it once at start |
| `frame_interval` | `1.0` | Seconds between frames, from `0.02` (50 fps) to `3600` |
| `display_modes` | `("matrix",)` | `matrix` renders pixels; `dashboard` is reserved for Phase 5 |
| `required_providers` | `()` | Data providers arrive in Phase 4; a plugin that requires one is rejected today |

### Drawing

`render` receives a `Canvas` of `ctx.width` × `ctx.height` pixels. Coordinates
are integers with (0, 0) at the top left; drawing outside the canvas is
clipped. There is no anti-aliasing or blending, so the same code produces the
same pixels on every machine and on the LED panel. Colours are `(r, g, b)`
tuples of 0–255.

| Method | Draws |
|---|---|
| `fill(color)` | The whole canvas |
| `pixel(x, y, color)` | One pixel |
| `hline(x, y, length, color)`, `vline(...)` | A line |
| `rect(x, y, width, height, color, filled=False)` | An outlined or filled rectangle |
| `text(x, y, text, font, color, align=Align.LEFT, scale=1, spacing=0)` | One line of text; `y` is the top of the line box; returns the advance width |
| `blit(bitmap, x, y, color, scale=1)` | The set bits of a 1-bit `Bitmap` |

Fonts are bundled BDF bitmap fonts loaded with `load_font(name)` (cached after
the first call): `tom-thumb` (3×5), `4x6`, `5x8`, `6x10`, `7x13B`, `9x18B`,
`10x20`. A font has `line_height`, `text_width(text, scale)` and
`ink_box(text, scale)` (the exact bounding box of the lit pixels, for tight
layouts).

For colour settings, annotate a config field as `ColorValue`: users can then
write `"#ffb000"` or a palette name (`amber`, `phosphor`, `ice`, `red`,
`green`, `blue`, `white`, …), and it reaches your code as an RGB tuple.

Design apps to adapt to the canvas size they are given, and follow the
[matrix design language](design-language.md) for layout and colour.

## Example: a countdown

This complete plugin shows the number of days until a date. Save it as
`countdown.py` in a directory of your choice, for example
`~/pixelhub-plugins/countdown.py`:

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
    RenderContext,
    UpdateContext,
    load_font,
)


class CountdownConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="NEW YEAR", min_length=1, max_length=20)
    target: date = date(2027, 1, 1)
    color: ColorValue = (120, 200, 255)


class CountdownApp(AppPlugin[CountdownConfig]):
    manifest = AppManifest(
        id="countdown",
        name="Countdown",
        description="Days left until a date.",
        version="0.1.0",
        author="You",
        min_width=32,
        min_height=16,
        refresh_interval=60.0,  # update() once a minute
        frame_interval=60.0,  # the picture changes at most once a minute
    )
    Config = CountdownConfig

    def __init__(self, config: CountdownConfig) -> None:
        super().__init__(config)
        self._days: int | None = None

    def _days_left(self, now: datetime) -> int:
        return max(0, (self.config.target - now.astimezone().date()).days)

    async def update(self, ctx: UpdateContext) -> None:
        # Fetch or compute data here. This example needs no I/O.
        self._days = self._days_left(ctx.now)

    def state(self) -> dict[str, Any]:
        return {
            "label": self.config.label,
            "target": self.config.target.isoformat(),
            "days": self._days,
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        # Synchronous, no I/O; use ctx.now, never the system clock.
        days = self._days_left(ctx.now)
        large = canvas.height >= 48  # room for three rows of text
        label_font = load_font("6x10" if large else "4x6")
        number_font = load_font("10x20" if large else "7x13B")
        color = self.config.color
        dim = (color[0] // 2, color[1] // 2, color[2] // 2)

        unit = "DAY" if days == 1 else "DAYS"
        rows = [(self.config.label, label_font, dim), (str(days), number_font, color)]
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
  the host's local time zone (`now.astimezone()`).
- It chooses fonts by canvas height, so it works from 32×16 up.

## Loading a plugin

List plugin directories in your config file under `plugin_dirs`, and give the
app's settings a table named after its id:

```toml
# pixelhub.toml
plugin_dirs = ["/home/you/pixelhub-plugins"]

[apps.countdown]
label = "LAUNCH"
target = "2026-12-25"
color = "amber"
```

Relative paths are resolved from the directory you start PixelHub in. Settings
can also come from the environment, e.g.
`PIXELHUB_APPS__COUNTDOWN__LABEL=LAUNCH`.

Check that it loaded, and render a frame without starting the server:

```console
$ uv run pixelhub apps
clock            1.0.0    Clock (default)  [builtin]
testpattern      1.0.0    Test pattern  [builtin]
countdown        0.1.0    Countdown  [/home/you/pixelhub-plugins/countdown.py]

$ uv run pixelhub render --app countdown --at 2026-11-28T09:41:00Z --out countdown.png
wrote countdown.png (128x64, countdown)
```

With the settings above this shows `LAUNCH`, `27` and `DAYS`. Try
`--width 64 --height 32` for the compact layout. With the service running,
open `/display/countdown` to see it live, or set `default_app = "countdown"`
to make it the main display.

### Discovery rules

Each entry in a plugin directory is loaded if it is a `.py` file, or a package
(a directory with `__init__.py`; use this for plugins with several modules).
Names starting with `_` or `.` are ignored. Entries load in alphabetical
order.

### When something is wrong

- **A plugin that fails to import**, lacks `PLUGIN`, is not a valid
  `AppPlugin`, or reuses an existing app id is skipped. The service still
  starts; the problem is logged, listed by `pixelhub apps` (`skipped …`), and
  reported under `problems` in `GET /api/health`.
- **Invalid settings** for any app stop PixelHub at start-up with a message
  naming the field, for example
  `invalid config for app 'countdown': target: Input should be a valid date …`.
- **An exception in `render()`** is caught: the display shows an error card,
  the app's health becomes `degraded` with the error, and other apps keep
  running. `pixelhub render` writes the error card and exits with status 1.

## Testing your app

Render at a fixed time and compare pixels. The quickest check is
`pixelhub render --at …`. In pytest, construct the app and a canvas directly:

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
