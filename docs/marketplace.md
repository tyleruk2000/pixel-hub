# Layout marketplace

Open **Dashboards → Marketplace**. **Built in** and **Review shared file**
work offline. **Online** connects only when you select **Load catalogue**.
All three routes lead to the same review before you create a private copy.

## Community creations

Open **Dashboards → Marketplace → Creations** to share a Living city scene,
a display theme or weekly rules offline. Choose a display, then try one of
the four built-in examples or **Open creation file**. The app shows a review
before changing any settings.

![Creations with illustrated scenes, a green clock theme and a weekly schedule](images/creations.png)

- **Save scene** changes the scene, lighting, extra layer, decorative weather
  and clock. The sample uses illustrative lighting for Local. The hub keeps
  its panel positions and existing weather and aircraft connections. Saving
  does not switch the display to Living city.
- **Apply theme** sets the colour palette. Main display changes affect all
  colour displays following the main theme. Choosing a paired or virtual
  display changes just that display. The same scope applies to scene settings.
- **Save as shared presets** copies the weekly rules into **Automation →
  Shared presets**. Referenced rotations become new playlists. No schedule
  starts or changes until you add a preset to a schedule and save it.

To share your settings, choose a display and creation type. Use **Review for
export** to inspect what the file will contain, then download the JSON file.
Check schedule times, dates and app choices before sending it to someone.
Everything happens locally. No creation is posted to a catalogue.

The browser accepts version 1 `pixelhub-creation` files up to 256 KB. Weekly
rules carry the days, times, optional date bounds and sun conditions, enabled
state, built-in app choices and durations. Local names, plugin settings, app
data, coordinates, connection details and credentials stay on the hub.
Default playback, event triggers, brightness and night mode stay local too.
Unsupported settings and unknown app references are rejected. For dashboard
layouts, use **Review shared file** on the **Built in** tab instead.

## Online collections

Choose **Online → PixelHub collection → Load catalogue**. Try **Morning
platform** for trains, **Pit wall** for racing, **Arrival hall** for flights
or **Night shift** for a clock wall and satellite passes.

For another collection choose **Community link**. Paste a direct public HTTPS
address and load it. **Remember link** saves the address on this hub after a
successful load. Anyone with management access can see it. **Forget saved link**
removes the address. No link is fetched at startup. Opening a gallery never
uploads dashboards, installs software or enables remote control.

To host a collection, use the [example](../community/layouts.json).
Replace each entry's `preset` with the contents of an exported layout.
Give each a unique printable name (up to 60 characters) and description
(up to 200). Share a direct public HTTPS link to the JSON on a host you
control. Collections contain 1–32 entries in an uncompressed file of at
most 512 KiB. Use JSON or plain text. The hub rejects redirects, local
network destinations, credentials, query strings and URL fragments.
An invalid entry rejects the whole collection.

## Try a layout

Choose **Orbit watch** for satellite passes, **Garden planner** for forecasts,
**Tower view** for aircraft and airport times, or **Clock studio** for a wall
of clocks that needs no data providers. The diagrams show widget positions.
Review each page and the apps it uses, give the copy a name, then select
**Create private copy**.

The designer opens the new dashboard and starts the selected apps' usual
local feeds. Some apps use online providers or require setup. The copy has
no display links or named screen assignments. As with other dashboards,
the first dashboard you create becomes the default at `/display/dashboard`.
[Edit, publish and assign it to a screen](dashboards.md).

## Exchange a layout

1. Choose a **Published dashboard** in the marketplace. **Download layout**
   saves `pixelhub-layout.json` to your computer.
2. Share that file yourself. It contains the page geometry, supported widget
   types, theme and accent colours. It omits names, titles, notes, app settings,
   live values, widget options, identifiers, display links and access settings.
   Check the widget choices before sharing if they reveal a personal interest.
3. On the receiving hub, choose **Review shared file**. Select the JSON file
   and inspect the diagrams and app list before creating a private copy.
   Replace empty notes with your own content.

**Export backup** in a dashboard's **More** menu includes widget text and
options. Keep those backups private. Use **Import backup** only with files
you trust. The management interface starts imported backups as private copies
with public buttons off. Review the copy before sharing it.

## File format and management API

Version 1 accepts the following shape. Use a file of at most 512 KiB in the UI.

```json
{
  "format": "pixelhub-layout",
  "version": 1,
  "theme": "instrument",
  "accent": "cyan",
  "pages": [{
    "rows": 8,
    "widgets": [{
      "type": "clock.digital",
      "landscape": {"x": 0, "y": 0, "w": 12, "h": 8}
    }]
  }]
}
```

The normal dashboard limits and overlap checks apply. Widgets may also have
a portrait rectangle and an accent. The hub maps supported types to fixed
local apps. These include clocks, weather, sun and moon, aircraft, airports,
rail, London transport, Formula 1, satellites, HF bands and blank notes.
Export replaces unsupported widgets such as stacks, controls, custom data
bindings and app screens with blank notes. Review rejects unsupported types,
extra fields, unknown versions and invalid layouts. No file can supply an
app address, script, arbitrary source or action.

All endpoints require a [management session](api.md#session).

| Method and path | Result |
|---|---|
| `GET /api/dashboards/marketplace/catalogue` | The remembered public URL, or null. No external request. |
| `POST /api/dashboards/marketplace/catalogue` | Pass `{}` to load PixelHub’s collection or `{"url":"https://example.org/layouts.json","remember":true}` for a shared one. Remembering is optional. |
| `DELETE /api/dashboards/marketplace/catalogue` | Forget the shared address. Existing dashboards are unchanged. |
| `GET /api/dashboards/marketplace` | Bundled names, descriptions and portable presets |
| `GET /api/dashboards/{id}/preset` | Portable preset from the published dashboard |
| `POST /api/dashboards/marketplace/review` | Validate a portable preset and return a private dashboard body without saving it |
| `POST /api/dashboards` | Create a separate dashboard with the reviewed body and the chosen name |
