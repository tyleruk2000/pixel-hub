# Raspberry Pi install and LED panel

This page takes a Raspberry Pi from a blank microSD card to PixelHub driving
a HUB75 LED panel, as a service that starts at boot. For the parts and wiring,
see [hardware.md](hardware.md). For an HDMI monitor or touchscreen instead of
(or as well as) a panel, see [kiosk.md](kiosk.md).

> **Status: not yet verified on hardware.** The installer, the systemd units
> and the LED panel adapter were written from the
> [rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)
> documentation and source, and are tested against a stand-in for the driver.
> They have not yet run on a real Pi with a real panel. The privilege drop and
> the installer's PixelHub, user and data-directory steps have been exercised
> on a Linux container. Please report what works and what does not.

## 1. Flash Raspberry Pi OS Lite

1. Install [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
2. Choose your board, then **Raspberry Pi OS Lite** (no desktop). 64-bit is
   recommended on a Pi Zero 2 W, 3, 4 or 5; 32-bit also works. Bookworm and
   Trixie releases are both supported.
3. In the Imager's settings, set a host name (for example `pixelhub`), a user
   and password, your Wi-Fi network and country, and turn on SSH.
4. Write the card, put it in the Pi, power it up and wait a minute or two.
5. Log in: `ssh <user>@pixelhub.local`.

## 2. Wire the panel

Follow [hardware.md](hardware.md): bonnet on the Pi's header, ribbon from the
bonnet's output to the first panel's input, second panel chained from the
first, and a 5 V supply sized for the panels (never the Pi's own 5 V pins).
For 64×64 panels, bridge the bonnet's **address-E** pad before powering on.
Check polarity twice.

## 3. Install PixelHub

**Choose a trusted network before installing.** The installer listens on all
interfaces by default. Anyone who can reach PixelHub can manage it without
a password. For a local kiosk, pass `--host 127.0.0.1` and open the UI on the
Pi. For a LAN display, restrict access to trusted clients.

The installer needs the PixelHub source (or a release wheel) and the `deploy/`
folder next to `scripts/`. Node.js is not needed on the Pi, but the web UI must
already be built: either use a release wheel, or build the UI on another
machine (`make frontend-install frontend-build`) and copy the checkout,
including `src/pixelhub/web/static/`, to the Pi.

```bash
git clone https://github.com/tyleruk2000/pixel-hub.git
cd pixel-hub
# Copy the built web UI into src/pixelhub/web/static/ first (see above),
# or add: --source /path/to/pixelhub-<version>-py3-none-any.whl
sudo scripts/install.sh --with-matrix
```

What it does, in order (re-running it is safe; it upgrades in place):

| Step | Detail |
|---|---|
| System packages | `python3-venv`, Pillow image libraries and `libfribidi0` for text shaping; with the panel also `git`, `build-essential`, `cmake`, `python3-dev`, `cython3` |
| User | Creates the `pixelhub` system user (no login shell) |
| Data | `/var/lib/pixelhub`, mode `0700`, owned by `pixelhub`. Settings live here and survive upgrades |
| PixelHub | A virtual environment in `/opt/pixelhub/venv`, PixelHub installed into it |
| LED driver | Builds `rpi-rgb-led-matrix` at a pinned commit into the same venv (see [Driver version](#driver-version)). On a Pi Zero 2 W this is slow; the installer builds on disk instead of the small `/tmp`, one compile job at a time, and adds 1 GB of temporary swap when RAM plus swap is under 1 GB |
| Realtime tuning | `/etc/sysctl.d/90-pixelhub.conf` sets `kernel.sched_rt_runtime_us = 990000`, which the driver would otherwise try to set itself |
| Audio | Asks before turning off on-board audio (`dtparam=audio=off` in `/boot/firmware/config.txt`, plus a `snd_bcm2835` blacklist). `config.txt` is backed up to `config.txt.pixelhub-backup` first. Needs a reboot |
| Service | Installs `deploy/pixelhub.service` as `pixelhub.service`, enables and starts it, listening on all interfaces, port 8080 |

Options (`sudo scripts/install.sh --help` lists them all):

| Option | Effect |
|---|---|
| `--with-matrix` / `--browser-only` | Panel or no panel. Without either, the installer asks (on a Pi the default is the panel) |
| `--with-tls` | Install HTTPS certificate support |
| `--with-mqtt` | Install the client for an existing MQTT broker |
| `--with-broker` | Install the bundled MQTT broker and its client |
| `--source PATH-or-URL` | Install from a wheel file or URL, or another checkout |
| `--disable-audio` / `--keep-audio` | Answer the audio question in advance |
| `--isolcpus` | Reserve CPU core 3 for the panel's refresh thread (4-core Pis; off by default). Appends `isolcpus=domain,managed_irq,3 nohz_full=3 rcu_nocbs=3 irqaffinity=0,1,2` to `cmdline.txt` (backed up first), as upstream recommends. Needs a reboot |
| `--host`, `--port` | Where to listen (default `0.0.0.0:8080`) |
| `--matrix-commit SHA` | Build a different driver commit |
| `-y` | Do not ask; take the defaults |

Combine the package flags as needed. For example, to install a browser-only
server with HTTPS support and the bundled broker, run
`sudo scripts/install.sh --browser-only --with-tls --with-broker`.
These flags only add dependencies. Configure and enable the services in
**Settings**. Repeat your package flags on upgrades to update the dependencies.

When it finishes, the installer prints the address to open.
If it changed `config.txt` or `cmdline.txt`, reboot: `sudo reboot`.

### Without a panel

`sudo scripts/install.sh --browser-only` skips the driver and the boot
changes, and installs `deploy/pixelhub-browser.service`, which runs PixelHub
as `pixelhub` from the start with no capabilities and a strict sandbox. This
works on any Debian-based Linux with systemd, not only a Pi.

## 4. First run

1. Open the address the installer printed, for example
   `http://pixelhub.local:8080/`.
2. Set the location and time zone and choose **Finish**, or choose **Skip
   for now** to use the defaults. You can revisit these options in Settings.
   Existing installations retain their preferences when upgraded.
3. Go to **Main display → LED panel**. Tap the preset that matches your build
   (**Adafruit Bonnet + 2× 64×64 P2.5** for the reference build), turn
   **Drive a HUB75 panel** on and save. The display size follows the panel
   layout.
4. The driver starts only when PixelHub starts, so the panel shows
   **Restart required**. Press **Restart PixelHub** (or
   `sudo systemctl restart pixelhub`).
5. Run the test pattern (**Main display → Diagnostics**) and check colours,
   edges and both panels.

Brightness, rotation, colour correction and switching the output off and on
apply at once. Every other driver option (wiring, sizes, slowdown, panel chip,
PWM settings) shows "restart required" until the next start.

## How privileges work

The driver needs root while it starts (it maps the Pi's GPIO and PWM
registers through `/dev/mem` and starts a realtime thread). PixelHub does not
keep root:

1. systemd starts `pixelhub run --user pixelhub` as root, with only
   `CAP_SYS_RAWIO`, `CAP_SYS_NICE`, `CAP_SETUID` and `CAP_SETGID`.
2. PixelHub opens its database *acting as* `pixelhub`, so every file it
   creates belongs to that user, and binds the listening socket.
3. It starts the driver (with the driver's own privilege drop turned off:
   that one switches to `daemon`, keeps root's groups and ignores failures).
4. It switches to `pixelhub` for good (groups, then group, then user), checks
   that it cannot become root again, and only then serves requests.

`sudo systemctl status pixelhub` and the **Runs as** field on the Displays
page show the result. Because the driver cannot be started again without
root, changing its options needs a restart. Started by hand as root without
`--user`, PixelHub refuses to start the driver rather than stay root.

## Troubleshooting

Start with the **LED panel** status on the Displays page (it shows the
driver's own error text) and `journalctl -u pixelhub -e`.

| Symptom | Likely cause and fix |
|---|---|
| Status **Not installed** | The driver is not in `/opt/pixelhub/venv`. Re-run `sudo scripts/install.sh --with-matrix` and watch the build output |
| Status says the sound module is loaded | On-board audio is on. `sudo scripts/install.sh --disable-audio`, then reboot. Or turn on **Disable hardware pulsing** (Advanced), at the cost of more flicker. Only the flicker-mod and direct-wiring mappings use the pulse generator that conflicts with audio |
| Garbled, shifted or sparkling image | Output too fast for the wiring: raise **GPIO slowdown** (try 2, 3, 4; a Pi 4 usually needs 3–4), save, restart |
| Top half fine, bottom half dark or a copy of the top (64×64 panels) | The bonnet's address-E pad is not bridged to **8** (some panels need **16**). Power off and solder it. Also check **Row addressing** is 0 |
| Panel stays completely dark, Pi and status look fine | Some panels need an init sequence: set **Panel driver chip** to **FM6126A** (or FM6127), save, restart. Check the panel's 5 V supply and the ribbon direction (bonnet → panel *input*) |
| Colours swapped (red shows as blue) | Set **Colour order** (Advanced) to match the panel, e.g. `RBG` |
| Visible flicker | Bridge GPIO4–GPIO18 on the bonnet and use the **flicker mod** preset (needs audio off); on a 4-core Pi use `--isolcpus`; lower **PWM bits** (e.g. 8) for a higher refresh rate |
| Second panel shows the same image as the first | **Chained** must be 2 and the second panel must be fed from the first panel's output |
| The service keeps restarting | `journalctl -u pixelhub -e`. A crash inside the driver ends the whole process; systemd restarts it with a growing delay. Turn the output off from the UI (or set `enabled` false via the API) to get back to a stable state |
| Image upside down or sideways | **Matrix geometry → Mounting rotation**; it applies live |

## Upgrade

Pull the new version (or download the new wheel) and run the installer again
with the same options:

```bash
cd pixel-hub && git pull
sudo scripts/install.sh --with-matrix
```

Settings are kept. The driver is rebuilt only if the pinned commit changed.

## Uninstall

```bash
sudo scripts/install.sh --uninstall          # keeps /var/lib/pixelhub and the user
sudo scripts/install.sh --uninstall --purge  # also deletes settings and the user
```

Boot changes are left in place and listed: restore
`/boot/firmware/config.txt.pixelhub-backup` (and `cmdline.txt.pixelhub-backup`)
and delete `/etc/modprobe.d/blacklist-pixelhub-audio.conf` to undo them.

## Driver version

The installer builds the commit in `MATRIX_COMMIT` at the top of
`scripts/install.sh` (currently `a8dd685`, upstream `master` on 2026-11-16).
It was chosen as the latest at the time of writing; it has **not** yet been
built or run on a Pi by the PixelHub project. To try another, pass
`--matrix-commit <sha>`; to change the default, test it on a panel and update
the variable. The driver is GPL-2.0-or-later and is never bundled with
PixelHub.

## Not verified yet

- Building the driver on a Pi Zero 2 W with the installer's settings, and how
  long it takes.
- Every troubleshooting fix above comes from upstream documentation and
  common reports, not from tests on the reference build.
- The systemd hardening (`DevicePolicy`, the capability set) with the real
  driver. If the driver fails to start under the unit but works with
  `sudo /opt/pixelhub/venv/bin/pixelhub --data-dir /var/lib/pixelhub run --user pixelhub`,
  please report it.
- Raspberry Pi 5: upstream support uses new RP1 backends and is experimental;
  the unit may need extra `DeviceAllow=` lines there.
- Memory, CPU and refresh figures on any Pi: see [benchmarks.md](benchmarks.md).
