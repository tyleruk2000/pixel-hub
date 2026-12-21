# Space

Select a display, open **Space** in its app settings, and choose a view.
Different displays can follow different subjects. No account or key is needed.
Try the simulated feeds in **Settings → Data sources**. Simulation is marked
`SIM` on each screen and in dashboard state.

![SIM · Launch schedule and countdown to the next target window](images/apps/space.png)

| View | What it shows |
|---|---|
| Launches | Vehicle, payload and time until the next launch target. Paper and colour also show its status, target time and subsequent launches. |
| Aurora | The OVATION forecast at the hub location, marked `EST`. Larger displays add a south-to-north profile, sun elevation at forecast time and the observation time. |
| Solar | Current planetary Kp and solar flux. Larger displays add three-hour Kp history, X-ray class, latest flare class and NOAA's radio blackout, solar radiation and geomagnetic storm levels. |

## Reading a launch target

Times use the hub's time zone. The Space Devs supplies the earliest scheduled
launch time. Launches slip, so the countdown is marked `EST`. Only a **Go**
record with minute or second precision gets a countdown. An uncertain
flight shows `--` and its reported status where available. A past target
drops out of the list without implying that liftoff happened. PixelHub
hides the countdown when the schedule goes stale.

## Reading the aurora forecast

Set **Settings → Location**. PixelHub downloads a global grid and chooses
the nearest whole degree locally. No location is sent to NOAA. The displayed
number is the model's 0–100 intensity at that point. It does not predict
whether you can see an aurora from your garden. Daylight, clouds, horizon
and light pollution matter. The chart samples the same longitude from
10 degrees south of home to 10 degrees north. Unknown cells show `--`.

The model usually looks 30–90 minutes ahead. Its forecast time can change
with the solar wind. PixelHub suppresses forecasts over 15 minutes past
their valid time, observations older than two hours and stale snapshots.

## Data and dashboards

Each active view subscribes to one provider. The launch schedule and aurora
grid refresh every ten minutes. Solar shares the existing 15-minute NOAA feed
with **HF conditions**. Identical feeds are shared between displays.
Dashboard state includes `view`, `source`, `fetched_at`, `stale` and
`simulated`. View-specific fields include `remaining_minutes` and
`launches`, `intensity` and `forecast_at`, or `kp`, `kp_history` and `sfi`.
See [data sources](data-sources.md) for limits and terms.
