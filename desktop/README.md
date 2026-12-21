# PixelHub Desktop Companion

A small, resizable window for macOS and Windows. It starts above other windows
and follows the main display. It connects directly to PixelHub's read-only
display stream and reconnects when the hub returns.

![Living aquarium in a pinned macOS window with the Source button below the fish](images/aquarium.png)

## Start the viewer

[Start the hub](../README.md#quick-start-no-hardware) and leave it running.
In a second Terminal or PowerShell window, run this command from the repository root.
Install [uv](https://docs.astral.sh/uv/) once if needed. The first launch
downloads an isolated Python with Tk, plus Pillow and websockets.

```sh
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py
```

## Choose what to watch

1. Click **Source** or press **S**. The viewer lists the displays and apps on the current hub.
2. If the hub is on another computer or port, enter its base address in **Hub address** and click **Load**. Use the same address as in the browser, without a page name such as `/devices`. The default is `http://127.0.0.1:8080` on this computer.
3. Search by name or type, select a row and click **Show**. Double-clicking a row also works. **Cancel** keeps the original stream.

| Type | What you see |
| --- | --- |
| Main | The current main display, following its schedule |
| Virtual or Device | The picture the hub renders for that screen, including its own settings and schedule |
| App | A single enabled app preview at the main display size |

Choosing a source only changes this window. To give your laptop its own
schedule, [create a virtual display](../docs/devices.md#virtual-displays-and-the-emulator)
and set up its [weekly rules](../docs/automation.md#give-a-screen-its-own-week).
Click **Load** to refresh the list, then select the display by name.

![Native source chooser listing the main display, a virtual Studio and apps on a temporary test hub](images/sources.png)

Turn **Pin** off to let other windows cover the picture. Right-click the picture
or Control-click on a Mac for the menu. Press **P** to toggle pinning, **F** to
fit the window to the picture, and **Esc** to close it. Drag the title bar to
move the window. Resizing preserves the picture's proportions.

## Connection help

- **Cannot reach hub**. Open the hub in a browser to check its address and port. The viewer retries after three seconds. To retry immediately, choose **Reconnect** from the picture menu.
- **Source unavailable**. Open **Source**, click **Load** and choose another display or app. Check that the app is enabled and fits the main display if it is missing from the list.
- **Check HTTPS certificate**. Use the address covered by the hub's certificate and check [HTTPS setup](../docs/https.md).
- **No list**. The main stream can still work when the management API is unavailable. Select **Main display** and click **Show**.

Only connect to a hub you trust. Opening the chooser or clicking **Load** creates a temporary management session to read the display and app catalogues. The viewer requests that the hub end the session after loading, even if a catalogue request fails. It saves no cookies or settings to disk.

## Optional launch shortcuts

For a repeatable shortcut, pass the hub address, window width or one source on the command line.

```sh
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py --hub http://pixelhub.local:8080 --width 256
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py --app living_city
uv run --managed-python --python 3.11 desktop/pixelhub_desktop.py --target virt_12345678
```

For a paired or virtual screen, replace the example target ID with the last
part of its Devices page address. Choose either a target or an app.

## Test

```sh
uv run --no-project --managed-python --python 3.11 --with "websockets>=15,<16" --with "pillow>=11,<13" python -m unittest discover -s desktop -v
```

To include the window tests, set `PIXELHUB_DESKTOP_UI=1` in the environment
first. They open the viewer briefly to check the picture, proportions, pin
toggle and source selection. No running PixelHub hub is needed.
