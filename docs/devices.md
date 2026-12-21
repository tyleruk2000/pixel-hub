# Devices: displays on the network

PixelHub can drive more than the main display: e-paper, LCD and LED screens on
your network (ESP32 boards running PixelHub firmware), and virtual displays
for trying layouts. Rendering stays on the server; a device only shows frames
and sends back touches and button presses. The protocol is specified in
[display-protocol.md](display-protocol.md); this page is the user guide.

Status: the server side is implemented and tested against a Python virtual
device that speaks the protocol exactly as firmware must. No firmware has
been released yet, and no board has been verified (see
[universal-displays.md](universal-displays.md) for the order of work).

## Use a laptop or PC

Choose **Try a display** at first run, from **Overview**, **Applications**
or **Devices**. Each built-in app also has **View simulated sample** in its
settings. The preview uses a fixed example time and sample data. You can
switch apps and sizes, bookmark a combination, or play a full-screen tour.
The hub stays running and the preview needs no external data service.

![Tidevale on a simulated laptop display with app and screen selectors](images/try-display.png)

After you finish or skip setup, pick the option that fits your screen.

| Goal | Where to go |
|---|---|
| Watch one running app | Choose **Open live app** in the preview. It opens a new tab using shared settings, including any live provider connections. |
| Follow the main schedule | Open `/display/matrix` or use the [desktop viewer](../desktop/README.md). |
| Run a separate schedule | Choose **Create a virtual display**. The form remembers the display type. Name it, create it and choose its own apps and schedule. |
| Combine apps on a monitor | Choose **Build a dashboard** and use the [Apps tab](dashboards.md#add-an-app-to-a-dashboard). |

## Choose a screen

Use the **Screen** menu in the header to switch rooms. Each tab remembers its
selection. **Overview** previews that screen and shows its current and upcoming
content. **Devices** lists all screens. Opening **Manage** selects that screen.
**Main display** returns to the shared output. **Settings** always applies to the
whole server, including credentials and live or simulated data sources.

For weekday departures on just one display, select it, open **Applications → UK
rail**, set the station to `WNT` for Wandsworth Town and save for this display.
Open **Automation** and choose **Morning trains** for 09:00–10:00 Monday to
Friday. Choose **Weekend rule** to set different hours and content on Saturday
and Sunday. Use the default choice for the rest of the week, then **Save and
apply**. The schedule uses PixelHub’s time zone. When rules overlap, the first
available match wins. A period that ends earlier than it starts crosses midnight.

Use **Shared playlists** to create a rotation. Editing a playlist updates every
schedule that uses it. Make a separate playlist if another room needs a different
mix. Change those assignments before deleting a playlist.

![Overview for the Hallway LED display showing the simulated train board and three rules](images/overview.png)

## The Devices section

**Devices** in the web UI lists every display PixelHub manages:

| Kind | What it is |
|---|---|
| Main display | The scheduler's display: the LED panel wired to this machine and every `/display/matrix` page. Its size, rotation and brightness stay under **Main display**, what it shows under **Automation** |
| Device | A paired network display |
| Virtual | A display that exists only in PixelHub, to try layouts and the emulator without hardware |
| Browser | A permanent browser address that opens a dashboard and an optional starting page |

Each physical device row shows the status lamp (online, sleeping, offline, pending, revoked),
when it was last seen, its address, Wi-Fi signal and battery, the app it shows
and why, its refresh interval or frame rate, brightness and the last frame it
received. Open a display for its live preview (in its real resolution and
colours: an e-paper preview is black and white), its settings, actions
(test pattern, identify, restart, revoke, remove) and diagnostics (its last
20 status reports and a short log).

### What a display shows

- **Follow main schedule**: the main display's app, as its schedule, interruptions and
  pins decide, drawn for this display.
- **Weekly schedule** uses its own time windows and default content. Returning to **Follow main** removes these independent rules.
- **Single app**: one app continuously.
- **Rotate a playlist**: steps through a playlist from Automation on its own. On a
  touch screen, swipe left or right to move along.

Brightness follows the main display (its schedule and night mode) unless you
set one for the display.

### App settings for each display

Open **Devices → Manage → App settings for this display**. Choose the app, edit
its settings, then **Save for this display**. For example, one display can show
Wandsworth Town rail departures (`WNT`) while another shows a different station.
The main display and other screens keep their existing settings.

Until customised, a display inherits the values under **Applications** with the
main display selected. A shared action asks for confirmation because it affects
everyone using those defaults. To run a separate timer, choose **Save for this
display** even if its starting settings are identical, then press **Start**. A saved
custom configuration remains independent of subsequent changes there. **Use shared
settings** removes the override and resumes inheritance. This applies whenever the
display runs that app, whether it follows the main schedule, uses a single app, or
rotates a playlist. For example, a custom timer still finishes on its own screen.
Shared app instances send events to the main schedule and integrations. Credentials
and data-provider connections remain server-wide, and matching requests share a fetch.

**Main display** configures the shared output. **Devices** lists physical and
virtual screens, with search, type filters, and separate **Manage** and **Preview**
actions. **Dashboards** creates browser layouts with multiple pages and screen
links. Choose **Devices → Add browser screen** to assign one of those layouts to
a named browser address. See [Dashboards](dashboards.md) for access and sharing.

### Recommended apps

Built-in apps have dedicated LED, e-paper and colour layouts.
[Native pages](native-layouts.md) adapt the amount of detail and update
frequency to the screen. Apps with a matching render profile are recommended
for that kind of display.

For a plugin that supports only LEDs, PixelHub centres its matrix layout at
an integer scale. E-paper turns lit pixels into black ink on white.
Monochrome screens can use dithering under **Settings → Advanced**.

## Pairing a display

1. Power the display on and connect it to your Wi-Fi (its own setup portal).
   It finds PixelHub on the network (see *Discovery*) or takes its address.
2. It shows a six-character code such as `K7Q-M4R`, and appears under
   **Waiting to pair** in Devices.
3. Type the code shown on the device, give the display a name, and choose
   **Pair display**. Picking a waiting entry without its code cannot pair it:
   names in that list are reported by the device and not verified.
4. The device collects its token once and starts showing frames.

To swap a broken display for a new one, choose it under **Replaces**: the new
display takes over its name, group, settings and assignment.

Codes expire after 10 minutes. At most 16 devices (4 per address) can wait at
once, and registrations are rate-limited.

**Revoke** deletes the display's token: it stops showing anything and must
pair again. **Remove** also forgets its settings.

## Virtual displays and the emulator

In **Devices**, select **Add virtual display**. Choose a profile, enter a
room name and press **Create virtual display**. Select that screen in the
header before opening **Overview**, **Applications** or **Automation**.

![Adding a virtual 128×64 LED matrix named Hallway](images/add-virtual.png)

**Add virtual display** offers profiles for the reference hardware: LED matrix
128×64 and 64×32, e-paper 5.79″ 792×272 (and mounted upright), LCD 5″ 800×480
(and upright), AMOLED 240×536 and OLED 128×64. A virtual display renders
exactly like the real one, so you can choose apps and settings before buying.

The emulator shows any display as its hardware would:

- `/display/device/<id>`: a managed display (button *Emulator* on its page);
- `/display/matrix?profile=eink-792x272` (optionally `&app=weather`, `&o=90`):
  a profile without adding anything. Any size works:
  `?profile=lcd-1024x600`, `?profile=eink-400x300-portrait`.

E-paper is drawn as paper with ink (with the refresh flash and the panel's
minimum refresh interval, both switchable), LCD and AMOLED as plain pixels
behind glass, LED matrices as LEDs. *Disconnect* and *Slow* simulate an
outage and a slow network. *Screenshot* saves the frame as shown. Open
management in the same browser first to enable tap and swipe input on a
touch display. Without a management session these pages are read-only.

## The Python virtual device

`pixelhub virtual-device` runs the reference client of the protocol against
any PixelHub server: it pairs, keeps its token in a file (mode 0600), and
pulls or streams frames into PNG files.

```bash
uv run pixelhub virtual-device --server http://pixelhub.local:8080 \
    --profile eink-792x272 --out frames/        # prints a pairing code; enter it in Devices
uv run pixelhub virtual-device --server http://pixelhub.local:8080 \
    --profile lcd-800x480 --frames 10           # push mode: a WebSocket stream
```

`--state FILE` chooses where the token is kept (default
`./virtual-<profile>.json`), `--mode pull|push` overrides the server's choice.
It exits with status 3 if the server revoked it.

## Discovery

Devices can find the server by mDNS (`_pixelhub._tcp`). It is off by default
because it needs the optional `zeroconf` package (about 12 MB of memory once
loaded, measured on x86-64; not yet measured on a Pi):

```bash
uv sync --extra mdns        # or: pip install 'pixelhub[mdns]'
```

Then switch **Discovery (mDNS)** on in Devices. mDNS only works within one
network segment (not across VLANs, and not from a Docker container on a bridge
network). Every device's setup portal also takes the address typed by hand.

## Security limits, stated plainly

The device protocol runs over plain HTTP on your LAN by default. That means:

- anyone who can see the traffic on your network can read what a display shows,
  read its token and then impersonate that display (fetch its frames, post fake
  status and named input);
- a person on the network can race to collect a token during pairing; the real
  device then says so and the display's page shows which address collected it,
  so you can revoke it;
- a device token can do nothing else: no management API, no other display, no
  settings, no app data, no credentials. Device endpoints ignore cookies.

Keep sensitive content (calendars, presence) off displays on shared networks.
Displays keep using HTTP even when PixelHub's own HTTPS is on
([https.md](https.md)): the firmware does not verify certificates, so TLS would
not stop an impersonator. Do not expose the device API to the internet. Tokens are stored as SHA-256
hashes and never appear in logs or backups.

## Flashing firmware from the browser

Open **Devices → Flash a display** on a computer with a USB data cable.
With the [installer package](release.md#local-usb-installer), choose **Open
local installer**. Use desktop Chrome or Edge over trusted HTTPS or localhost.
The installer reads its board list, tools and images from this hub. Check your
exact board revision and the erase prompt before connecting.

For a separately hosted installer, set its address in **Settings → Network**.
That address takes precedence. Clear it to use a bundled installer again.
The standard server wheel omits firmware images.

## Backups

Backups include every display's name, group, capabilities, settings and
assignment and per-display app configurations, but never device tokens: after restoring onto a new server,
devices pair again (choose **Replaces** to keep their settings).

## Small OLED displays

Check the [exact board revisions, wiring and test steps](additional-displays.md) before flashing. Both profiles are experimental.
