# Browser dashboards

A dashboard shows several apps together on a monitor, tablet or phone. Use
**Apps** to place an app's own display on the grid. Use **Add widget** for
individual readings, clocks, charts and other components.

| Route | What it shows |
|---|---|
| `/display/dashboard` | The default dashboard (the first one in the list) |
| `/display/dashboard/db_…` | One dashboard layout |
| `/display/dashboard/br_…` | A named browser screen that follows its assigned layout |
| `/devices#add-browser` | Create and manage named browser screens |
| `/dashboards` | The list: templates, import, export, duplicate, delete, make default |
| `/dashboards/<id>` | The designer |

Query options on the display routes: `token=<display link>`, `kiosk=1` (no
header, keeps the screen awake with the Screen Wake Lock API where the browser
has it), `page=<n>` (start page), `theme=instrument|oled|paper|amber` (this
screen only). Keys: ← → or Page Up/Down change page, `F` toggles full screen;
swipe on touch screens.

![Published Home dashboard with the five-day forecast expanded across the bottom row and simulated weather](images/dashboard-home.png)

## Add an app to a dashboard

1. Open **Dashboards** and choose a template or edit an existing dashboard.
   If you have a named browser screen, select it in **Overview** and choose
   **Add apps to layout** to start on its assigned page.
2. Choose **Apps** beside **Add widget**. On a phone, scroll below the canvas.
   Search by name or filter by category. You can also find apps in the
   **Add widget** search.
3. Tap an app to place it in the first free space or drag it onto the grid.
   The preview uses the app's shared settings. Enable disabled apps under
   **Applications** on the main display first.
4. Select the tile to change **App** or switch **Look** to **LED matrix**.
   Drag the corner to resize, or enter the width and height in **Widget**.
5. Choose **Publish** to update every browser screen using this dashboard.
   Changes stay in your draft until you publish.

![Tidevale beside a clock with the dashboard Apps tab filtered to Transport](images/dashboard-apps.png)

To rotate apps in one tile, add a **Smart stack** under **Add widget**. Choose
an app under **App screens** in **Child widget type**, then **Add child
widget**. Repeat for each app and set **Seconds per widget**.

## Set up several screens

1. In **Dashboards**, create and publish a layout. Duplicate a layout before
   changing it if those changes should only appear on one screen.
2. In **Devices**, choose **Add browser screen**. Name the screen, add an optional
   group, choose a dashboard and select a start page. Save with **Create screen**.
3. Use **Open screen** to view it. Bookmark the resulting `br_` address on the
   tablet or monitor. Its address stays the same when you reassign it in Devices.
4. Select the screen in the header to preview the layout and see how pages
   rotate. The preview runs locally. It cannot tell whether another browser is
   connected, or whether someone there has moved to another page.

To apply one layout to a room, give its browser screens the same group name.
In **Devices → Browser screens**, choose **Assign group**, then select the group,
published dashboard and start page. Review the list, which includes members hidden
by search. Only changed assignments are updated. Each screen saves separately.
If another session changed a screen, PixelHub reports the skipped screen by name.
Other successful changes remain in place. Review the current list before retrying.
Choose **Layout** beside a screen to edit its dashboard. The designer’s **Screen
links** panel takes you back to that screen’s assignment.

You can save up to 32 browser screens. Each screen follows its own assignment.
Layout edits, timing and app state are shared. A named start page survives page
reordering. If the page is removed, the screen starts on the first page.
Reassign or remove all linked browser screens before deleting a layout.
Removing a screen stops its address and leaves the dashboard intact.

A screen address confers no access. A private layout still needs an authorised
session or a display link for that layout. To use a display link on a wall
screen, open **Screen links** in the designer, select the named screen under
**Destination** and create a link. Copy the address while it is shown. Keep
the token private. A link for one layout cannot grant access
to a different private layout after reassignment. Screen names, groups and
assignments are backed up, without tokens. When restoring an older backup,
screens keep their assignments where the restored layouts still exist.

## Choose a starting layout

Open **Dashboards** and select a template. For more layouts or a file from
another user, open the [layout marketplace](marketplace.md). Each illustration follows the first
page’s widget positions and theme. The symbols are diagrams. Open the screen
to see its readings. **Blank** starts with one clock.

![Dashboard templates for Home, Aviation, Radio shack, Race day, Morning and a blank page](images/dashboard-templates.png)

## Model

A dashboard has a name, a theme, an appearance (accent, density), display
options (header, page rotation and dwell, screen care), an access mode and up to
12 pages. A page is a **12-column grid**, `rows` tall (2–24, default 8), that
fills the screen in landscape. Upright (a screen clearly taller than wide) the
page uses **6 columns** and scrolls:

