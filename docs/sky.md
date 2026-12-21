# Weather, aviation and satellites

Choose a screen in the header, open **Applications** and select an app below.
On a virtual or paired display use **Save for this display** to keep its settings separate. The colour
screens shown here use simulated data, marked **SIM**. The aviation displays
are for information only. Never use them for flight planning.

## Weather

Set your location and units in **Settings**. For a second location, enter
both coordinates and a location name in the Weather app on that display.
The yellow curve shows temperature and the blue bars show the chance of
precipitation. See [Open-Meteo](data-sources.md#open-meteo) for forecast
coverage and attribution.

![Simulated London forecast showing 9°C, a westerly wind, daylight hours and five days of weather](images/apps/weather.png)

## Airport weather

Enter up to ten four-letter ICAO codes in **Stations**, such as `EGLL` for
London Heathrow. Each station takes a turn. The METAR reports observed
conditions. Keep **Show TAF** on to see the forecast after each observation
when available. Forecast times are in UTC. See the
[flight category guide](data-sources.md#aviationweathergov) for the
visibility and cloud thresholds.

![Simulated Heathrow forecast with four UTC periods and visibility falling to 800 metres in fog](images/apps/metar.png)

## Airport board

Enter `LHR` or `EGLL` in **Airport**. The default online view infers arrivals
and departures from aircraft positions. On colour and e-paper displays,
choose **Runway** to see aircraft on final approach and climbing out.

For a timetable like the one below, store `aerodatabox_api_key` in
**Settings → API credentials**. Set **Schedule source** to
`aerodatabox-paid` and choose the gateway that issued the key. Times follow
the airport’s local clock. Check [AeroDataBox quotas and terms](data-sources.md#airport-board)
before shortening the four-hour refresh interval.

![Simulated Heathrow timetable showing arrivals and departures side by side with cancellations, delays and boarding status](../tests/golden/hires_airport_sched_colour_800x480.png)

## HF conditions

Choose which radio bands to show. Set a location to highlight the current
day or night column. **Show space weather** adds a 24-hour view of the
planetary Kp index. Band ratings are [estimates based on NOAA data](data-sources.md#noaa-swpc).
For measured reception reports, open [Radio activity](radio-activity.md).

![Simulated solar flux, K and A indices, a day of Kp readings and estimated conditions for four band groups](images/apps/hf-conditions.png)

## Satellite passes

Set your location in **Settings**, then choose the satellites to follow.
The map tracks the first selection. Raise **Min elevation** to skip passes
low on the horizon. **Visible only** filters for a sunlit satellite against
a dark sky. Clouds and local obstructions can still hide it.

The app checks once a second for newly received orbital elements. It
calculates passes locally and reuses the result until the data, location or
forecast window changes. In simulation mode it ignores saved live elements
and keeps pass notifications off.

With live data, turn on **Notify** to send a `satellite.pass` event before a pass. Set the
lead time in minutes and add a trigger in [Automation](automation.md#events-and-triggers)
to interrupt the usual rotation. See [pass predictions](data-sources.md#satellite-passes)
for timing and visibility assumptions.

![Simulated ISS ground track, sky path and two upcoming passes over London](images/apps/satellites.png)
