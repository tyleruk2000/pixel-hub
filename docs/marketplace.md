# Layout marketplace

Open **Dashboards → Marketplace** to browse layouts bundled with PixelHub
or exchange a layout file with someone else. The gallery runs on the local
hub. Browsing and reviewing a layout work offline. There is no external
catalogue, account, upload service or code installation.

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
| `GET /api/dashboards/marketplace` | Bundled names, descriptions and portable presets |
| `GET /api/dashboards/{id}/preset` | Portable preset from the published dashboard |
| `POST /api/dashboards/marketplace/review` | Validate a portable preset and return a private dashboard body without saving it |
| `POST /api/dashboards` | Create a separate dashboard with the reviewed body and the chosen name |
