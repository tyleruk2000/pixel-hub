# HDMI and touchscreen kiosk

Any screen with a browser can show PixelHub: open `/display/matrix` and the
page fills the screen with the virtual LED matrix. This page sets up a
Raspberry Pi 4 or 5 (or any Debian-based machine) to boot straight into that
page, full screen, with no desktop: a minimal Wayland compositor (**cage**)
running **Chromium** in kiosk mode.

> **Status: not yet verified on hardware.** The steps follow the
> [cage wiki](https://github.com/cage-kiosk/cage/wiki/Starting-Cage-on-boot-with-systemd)
> and Debian/Raspberry Pi OS package lists, but have not been run end to end on
> a Pi by the PixelHub project. Items marked *unverified* below are the ones
> most likely to need adjusting.

A Pi Zero 2 W is too slow for Chromium; use it for the LED panel and point a
Pi 4/5, a tablet or an old laptop at it instead.

## Pick the page

PixelHub can run on the kiosk Pi itself (`sudo scripts/install.sh
--browser-only`, see [raspberry-pi.md](raspberry-pi.md)) or anywhere on your
network. The **Displays → Display pages** panel builds these links for you.

| URL | Shows |
|---|---|
| `/display/matrix` | The main display: follows rotation and app switches |
| `/display/<app-id>` | One app only, e.g. `/display/clock` |

Parameters (all optional):

| Parameter | Values | Default |
|---|---|---|
| `controls` | `0` hides the control bar entirely (kiosk) | `1` |
| `zoom` | `fit`, or a whole-number scale | `fit` |
| `led` | `round`, `square` | `round` |
| `gap` | `1`/`0`: dark pitch between LEDs | `1` |
| `glow` | `1`/`0`: soft LED glow | `0` |
| `grid` | `1`/`0`: panel grid overlay | `0` |
| `brightness` | `0`–`100`: dims this screen only | `100` |
| `w`, `h` | render size for this screen, e.g. `w=64&h=32` | the display's size |

Example: `http://pixelhub.local:8080/display/matrix?controls=0&glow=1`.

## 1. Packages

On Raspberry Pi OS Lite (Bookworm or Trixie):

```bash
sudo apt update
sudo apt install -y cage curl
# Chromium is packaged as chromium-browser on Bookworm and chromium on Trixie
# (unverified for every image); install whichever exists:
sudo apt install -y chromium || sudo apt install -y chromium-browser
```

`cage` is in Debian Bookworm (0.1.4) and Trixie (0.2.0).

## 2. A user for the kiosk

```bash
sudo useradd --create-home --shell /usr/sbin/nologin kiosk
```

## 3. Start script

`/usr/local/bin/pixelhub-kiosk` waits until PixelHub answers, then starts
Chromium. Set `PIXELHUB_URL` to your page.

```bash
sudo tee /usr/local/bin/pixelhub-kiosk >/dev/null <<'EOF'
#!/bin/sh
set -eu
PIXELHUB_URL="http://127.0.0.1:8080/display/matrix?controls=0"
base=${PIXELHUB_URL%%/display*}
until curl -fsS -o /dev/null "$base/api/health"; do sleep 2; done
browser=$(command -v chromium || command -v chromium-browser)
exec "$browser" --kiosk --noerrdialogs --disable-infobars --no-first-run \
  --disable-session-crashed-bubble --password-store=basic \
  --ozone-platform=wayland --check-for-update-interval=31536000 \
  "$PIXELHUB_URL"
EOF
sudo chmod 0755 /usr/local/bin/pixelhub-kiosk
```

## 4. Start at boot

cage needs a real login session on a virtual terminal (logind hands it the
screen and input devices), which a plain `systemctl --user` service does not
have. The cage project's recommended way is a system unit that logs the kiosk
user in on a terminal; it runs as that user, not as root.

```bash
sudo tee /etc/pam.d/cage >/dev/null <<'EOF'
auth           required        pam_unix.so nullok
account        required        pam_unix.so
session        required        pam_unix.so
session        required        pam_systemd.so
EOF

sudo tee /etc/systemd/system/pixelhub-kiosk@.service >/dev/null <<'EOF'
[Unit]
Description=PixelHub kiosk (cage + Chromium) on %I
After=systemd-user-sessions.service plymouth-quit-wait.service
Wants=dbus.socket systemd-logind.service
After=dbus.socket systemd-logind.service pixelhub.service
Before=graphical.target
ConditionPathExists=/dev/tty0
Conflicts=getty@%i.service
After=getty@%i.service

[Service]
Type=simple
User=kiosk
ExecStart=/usr/bin/cage -- /usr/local/bin/pixelhub-kiosk
ExecStartPost=+sh -c "tty_name='%i'; exec chvt $${tty_name#tty}"
Restart=always
RestartSec=5
UtmpIdentifier=%I
UtmpMode=user
TTYPath=/dev/%I
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
StandardInput=tty-fail
PAMName=cage

[Install]
WantedBy=graphical.target
EOF

sudo systemctl set-default graphical.target
sudo systemctl enable --now pixelhub-kiosk@tty7.service
```

## 5. Keep the screen on

- cage has no idle timeout, so it does not blank the screen itself
  (*unverified for cage 0.2*).
- Stop the text console from blanking before cage starts: add
  `consoleblank=0` to the single line in `/boot/firmware/cmdline.txt`
  (back it up first), then reboot.
- On a desktop image with labwc instead, turn blanking off with
  `sudo raspi-config` → Display Options → Screen Blanking
  (*menu location unverified on Trixie*).
- To turn the screen off at night, schedule `systemctl stop
  pixelhub-kiosk@tty7` and `start` with systemd timers, or use the monitor's
  own timer. PixelHub's brightness setting dims the LED panel and the page's
  pixels, not the HDMI backlight.

## Touchscreens

The official Raspberry Pi touch displays work under cage without extra setup
(*unverified*). The display page has no controls in kiosk mode
(`controls=0`); leave `controls` on if you want the on-screen zoom and style
buttons. To rotate a screen mounted sideways, rotate it in the compositor
rather than in PixelHub: with cage this is the `wlr-randr` tool
(`sudo apt install wlr-randr`, run inside the session; *unverified*), or
`video=` / `display_lcd_rotate` options in the boot configuration depending on
the display.

## Desktop image alternative (labwc)

If the Pi runs the full Raspberry Pi OS desktop (labwc is the default
compositor on recent releases), skip steps 2–4 and add the start script to the
desktop user's labwc autostart instead (*unverified*):

```bash
mkdir -p ~/.config/labwc
echo '/usr/local/bin/pixelhub-kiosk &' >> ~/.config/labwc/autostart
```

Then enable desktop autologin in `sudo raspi-config` → System Options →
Boot / Auto Login.

## Troubleshooting

| Symptom | Check |
|---|---|
| Black screen, cursor only | `journalctl -u pixelhub-kiosk@tty7 -e`; is PixelHub reachable from the Pi (`curl http://127.0.0.1:8080/api/health`)? |
| "Cannot open display" or seat errors | The unit must replace the getty on that terminal and use `PAMName=cage`; check `/etc/pam.d/cage` exists |
| Page shows "reconnecting" | PixelHub restarted or the network dropped; the page reconnects on its own |
| Wrong size or blurry LEDs | Use `zoom=fit`; or set `w`/`h` to render a different size for this screen |
