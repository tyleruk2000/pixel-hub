# Journey tracker

Choose **Applications → Journey tracker**, select a mode and enter one target. **Simulate** shows a labelled offline trip without contacting any service. Turn it off for your own reports.

![Simulated road trip from Bristol to Brighton with a position marker, 42% progress and an estimated arrival time](../tests/golden/journey_road_800x480.png)

| Mode | Target | What to set up |
| --- | --- | --- |
| Flight | Exact ADS-B callsign, registration or ICAO hex address | Set a location in Settings. Leave **Source ID** blank to use adsb.lol. |
| Train | Scheduled departure in UK local time, such as `08:15`, or a service ID | Enter a departure station code such as `WNT`. Add the Rail Data Marketplace key in Settings as `rdm_ldb_api_key`. Leave **Source ID** blank. |
| Ship | Vessel MMSI, including all digits | Select your [AIS-catcher custom source](radars-sports.md). |
| Road | Trip ID matching your report | Select a custom JSON source as described below. |

The flight search sends the configured location to adsb.lol and checks up to 400 nearby aircraft within 250 nautical miles. Coverage depends on the receiver network. A passenger flight number may differ from the transmitted callsign. The UK rail lookup follows a departure on the current station board, which has at most nine services. It can show a platform, an estimated departure or a cancellation. Once a flight leaves coverage or a train leaves the board, it may disappear. A missing or ambiguous service shows **No match**. For end-to-end updates, supply your own trip reports.

An AIS source can report multiple ships. The tracker selects the latest valid message for the chosen MMSI. An absent speed is unknown. A stationary vessel can report zero. See [data sources](data-sources.md) for coverage, credentials, licensing and rate limits. Use this display for information only. Never rely on it for navigation.

## Follow your own trip

All four modes accept a [custom source](custom-sources.md) containing one JSON document. Select an HTTP JSON source, local JSON file or webhook under **Source ID**. For a webhook, use its private token to send the full document to `POST /api/hooks/{id}`. Keep the token outside the app settings. Use a separate source for each independent trip.

```json
{
  "id": "coast",
  "observed_at": "2026-12-20T10:30:00Z",
  "status": "En route",
  "origin": "Bristol",
  "destination": "Brighton",
  "position": [51.07, -1.79],
  "progress": 42,
  "eta": "2026-12-20T11:42:00Z",
  "detail": "A36"
}
```

Set **Target** to `coast` for this example and replace the timestamps with current reports. The required fields are `id`, `observed_at` with time zone and `status`. Omit unknown optional fields. The tracker uses the reported latitude and longitude, completion percentage from 0 to 100 and estimated arrival as supplied. It never moves the marker between reports. The LED layout prioritises destination and status. Larger screens show a regional map when coordinates are available. Expired sources and observations older than ten minutes carry a stale marker.

Selected locations, trip details and identifiers appear on screens and in dashboard state. Only use data you have permission to share, and choose a trusted display. To use a private source instead of the public flight lookup, select the source before saving the flight target.

## Sports match centre

Open **Applications → Sports match centre**. Select a league or follow the [custom scoreboard format](radars-sports.md). Use **Team** to focus on one club. The board shows a countdown during the last 24 hours before a scheduled start. Once the start passes it waits for a score update. OpenLigaDB interim scores remain labelled **Reported**. They can arrive late.

![Simulated goal celebration showing North leading 2–1](../tests/golden/sports_goal_800x480.png)

**Celebrate goals** shows eight seconds of confetti on LED and colour displays when a team's score rises by one and the other team's score holds. The app compares consecutive, fresh, known scores for the same live or reported fixture. Initial scores, stale feeds, ambiguous fixtures, large jumps and corrections down do not trigger a celebration. A correction up by one is indistinguishable from a goal. Disable celebrations for other sports. Paper keeps the updated scoreboard without animation.
