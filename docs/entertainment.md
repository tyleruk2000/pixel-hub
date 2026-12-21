# Gaming, PC telemetry and Media centre

Choose an app in **Applications**, then select its **Source**. All three
start in **simulated** mode with a visible **SIM** marker. Pick a live
source and save to replace the sample. Check the app preview before
assigning it to a display or adding it to a playlist.

Use **Settings → API credentials** for the exact names below. Start typing
a name to see suggestions. The values are write-only and excluded from
settings backups. Keep the server and displays on a trusted network.
Activity, titles and machine readings are hidden from anonymous dashboard
state feeds, but anyone with access to display pixels can still see them.

## Gaming

![SIM · Game achievements, play time and friends online](images/apps/gaming.png)

Choose **steam** and store the following in API credentials.

| Name | Value |
|---|---|
| `steam_api_key` | Your [Steam Web API user key](https://steamcommunity.com/dev/apikey) |
| `steam_player_id` | Your 17-digit Steam ID |
| `steam_friends` | Optional comma-separated list of up to 99 other Steam IDs. Include only people who requested this sharing. |

The display shows the current game when Steam reports it, otherwise a
recently played game. The ring tracks unlocked achievements. Hours are
total playtime for that title when it appears in the ten recent results.
The online count covers the supplied profiles only. Hidden, missing and
unsupported data can display as `--`. Steam may report a private or
invisible player as offline. PixelHub does not request a full friend list,
avatars or real names.

The `steam-player` provider sends the key in the
[`x-webapi-key` header](https://partner.steamgames.com/doc/webapi_overview/auth)
to [Steam’s public HTTPS host](https://partner.steamgames.com/doc/webapi_overview).
Every five minutes it requests
[GetPlayerSummaries v2](https://partner.steamgames.com/doc/webapi/isteamuser),
[GetRecentlyPlayedGames v1](https://partner.steamgames.com/doc/webapi/iplayerservice)
and, for one game, [GetPlayerAchievements v1](https://partner.steamgames.com/doc/webapi/isteamuserstats).
That is up to 864 calls per continuously active configuration per day
before retries. Data expires after 15 minutes.

[Valve’s terms](https://steamcommunity.com/dev/apiterms) cover key
registration, personal use, privacy and the 100,000-call daily limit.
Use your own key and disclose any nonpublic data handling to participants.
IDs and the key stay in the local credential store. Steam receives IDs
when queried and PixelHub keeps the selected activity and counts in memory.
Steam data is provided as is, without warranty of availability or accuracy.
PixelHub is independent of Valve.

## PC telemetry

![SIM · CPU, GPU and memory gauges with temperatures](images/apps/pc_telemetry.png)

**host** uses the existing shared local host metrics provider. It reports
CPU load, RAM use and disk use for the computer running PixelHub every
30 seconds. Those readings expire after 90 seconds. Use **push** for a
gaming PC or for GPU, FPS and temperature readings. Your sensor software
must supply these values.

## Media centre

![SIM · Now playing with a progress bar and time remaining](images/apps/media_centre.png)

Choose **plex** or **jellyfin**. Store a single credential binding the
server's HTTPS base URL to its token, separated by a vertical bar. For
example, `https://media.example.org/jellyfin|TOKEN`. Use a trusted
certificate. Credentials in URLs, query strings and redirects are rejected.
For a private address, enable **Allow private** in the app. Connections
use PixelHub's existing network guard and a one-megabyte response limit.

| Name | Value |
|---|---|
| `plex_connection` | HTTPS base URL and an authorised Plex access token |
| `jellyfin_connection` | HTTPS base URL and a Jellyfin API token |
| `jellyfin_user_id` | Jellyfin user UUID, required only for **Latest** |

The first reported playback session supplies the title, series, player
status and last reported position. The display never advances a playhead
between reports. **Latest** switches Jellyfin to three recent additions
for the selected user. Plex supports playback only. The app has no media
controls. A server token can grant access to other household members'
sessions, so use it only with their permission.

The `media-server` provider reads [Plex sessions](https://developer.plex.tv/pms/)
at `/status/sessions` with `X-Plex-Token` and a locally stored, random
client identifier. For Jellyfin it sends a
[MediaBrowser authorization header](https://github.com/jellyfin/jellycon/blob/master/resources/lib/jellyfin.py)
to [`/Sessions`](https://github.com/jellyfin/jellyfin/blob/master/Jellyfin.Api/Controllers/SessionController.cs)
or [`/Items/Latest`](https://github.com/jellyfin/jellyfin/blob/master/Jellyfin.Api/Controllers/UserLibraryController.cs).
Sessions refresh every 30 seconds and expire after 90 seconds. Recent
additions refresh every five minutes and expire after 15 minutes.
These are PixelHub’s polling intervals. The cited server APIs give no
universal quota. Use only authorised servers and follow the applicable
[Plex terms](https://www.plex.tv/about/privacy-legal/plex-terms-of-service/)
and your Jellyfin server’s access rules.

## Push your own readings

Create a [push key](custom-sources.md#push-keys-the-easiest-way-to-put-something-on-a-display)
and set **Push key** to its source ID. Keep the secret token in the sending
application. Send a JSON document to `POST /api/push/<source-id>` with
`X-PixelHub-Token` and a suitable lifetime in seconds. For PC telemetry,
a sender reporting every ten seconds might send the following sample.

```json
{"ttl":30,"data":{"cpu_percent":43,"gpu_percent":87,"memory_percent":51,"cpu_c":58,"gpu_c":70,"fps":112}}
```

The other displays accept the same envelope with these example data fields.

| App | Example `data` object |
|---|---|
| Gaming | `{"game":"Alpine Drift","status":"playing","minutes":130,"unlocked":3,"achievements":12,"friends_online":2}` |
| Media centre | `{"title":"Ice Roads","series":"Northern Lights","status":"paused","position_s":22,"duration_s":3600}` |
| Media centre, recent items | `{"status":"latest","recent":["Ice Roads","Signal Hill"]}` |

Optional values may be omitted. Invalid or expired readings never become
sample data. The external API contracts were checked against the linked
documentation. Tests use offline responses and deterministic renderings,
without live account or server credentials.
