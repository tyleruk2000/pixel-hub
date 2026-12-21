# Fitness

**Applications → Fitness** shows your imported week, up to three recent sessions and an
optional race countdown. Set a weekly distance goal in kilometres and a time
goal in minutes. Zero hides a goal. Distances on the display follow the hub's
unit preference. Set a race name and date (`YYYY-MM-DD`) to count down calendar
days in the hub's time zone. The race reads **TODAY** on the day and disappears
afterwards. This works without importing anything.

![SIM · Weekly activity totals and recent sessions](images/apps/fitness.png)

Turn on **Simulate** for an offline preview labelled **SIM**. Matrix displays
alternate totals and recent activities every ten seconds. A native page keeps
the totals, goals and most recent activities together.

## Bring in your own Strava activities

1. In **Settings → Custom sources**, create a push key such as `training`.
   Leave action and notification access off. Set the stale interval to 604800
   seconds if you want the import visible for a week. Copy the secret once.
2. In **Fitness**, enter only the push key ID, switch off **Simulate** and save.
3. Use [Strava's TCX export](https://support.strava.com/en-us/articles/15401919-how-do-i-export-my-strava-data)
   to download your own activities. This option requires GPS data, so some indoor
   activities may have no TCX export. Put the individual files you want to count
   together on your own computer.
4. From the repository, run the [importer](../tools/fitness/import_tcx.py) with
   Python 3.11 or later. This example assumes the hub runs on the same computer.
   For another machine use the hub's HTTPS address. Enter your push token at
   the hidden prompt.

   ```sh
   python3 tools/fitness/import_tcx.py http://127.0.0.1:8080/api/push/training activities/*.tcx
   ```

Each import **replaces** the last one. Include the whole week's files on
every run. Imports expire on restart or after seven days, and the push key's
stale interval can hide them sooner. The app sums lap distance and duration
from the supplied files only. Strava's moving time and complete account totals
can differ. The week starts Monday at midnight in the hub's time zone. Missing
or invalid sessions show `--`. Older activities can still appear under Recent.

The importer accepts 1–80 distinct TCX v2 activities in UTF-8, up to 32 MiB per
file. It groups identical copies by their start timestamp. Conflicting records
at the same instant, malformed files and multisport containers are rejected.
The app recognises Run, Ride and Other. It receives only the sport, UTC start,
metres and seconds. Track points, routes, device IDs, heart rate, personal
names and notes stay on the local computer. Use a private hub and displays
you control because activity timing can still be sensitive.

There is no Strava login, live account sync or Strava API token. PixelHub does
not have a per-athlete audience check for shared displays. The [Strava API
Agreement](https://www.strava.com/legal/api) restricts API data to the athlete
who provided it. This workflow processes files you export and choose to import.