- **Automatic** (default): widgets are packed in landscape reading order, none
  above the one before it. Wide widgets (5+ columns) become full width, middling
  ones half width (full width on phones, below 600 px), small ones keep their
  width; heights keep each widget's shape.
- **My own arrangement**: moving or resizing a widget while editing upright
  copies the automatic layout into per-widget portrait places, which the owner
  then edits. Widgets added later are placed below. "Back to automatic" drops it.

A widget is `{id, type, app, title, options, landscape, portrait, appearance}`.
`type` names a catalogue entry (below), `app` the app whose state it reads
(`@system` is PixelHub's own CPU, memory, disk and uptime), `options` is bounded
JSON (6 KiB). Appearance is inherited dashboard → page → widget: accent, frame,
title strip, density. A Smart stack also has a `children` list of up to eight
widgets. Its children share the stack's cell and keep their own app, title,
options and appearance. Pydantic validates everything on save (no overlaps, inside
the grid, unique ids, installed apps) — see `src/pixelhub/dashboards/model.py`.

Dashboards live in SQLite (`dashboards`, migration 5) with the editor's
unpublished **draft** beside the published version, and are in backups
(published versions only; never display links).

### Templates

| Template | Pages | Widgets |
|---|---|---|
| Home | Today, Calm | Digital clock, weather now, hourly chart, five days, sun and moon, world clocks, tiles, PixelHub health; word clock, analog clock |
| Aviation | Sky | App screens: aircraft, airport board, METAR; UTC and local, weather |
| Radio shack | Shack | App screens: HF conditions, satellites, APRS; UTC and local, sun and moon |
| Race day | Race | App screen: F1; clock, weather now, hourly, five days |
| Morning | Morning | Clock, weather, timer with buttons, hourly; app screens: UK rail, TfL |
| Blank | Page 1 | A clock |

## Widgets

| Widget | Reads | Notes |
|---|---|---|
| Digital clock | the server's clock | Seconds optional, own time zone optional |
| Analog clock | the server's clock | Hairline dial |
| Word clock | the server's clock | English, five-minute steps |
| World clocks | World clocks app, or zones listed in the widget | `UTC`, `local` or IANA zones; day and offset per city |
| Weather now | Weather | Icon, temperature, condition, feels like, wind, gusts, humidity |
| Hourly forecast | Weather | Temperature line over rain-chance bars (own SVG chart) |
| Daily forecast | Weather | Highs, lows, rain; columns, or rows when tall and narrow |
| Sun and moon | Sun & moon | The sun's path today, daylight, moon phase |
| Tiles | Tiles | Home Assistant, MQTT and pushed values with levels, gauges, sparklines |
| PixelHub health | `@system` | CPU, memory, disk, uptime (never on public dashboards) |
| Timer | Timers | Countdown ring with Start, Pause, Reset, Skip (when the viewer may control) |
| Value | any app | One value by path (`current.temperature`), with a trend line of what the screen has seen |
| Gauge | any app | A numeric field by path on a ring, with adjustable scale and unit |
| Progress | any app | A numeric field by path on a horizontal bar, with adjustable scale and unit |
| Table or list | any app | Up to 24 rows from a list in app state, with optional value and status fields |
| Chart | any app | Line, area or bars for up to 120 readings from a list in app state |
| Smart stack | its children | Rotates up to eight widgets in one cell, from 3 to 300 seconds per widget |
| Aircraft / airport board | Aircraft / Airport board | Native cards, radar/list and arrival/departure boards |
| Rail / TfL departures | UK rail / TfL | Native departure tables and status |
| Formula 1 / iRacing | F1 / iRacing | Countdown, standings, timing and telemetry |
| Satellite / HF / APRS / Meshtastic | matching apps | Native passes, band readings and station/node tables |
| Map | coordinate paths in any app | Bundled Natural Earth geometry; markers and tracks without external map tiles |
| Note | nothing | Your own text, normal or large |
| App screen | any app | The app's colour layout rendered by the server at about the widget's size (16 px steps, at most 640×400; e-paper rendering on the Paper theme), or its LED matrix layout |

Every widget is a CSS size container, so type and layout scale with the cell
(`cqmin` units, container queries) from a phone tile to a 2560-pixel monitor.

Each widget's frame has a title strip and a hairline **status rule** whose short
leading bar carries the data state, as on device pages: the accent when live,
violet when simulated, grey when stale or offline, red on a fault. Chips say
`STALE 14M`, `OFFLINE 2M`, `SIM` or `FAULT`. Stale data is never shown as live.

For a table or chart, choose the path to a list, such as `stations.0.services`.
For a list of objects, enter the field path within each row or sample, such as
`temperature` for the chart's value. Charts read the newest entries from lists
ordered oldest to newest. Missing samples leave gaps. A Smart stack pauses
while the pointer hovers over it or a finger is touching it. Its dots select
a widget, and the Pause and Play buttons control automatic rotation.

## The designer

![A customised Home dashboard in the designer with a full-width simulated forecast](images/dashboard-designer.png)

- A **live canvas**: the dashboard drawn at a real screen's resolution (Monitor
  16:9, Ultrawide 21:9, Tablet 4:3, ESP32 LCD 800×480, tablet, phone and
  monitor upright) with live data and the unpublished edits, scaled to fit, with
  a handle layer on the same CSS grid.
