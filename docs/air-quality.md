# Air quality

Choose **Air quality** for the selected display and set your location in
**Settings**. To follow a different place on this display, enter both
coordinates in the app settings and optionally give the place a name. The app
sends the coordinates rounded to two decimal places to Open-Meteo. Displays
at the same coordinates share a request every 30 minutes.

![SIM · European air quality index and pollutant concentrations](images/apps/air_quality.png)

Choose the European (**EU**, default) or United States (**US**) index.
These scales have different bands and averaging periods. The number is an
index, without units. The four smaller readings show PM2.5, PM10, nitrogen
dioxide and ozone in micrograms per cubic metre. A 64×32 display shows just
the index and its band. **Sensitive** means unhealthy for sensitive groups
on the US scale.

**EST** identifies a model estimate. **SIM** identifies the offline sample.
Missing values show `--`. Data older than an hour carries an age marker.
The app state includes `aqi`, `index`, `band`, both index values, the four
concentrations, model time, fetch time, units and source labels. Bind a
dashboard value to `pm2_5` to watch fine particles.

The public API is for non-commercial use only. Air quality estimates by
[Open-Meteo and CAMS ENSEMBLE](https://open-meteo.com/en/docs/air-quality-api),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). PixelHub rounds
pollutant values for display and names the published index bands.
