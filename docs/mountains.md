# Mountain conditions

**Always check the full local forecast, official avalanche bulletin and conditions
on the ground.** A weather match only tests two thresholds. The regional maximum
omits terrain, aspect, time-of-day and elevation detail. Neither is a route
assessment or a signal to travel.

![SIM · Estimated summit conditions, gusts and freezing level](images/apps/mountains.png)

## Choose a summit

Open **Applications → Mountain conditions**. Enter the summit name, latitude, longitude
and elevation in metres above sea level. The weather request sends those three
numbers to Open-Meteo. For an offline preview, select **Simulate**. All sample
data carries **SIM**. There are no account keys.

- Temperature and forecast wind are estimates at the start of the current UTC
  hour. Gust and precipitation probability cover that hour. Freezing level is
  altitude above sea level. The display follows metric or imperial units in Settings.
- Wind chill uses the [US National Weather Service formula](https://www.weather.gov/safety/cold-wind-chill-chart)
  only at or below 50 °F with wind above 3 mph. Outside that range it shows `--`.
- Set a maximum gust in km/h, maximum precipitation probability in percent and a
  minimum number of consecutive hours. **WX MATCH** shows the first run of complete
  future hours meeting both limits in the three-day forecast. Missing intervals
  break the run. For example, `18 Dec 14Z +5h` means 14:00 to 19:00 UTC on 18 December.
  The match is independent of any avalanche bulletin.
- **EST** labels the model values. A missing reading, expired forecast or lack
  of a matching window shows `--`. Matrix pages alternate every ten seconds.

## Optional avalanche bulletin

Only the eight Veneto zones below are supported. Find your zone on the
[official AINEVA bulletin](https://bollettini-en.aineva.it/) and select the
matching ID. Selection is independent of the summit coordinates. Leave **off**
for all other areas. This also disables the bulletin request.

| Code | Zone |
| --- | --- |
| IT-34-BL-01 | Agordino, Zoldano |
| IT-34-BL-02 | Ampezzo, Cadore |
| IT-34-BL-03 | Ansiei, Comelico |
| IT-34-BL-04 | Cadore |
| IT-34-BL-05 | Alpago, Cansiglio |
| IT-34-BL-06 | Vette Feltrine, Visentin, Grappa |
| IT-34-VR-01 | Baldo, Lessini |
| IT-34-VI-01 | Altopiano, Pasubio, Carega |

**AV MAX** is the highest published danger rating (1–5) across all elevation
bands and time periods in the active bulletin for the selected zone. **VALID TO**
is its expiry in UTC. If AINEVA's latest document only covers tomorrow, the
app shows `--` until it takes effect. Unknown ratings, missing bulletins and
data over an hour old also show `--`. Never interpret missing information as
low danger. Open the official bulletin to check details and revisions.

## Dashboard data and credits

The state includes metric readings, the matched UTC interval, zone ID, region,
maximum, publication and validity timestamps, and the bulletin URL. Missing data
is null. See [data sources](data-sources.md) for terms.

Weather data by [Open-Meteo.com](https://open-meteo.com/) and regional avalanche
bulletins by [AINEVA](https://bollettini-en.aineva.it/more/open-data), both under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). PixelHub computes wind
chill, filters hourly intervals and summarises each region's maximum.
