# Now playing

In **Applications → Now playing**, select the source for this display. Choose
**simulated** for an offline **SIM** track. Select a local player you control
and only show material you have permission to use.

![SIM · Record, track title and elapsed playback time](images/apps/music.png)

## Connect a local player

Set up **Settings → Home Assistant** and select **homeassistant** in the app.
Enter your local player's entity ID, such as `media_player.studio`. The
app reads the player state, track, artist, album and reported position and
duration. It never sends controls, retrieves album URLs or follows proxy
links. The record illustration is original PixelHub artwork.

The time is the player's last reported position. It changes when the player
reports an update. Missing readings show `--`. Stopping playback or losing
the feed clears the track. E-paper updates can lag a change of track.

## Send your own track and pixel cover

Create a dedicated **Push key** in **Settings → Custom sources**. Leave
display control and notifications off. In **Now playing**, choose **push**
and enter the key ID. Your local player or automation sends a complete
[push document](custom-sources.md) to `POST /api/push/{id}` with its
`X-PixelHub-Token` header. Keep that token out of URLs and display settings.
Here is an example of the format for your own track and illustration.

```json
{
  "ttl": 45,
  "data": {
    "status": "playing",
    "title": "High Tide",
    "artist": "Paper Atlas",
    "album": "Sea Glass",
    "position_s": 61,
    "duration_s": 208,
    "cover": {
      "palette": ["#181c34", "#fcca56", "#f46c55", "#80e3d0"],
      "rows": [
        "00000000", "00011000", "00111100", "00111100",
        "22200222", "32222223", "03333330", "00000000"
      ]
    }
  }
}
```

Use `playing`, `paused`, `buffering`, `idle` or `off`. Only status is required.
Repeat the reading before its TTL expires and send `{"data":{"status":"idle"}}`
when playback stops. Use a 1–32 pixel square grid. Each hexadecimal digit
selects one of up to 16 RGB colours in order, starting at 0. Use original
artwork. Omit `cover` for the illustrated record. Remote images and file
paths are unsupported.

## Service limits

There is no direct Spotify or Last.fm connection. Both require service-specific
attribution and links. Last.fm also requires a Pro account for this use and
separate rights to images. Keep service-provided metadata and artwork out of
these local inputs. See [data sources](data-sources.md) for primary references.
