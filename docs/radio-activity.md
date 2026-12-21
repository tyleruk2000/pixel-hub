# Radio activity

Open **Radio activity** in **Radio & space**. Select a source in the app
settings, then save it for the display you want to use. Try **Settings →
Data sources → Use simulated data** first. All four views work without a
callsign in simulation and the display says `SIM`.

![SIM · FT8 reception by band and recent spots](images/apps/radio_activity.png)

| Source | What appears on the display | Provider in Data sources |
| --- | --- | --- |
| `ft8` | FT8 receivers that decoded your callsign | PSK Reporter |
| `wspr` | WSPRnet receivers that decoded your callsign | WSPR Live |
| `rbn` | Automated Reverse Beacon Network spots of your callsign | DXSpider · G1FEF |
| `dx` | Public DX spots of stations around the world | DXSpider · G1FEF |

## Connect a live source

1. Choose a source and check its conditions below. Enter **your own amateur
   callsign** in the app settings and save. Leave it blank to keep that
   configuration offline. There is no API key or password.
2. Switch off simulation for the matching provider under **Settings → Data
   sources**. Displays using the same provider may share that setting.
3. Check the status there, then the display. PSK Reporter and WSPR Live
   refresh every ten minutes. DX and RBN start with an empty stream and
   accumulate new spots while connected. It can take time for a receiver
   to report your station.

**Privacy.** Each live source sees your callsign. Dashboard data includes
it, the stations involved and any reported receiver grid squares. Only
share displays with people you trust. Keep the management interface on
a trusted network.

- **PSK Reporter** and **WSPR Live** receive filtered HTTPS queries for your
  callsign. They receive no radio packets from PixelHub. WSPR Live permits
  non-commercial projects only and requires the results to be freely available
  to everyone. Choose another source or use simulation if those terms do not
  fit your use. Never expose the management interface to publish a result.
- **DX and RBN** share one connection for a given callsign to
  [G1FEF's public DXSpider node](https://wiki.dxcluster.org/wiki/How_to_connect).
  **This sends your callsign in plain text.** The client enables automated
  reports with `set/skimmer` after login. The node may remember this setting.
  PixelHub never posts a spot, sends a private message or transmits on the
  air. Do not use another operator's callsign or run competing logins.
  If you need to restore a previous preference, disconnect PixelHub first
  and use `unset/skimmer` in your regular cluster client.

## Read the display

The most recent hour is shown, newest first, with up to 100 spots per view.
Band counts cover those reports. Several receivers can hear one transmission.
`MEASURED` means a receiver reported a decode. `REPORTED` marks DX cluster
notices without the automated receiver marker. The **HF conditions** app
provides separate propagation estimates labelled `EST`.

Times on the spot table are UTC. A missing value appears as `--`. Band names
use the nominal MHz groups supported by WSPR Live. Other frequencies can
still appear on the cluster table without a band name. Signal reports are in
dB when supplied. A receiver grid is a Maidenhead locator. Reports may
include false decodes, duplicates or delays. A quiet screen tells you only
that the feed has no matching recent reports.

## Check your cluster connection

Only the station owner should run this check. Allow outbound TCP to
`dxc.hamserve.uk` on port `7300`. Select `dx`, enter your callsign and go
live as above. Compare a new spot's station, frequency and UTC time with
an independent record from a cluster client. Then select `rbn` and compare
any existing automated spots of your own callsign. A quiet hour is possible.
There is no need to transmit for this check.

Check for a stale indication after a prolonged interruption and recovery
after reconnecting. Repeated connection failures back off for up to 15
minutes. When finished, return the provider to simulation and clear the
callsign if this was only a test.

The HTTP services were checked against live responses on 2026-12-18. The
PSK Reporter query returned an empty set. Tests use example reports to cover
non-empty responses. DX and RBN login, filtering and teardown were checked
with simulated sockets. A live cluster session still needs a station owner.
See [data sources](data-sources.md#radio-activity) for endpoints and limits.
