# Formula 1 (unofficial)

Choose a screen, open **Applications → Formula 1 (unofficial)** and select
the pages to rotate under **Screens**. Try the race countdown and timetable
on a desk clock, or put the driver and constructor standings on a larger
display. **Page seconds** controls how long each page stays up.

![Simulated driver standings with three-letter driver codes and points](images/apps/f1.png)

## Replay a session

Choose a season, round and race or sprint. Leave the season and round empty
for the latest completed race. Save the selection and use the app controls
to start playback, adjust speed or pause. Changing session stops a replay.

- Choose **Interval** to see the gap to the car ahead or **Leader** for the gap to first place.
- Set **Map every** to zero to skip the map. Turn off **Car dots** to avoid the session location download, which can be around 50 MB for a race.
- Set **Session alert minutes** to raise an event before a session. Use [Automation](automation.md) to decide whether it can interrupt this screen.

## Live timing

Season pages and historical replays work without a paid login. Live timing
requires an OpenF1 subscription. Store `openf1_username` and `openf1_password`
under **Settings → API credentials** before enabling **Live timing**.
The paid connection still needs account verification. See the [data sources
and usage terms](data-sources.md#formula-1-unofficial). PixelHub is independent
of Formula 1 and the FIA.
