# Transport displays

Choose a screen in the header, then open **Applications**. Use **Save for this
display** to give one room its own station or stop. Credentials and the modes
in **Settings → Data sources** apply across the hub. **SIM** marks sample data.

## UK rail departures

1. Enter a three-letter station code in **Stations**. Try `WNT` for Wandsworth
   Town. Set **Walk minutes** to hide departures you would miss, then save.
2. For an offline board choose **Settings → Data sources → Rail Data Marketplace
   departures → Simulated**. No key is needed. All displays using this source
   will show example trains marked **SIM**. Sample delays and cancellations
   do not trigger alerts.
3. For live departures subscribe to **Live Departure Board** on
   [Rail Data Marketplace](https://raildata.org.uk/). Open **UK rail departures
   → Set up rail API key** and save the product's consumer key as
   `rdm_ldb_api_key`. Choose **Live** for this source in **Settings → Data sources**.

Use **Automation** for scheduled departures or choose the app under
**Overview → Quick controls** on a new virtual display.

![Simulated King's Cross departures with an eight-minute delay, platform number and calling points for the next Edinburgh train](images/apps/uk_rail.png)

Times use UK local time. Up to four stations can take turns, with at most
nine services per board. Arrivals require a separate [product URL and
key](data-sources.md#uk-rail-departures). To show trains only on weekday
mornings, select **Automation → Morning trains** and **Save and apply**.

## TfL status and arrivals

Leave **Show status** on for line disruptions. Add line IDs such as `victoria`
to **Favourite lines**. For arrival countdowns, enter up to six TfL StopPoint
IDs in **Stops**, such as `940GZZLUOXC` for Oxford Circus. **DUE** means less
than a minute remains.

![Simulated TfL board with a partial Victoria line closure and severe delays on the Central and District lines](images/apps/tfl.png)

Live TfL data works without a key. An optional `tfl_app_key` raises the request
limit. Choose **Live** or **Simulated** separately for `tfl-status` and
`tfl-arrivals` in **Settings → Data sources**. See [how to find a stop
ID](data-sources.md#tfl-status-and-arrivals).

## Transit departures

Leave **Source** on **Demo** for an offline board. For live Boston departures
choose **MassDOT** and enter **Stop ID** `70076` for Park Street toward Alewife.
No key is needed. Use the boarding platform's exact ID from `stops.txt`,
including any leading zeros.

![Simulated Market Square departures with estimated times for routes 8 and 15 and a cancelled route 22](images/apps/gtfs.png)

**Custom** accepts a public HTTPS GTFS Realtime TripUpdates feed without
credentials or query strings. Add a matching timetable ZIP or set the agency
time zone. **EST** marks a prediction. The board shows only reported departures
and clears predictions over two minutes old. See [feed requirements and
limits](data-sources.md#gtfs-realtime-transit-departures).