- **Drag** a widget to move it; widgets it lands on are pushed down and then
  rise into any room left above them. If pushing cannot fit, the editor tries a
  valid swap, then the nearest available position. **Drag the corner** to resize.
- **Keyboard**: every widget handle is a button; arrow keys move it one cell,
  Shift and arrows resize; Tab moves between widgets. The inspector has exact
  column, row, width and height fields (the way to edit on a phone).
- Ctrl/Cmd+Z undo, Ctrl/Cmd+Shift+Z or Ctrl+Y redo (100 steps; typing in one
  field is one step), Ctrl+C / Ctrl+V copy and paste, Ctrl+D duplicate,
  Delete removes, Ctrl+A selects all, Escape clears.
- Use **Multi-select** to tap widgets on the canvas or in the phone’s **Widget
  order** list. Shift-click also works. Drag the selection or use arrow keys to
  move it together. Align any edge or match width or height to the first widget
  you selected. Group moves and alignment leave other widgets in place. If the
  selection would overlap or go off the grid, nothing moves.
- **Arrange page** offers diagrams for two or three columns, full-width rows
  or a featured first widget on the left. Each layout fits all the widgets
  in reading order. An upright edit sets a custom upright layout. **Undo**
  restores the previous arrangement in one step.
- The **palette** is grouped by category and searchable; adding places the
  widget at the first free cell (smaller if the page is full).
- **Smart stacks** have their own child picker in the inspector. Use the child
  buttons to edit, reorder or remove widgets. Child changes can be undone.
- **Pages**: add, duplicate, reorder, delete; rows, dwell, upright mode.
- **Drafts autosave** a second after each change; **Publish** sends the
  dashboard to every screen showing it; **Discard changes** returns to the
  published version. Save requests are serialised with publish/discard and navigation;
  leaving the editor flushes pending changes, while a hard unload warns if still unsaved.
- **Sharing**: private or public, display links (watch only or with buttons),
  and a screen-address builder (kiosk, start page, theme) with copy and "Open on
  this screen".
- **Retry save** resends a failed draft without requiring another edit.
- Import and export trusted dashboard backups (`{"format": "pixelhub-dashboard",
  "version": 1, "dashboard": {...}}`) from the list.

## Access

Dashboards are **private by default** when opened from a display address.
A display page never creates a management session. A browser that has already
opened management on the same origin can use its existing cookie. Anyone who
can reach management can start a session without a password, so keep the
server on a trusted network. To restrict a wall browser to its link's scope,
use a separate browser profile and restrict its network access to management.

| Viewer | Sees | May press buttons |
|---|---|---|
| Management session (same origin) | Every dashboard, and the designer's live preview | Yes |
| Display link (`?token=phdl_…`) | That dashboard only | Only if the link was made with "can press buttons" |
| Anyone, on a dashboard set to **Public on my network** | That dashboard, without `@system` and without keys apps mark `sensitive_state` | Only if the dashboard allows public buttons |

A display link is 24 random bytes, stored as a SHA-256 hash, shown once, one per
dashboard. Making a new link invalidates the old one; revoking closes every
screen using it at once (the stream re-checks access on every change). Links are
never in backups or exports. Secret-looking keys (`password`, `token`, `secret`,
`api_key`, `credential`, `authorization`, `cookie`, `private_key`) are removed
from every state at any depth before it leaves the server, whoever watches.

Apps can mark personal top-level state keys:

```python
class DiaryApp(AppPlugin[DiaryConfig]):
    sensitive_state: ClassVar[tuple[str, ...]] = ("entries",)
```

## The state stream (`/ws/dashboard`)

`?id=<id|default>&token=<link>`. Server messages (text JSON):

