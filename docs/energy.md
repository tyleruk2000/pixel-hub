# Energy flow

Enable **Energy flow** in **Applications**. Select **simulated** for an offline diagram labelled
**SIM** or choose one of the connections below. To see the same readings in a browser,
add **Home and system → Energy flow** to a dashboard. No additional network requests
are made by the widget.

![SIM · Power flowing between solar, grid, battery and home](images/apps/energy.png)

The central line connects four independently measured ports. Arrows into the line
mean supply, arrows away mean consumption. Grid import and battery discharge supply
the home. Grid export and battery charging take power away from the line. Power
is instantaneous, in W or kW. The battery percentage is its state of charge.
An idle port shows zero and has no arrow. Missing, stale or invalid readings show
`--`. The app never fills a missing meter by subtracting the other readings.
Measurements taken at different times and inverter losses can prevent a perfect balance.

## Home Assistant

1. Set up **Settings → Home Assistant** on the hub. Keep the access token there.
2. Select **homeassistant** in the app. Copy sensor entity IDs from Home Assistant
   into the five labelled fields. The defaults are examples. Use instantaneous
   power sensors in W, mW, kW or MW and a charge sensor in %. Cumulative energy
   in kWh is unsuitable.
3. Check a known period of grid import and battery charging. The app expects
   positive readings for both. Turn on the corresponding inversion option if
   your sensor uses the opposite sign. Solar and load must be non-negative.

## Victron Venus OS

1. Enable MQTT on your GX device. Configure the local broker and the Victron
   portal ID in **Settings → MQTT**. See [MQTT](mqtt.md) for the shared keepalive.
2. Select **victron** in the app and enter the same portal ID. Choose the number
   of AC phases. The app sums L1 through the selected phase for grid and load.
   A missing phase makes that total unknown.
3. Check the values against the GX console during charge and discharge and
   while importing or exporting. Solar is DC PV only. AC-coupled production
   and generator input are outside this view. The app subscribes to telemetry
   and cannot control your inverter.

## Dashboard state

`solar_w` and `load_w` are magnitudes. `grid_w` is positive for import and
`battery_w` is positive for charge. `battery_percent` ranges from 0 to 100.
Unavailable measurements are null. `source` and `simulated` identify the feed.
The document omits entity IDs, topics, portal IDs and credentials.
