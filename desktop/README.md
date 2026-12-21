# PixelHub Desktop Companion

A small, resizable window for macOS and Windows. It starts above other windows
and follows the main display. It connects directly to PixelHub's read-only
display stream and reconnects when the hub returns.

The viewer shows the hub’s pixels. Here is [Neon Alley](../docs/living-city.md) on a colour display.

![Neon Alley with a red umbrella and reflected signs](../tests/golden/city_alley_800x480.png)

## Start the viewer

Run these commands from the repository root in Terminal or PowerShell.
Install [uv](https://docs.astral.sh/uv/) once if needed. The first launch
downloads an isolated Python with Tk, plus Pillow and websockets.

```sh
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py
```

The default hub is `http://127.0.0.1:8080`. For a hub on your own trusted
network, pass the address you use in your browser.

```sh
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py --hub http://pixelhub.local:8080 --width 256
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py --app living_city
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py --target virt_12345678
```

For a paired or virtual screen, replace the example target ID with the last
part of its Devices page address. Choose either a target or an app. Selecting
an app previews it without switching the main display. The connection uses
the system's normal certificate checks for HTTPS.

Right-click the picture or Control-click on a Mac for the menu. Press **P**
to pin or unpin the window, **F** to fit it to the picture, and **Esc** to
close it. Drag the title bar to move the window. Resizing preserves the
picture's proportions. The viewer shows the upright RGB pixels without
simulating a bezel, backlight or LED spacing.

## Test

```sh
uv run --no-project --managed-python --python 3.11 --with "websockets>=15,<16" --with "pillow>=11,<13" python -m unittest discover -s desktop -v
```

To include the window test, set `PIXELHUB_DESKTOP_UI=1` in the environment
first. It opens a window briefly, receives a local sample stream and verifies
the picture, proportions and pin toggle. No running PixelHub hub is needed.