| Message | When |
|---|---|
| `{"type": "hello", "protocol": 1, "dashboard", "access": {via, control, signed_in}, "server_time", "timezone", "hour_format", "units"}` | On connect, publish or reassignment. Named screens also receive `start_page`, a page ID or `null` |
| `{"type": "state", "source", "rev", "state", "meta": {health, message, running, data, simulated, fetched_at, error, updated_at}}` | The current state of every source on connect, then only when it changes |
| `{"type": "display", "night", "brightness", "takeover"}` | On connect and when the scheduler's display changes; `takeover` is `{title, detail, source, app, priority, since, until}` or null |
| `{"type": "ping", "t"}` | Every 15 s (clients reconnect after 45 s of silence) |

Close code `1008` means no access (or revoked). `id=preview` (management session only)
streams the sources the client asks for with `{"type": "sources", "sources":
[…]}` — the designer's live preview of unsaved edits.

One **feed** per source is shared by every viewer: the first subscriber holds the
app running in the background (`Engine.hold`, no rendering; reference counted
with render sessions), the last one releases it. A feed reads `state()` when the
app asks to be redrawn and every 2 s otherwise, at most once a second, and
publishes only when the redacted state or its metadata changed. Each viewer keeps
only the newest message per source, so a slow tablet skips states instead of
queueing them. States over 256 KiB are refused.

## Display care

- **Burn-in drift**: the page moves by up to 3 px through nine places, one step
  every two minutes (off with reduced motion).
- **Dim when idle**: after N minutes without a touch or key.
- **Night screen**: during the scheduler's night mode, a pure black screen with
  a dim clock that moves once a minute.
- **Takeovers**: an event the automation shows on the main display appears as a
  calm panel at the bottom with a countdown to when it returns, "Hide here"
  (this screen) and "Dismiss" (ends it everywhere with management or control access).
- **Offline**: the last data stays with an `OFFLINE` chip and a banner; the
  client reconnects with jittered backoff and when the tab becomes visible.

## API

Management requires a [session](api.md#session) and same-origin JSON writes.

| Method and path | Body | Result |
|---|---|---|
| `GET /api/dashboards` | | `[{id, name, theme, access, pages, widgets, updated_at, has_draft, link}]`; the first is the default |
| `GET /api/dashboards/templates` | | `[{id, name, description, apps, dashboard}]` |
| `GET /api/dashboards/screens` | | Named screens, each with an ID, assignment, revision and resolved dashboard and page names |
| `POST /api/dashboards/screens` | `{name, group?, dashboard_id, page_id?}` | `201` created screen. Omit the page or pass `null` to start on the first page |
| `PUT /api/dashboards/screens/{id}` | Assignment plus `revision` | Saved screen, or `409` if it changed or was removed |
| `DELETE /api/dashboards/screens/{id}` | `{revision}` | `204` removed, or `409` on stale revision |
| `POST /api/dashboards` | `{template, name}` or `{dashboard}` | `201` detail (`{dashboard, draft, draft_saved_at, link, default}`) |
| `GET /api/dashboards/{id}` | | Detail |
| `PUT /api/dashboards/{id}` | dashboard body | Publish (drops the draft). `422` field errors |
| `PUT /api/dashboards/{id}/draft` · `DELETE …/draft` | body · | Save or discard the draft |
| `POST /api/dashboards/{id}/duplicate` | `{}` | `201` a private copy |
| `DELETE /api/dashboards/{id}` | | `204` |
| `PUT /api/dashboards/order` | `{ids}` | The new order (first is the default) |
| `POST /api/dashboards/{id}/link` | `{control}` | `201 {token, path, link}`: the only time the token is shown |
| `DELETE /api/dashboards/{id}/link` | | `204`; screens using it lose access at once |

Display side (session, `X-Dashboard-Token` header, or a public dashboard):

| Method and path | Result |
|---|---|
| `POST /api/dashboards/{id}/actions/{app}/{action}` | Runs an action of an app the dashboard shows (needs control). Same errors as `/api/apps/{id}/actions` |
| `POST /api/dashboards/{id}/takeover/dismiss` | Ends the current takeover (needs control) |
| `GET /api/dashboards/fonts/{plex-sans-regular,plex-sans-semibold}` | IBM Plex Sans (OFL), already bundled for device layouts |

## Bundle

The display page loads only the dashboard runtime (`main.tsx` imports it
directly for `/display/dashboard…`); the designer and the list are separate
chunks of the management UI. Charts are hand-written SVG: no chart library.

## Inspiration

The dashboard and page-designer ideas were inspired by
[PhoneBox](https://ersinkoc.github.io/phonebox/) (MIT, Ersin KOÇ). PixelHub's
implementation is its own; see [credits.md](credits.md).
