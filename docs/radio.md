# Amateur and mesh radio apps

In **Radio & space**, **APRS**, **Meshtastic** and **MeshCore (experimental)**
show local stations and mesh traffic. [Radio activity](radio-activity.md) shows
reception reports and DX spots. **HF conditions** estimates propagation from
space weather.

> **Receive-only, always.** None of these apps transmits, publishes to a mesh,
> sends a downlink or injects packets. The APRS-IS client sends exactly one
> line, its login with the receive-only passcode `-1`, and then only reads. The
> KISS client never writes to the TNC. The mesh apps subscribe to MQTT topics
> and never publish. A licence is needed to transmit, not to listen, but APRS-IS
> asks for your own callsign as the login, so the APRS app requires one.

Everything is configured in the web UI (each app's settings form); there are no
API keys. Every app has a simulated source, so you can try them without a radio
(Settings → Data sources → use simulated data).

## APRS

![SIM · Nearby APRS stations with distances and a bearing plot](images/apps/aprs.png)

Screens (`screens` setting, in rotation):

| Screen | Shows |
|---|---|
| `stations` | Stations heard within the range, newest first: a small class glyph (vehicle, person, home, digipeater/iGate, weather, aircraft, boat, object), callsign-SSID, distance, compass bearing from home, age; the footer names the path of the newest (`VIA M0DIG-1 IG M0IGT-10`). Five rows per page at 128x64, three at 64x32 (the glyph becomes the callsign's colour) |
| `messages` | Messages addressed to your callsign (any SSID) and, if enabled, bulletins and announcements, two per page |
| `weather` | The nearest weather stations, one per page: temperature, wind, gust, humidity, pressure, rain in the last hour |
| `tracker` | Your own SSIDs and the watch list: when and where last heard, path, speed and course, Mic-E status, altitude |
| `map` | A radar of the stations around home with range rings, the farthest station and packets per minute over the last hour |

E-paper and colour screens get one native page: a station table (distance,
bearing, age, path), a map with range rings and labels, and your messages.

**Sources.** *APRS-IS* (default): a Tier 2 server, `rotate.aprs2.net:14580`,
with a server-side filter built from your settings: `r/<lat>/<lon>/<km>`
around home (5-300 km), `g/<CALL>*` for messages to you, `b/...` for the watch
list, plus an optional advanced filter term. *KISS*: a TNC on your network
(Direwolf's `KISSPORT`, 8001 by default), decoded locally; the address goes
through the SSRF guard with the LAN opt-in.

**Settings you must make.** Your callsign, and your location (Settings →
Location) for distances, the range filter and the map. `login_ssid` (default
`PH`) is appended to your callsign for the login (`M0ABC-PH`): APRS-IS logins
must be unique, so pick an SSID none of your own stations or iGates uses.

**Events** (Automation page): `aprs.message` (a new message to you, high
priority, the text as detail), `aprs.station_new` (a station heard for the
first time since the app started, low), `aprs.watch_heard` (a watch-list
station heard again after 30 minutes or more).

**The parser** is PixelHub's own (`providers/aprs_packet.py`, written from the
APRS Protocol Reference 1.0.1): uncompressed and compressed positions with
course/speed, altitude and position ambiguity; Mic-E (position, course, speed,
message type, altitude); objects and items (including killed ones); weather in
positioned, compressed and positionless reports; messages, acks, bulletins and
announcements; status; basic telemetry; third-party (`}`) packets. Anything else
is kept as "other" and not shown. `aprslib` was not used: it is GPL-2.0.

The compressed-position constants are 380926 and 190463, as in the published
1.0.1 specification and Direwolf; the 1.0.1g draft's worked example used 380972
and 190486, so that example decodes about 0.005° off.

**Behaviour on the wire.** Connect (15 s timeout) to an address that passed the
SSRF guard, wait for the server's `#` banner, send the login line, read lines of
at most 512 bytes. `#` lines are server comments; aprsc sends one every 20 s
and PixelHub re-stamps the data with each, so the picture stays fresh on a quiet
day. 90 s without a byte counts as a dead link: reconnect after 30 s, doubling
to 10 minutes (with jitter). Station table at most 300 entries (least recently
heard dropped), 60 messages; numbered message retries are shown once. The
TLS port some servers offer is not used (no credentials are sent; the
passcode is `-1`).

**Verified** 2026-11-29 against aprs-is.net ("Connecting to APRS-IS",
"Server-side filter commands", "APRS-IS Servers", "Server Design"), aprsc's
configuration documentation and source (keepalive 20 s), the APRS 1.0.1
specification (TAPR copy) and Direwolf's decoder for the compressed constants.
**Not live-tested**: raw TCP to APRS-IS was blocked from the build environment.
Tests use the specification's example packets, hand-built packets and fake
sockets (`tests/fixtures/aprs_spec_examples.txt`).

## Meshtastic

![SIM · Stations and received Meshtastic messages](images/apps/meshtastic.png)

Screens: `nodes` (short name, last heard, SNR, hops, battery; favourites in
amber; paged by last heard), `messages` (sender → channel or recipient, wrapped
text, age), `summary` (nodes online within *N* minutes, messages per hour over
24 hours, best DX: the farthest node with a position), `detail` (each favourite
in turn: battery and voltage, environment telemetry when present, SNR and hops,
channel utilisation, air time), `map` (nodes around home on range rings
chosen to fit the farthest). One native page for e-paper and colour.

**Source: your MQTT broker.** Configure Settings → MQTT, then on the gateway
node (the one connected to your broker) enable the MQTT module with **JSON
output enabled** ("JSON enabled" in the MQTT module settings) and uplink
enabled on the channels you want to see. The firmware then publishes every uplinked packet to
`<root>/2/json/<channel name>/<gateway id>` (root `msh/<REGION>`, e.g.
`msh/EU_868`); PKI direct messages go to `…/2/json/PKI/<gateway>`. Set the app's
`root_topic` to the same root and optionally list channels. JSON is not
available on nRF52 boards (RAK4631, T-Echo…) unless the firmware was built with
`NRF52_USE_JSON`: use an ESP32 node as the gateway.

**Privacy.** Direct-message text is hidden by default (the screen says that a
message arrived and from whom); channel messages are shown. Both are settings,
applied to the screens, `state()` and event details alike.

**Events:** `mesh.message` (every message, or only those mentioning your
`mention` text, or only on `event_channel`; direct messages always count; high
priority for direct messages), `mesh.node_new`, `mesh.node_lost` (a favourite
not heard for `lost_minutes`), `mesh.battery_low` (a favourite at or below
`battery_low` and not externally powered).

**Field meaning** (firmware `MeshPacketSerializer.cpp`, protobufs
`telemetry.proto`): `battery_level` 0-100, above 100 means powered (shown as
`PWR`); SNR and RSSI belong to the last hop into the gateway, so they are kept
only for nodes heard directly (`hops_away` 0). The same packet uplinked by two
gateways is counted once (by sender and packet id). At most 200 nodes and 40
messages are kept.

**Deliberately not implemented:**

- The SDK supports raw MQTT subscriptions. PixelHub keeps binary envelopes,
  channel keys and GPL components outside the server. An independently
  installed [owner-managed gateway](meshtastic-gateway.md) can supply a
  limited JSON feed through a private MQTT broker.
- Direct HTTP or TCP access to a radio remains outside this integration.

**Verified** 2026-11-29 from meshtastic/firmware (`src/mqtt/MQTT.cpp`,
`src/serialization/MeshPacketSerializer.cpp`), meshtastic/protobufs
(`config.proto` roles, `telemetry.proto`) and meshtastic.org's MQTT
integration page. **Not live-tested** (no gateway); the fixture
`meshtastic_json_documented_shape.jsonl` is composed from those sources and
labelled as such.

## MeshCore

![SIM · Experimental MeshCore node map and messages](images/apps/meshcore.png)

**Status: experimental, limited to what could be verified.** MeshCore
(github.com/meshcore-dev/MeshCore, MIT) has no stable, documented read-only feed
of decoded mesh traffic today. What was evaluated on 2026-11-29:

| Interface | Finding | Used |
|---|---|---|
| Companion radio protocol (BLE, serial, TCP) | docs.meshcore.io/companion_protocol: "still in development, some information may be inaccurate", firmware v1.12+; BLE only documented (no TCP/serial framing); reading messages means `SYNC_NEXT_MESSAGE`, which takes messages off the device's queue: a display would steal them from your phone | No |
| `meshcore` Python library (meshcore_py, MIT, Python >= 3.10, 2.3.20 released 2026-11-28) | Maintained but fast-moving; pulls in bleak, pycryptodome, pyserial-asyncio-fast; same queue problem as above | No |
| `meshcoretomqtt` (Cisien, MIT) | Publishes a repeater's packet log (needs a firmware build with packet logging) to `meshcore/{IATA}/{PUBLIC_KEY}/packets` as JSON with `raw` hex, `SNR`, `RSSI`, `hash`, `origin`; read-only by nature | **Yes** |
| MeshCore packet format (`docs/packet_format.md`, `docs/payloads.md`) | Header, transport codes, path, payload types; the node advert payload in full; little-endian | **Yes** |
| LetsMesh analyzer, Home Assistant integration | Third-party services/brokers with their own auth tokens; not a local source | No |

The app therefore reads `meshcoretomqtt` messages from your broker (`root_topic`
default `meshcore`, optional IATA filter), decodes the packet header and path
and **node adverts** (name, kind: chat, repeater, room server, sensor; position;
hop count; SNR/RSSI at your repeater when heard directly), and **counts**
messages by channel hash. Message contents are encrypted and are never read;
signatures are not verified, so a forged advert would appear as heard. Screens:
`nodes`, `messages` (counts and channel hashes only), `summary`, `map`
(`detail` is available but MeshCore adverts carry no telemetry). **Not
live-tested**: test packets are built byte for byte from the documented format.

## Radio activity

![SIM · FT8 reception by band and recent spots](images/apps/radio_activity.png)

[Choose a source and set up your callsign](radio-activity.md) to see where
FT8, WSPR or Reverse Beacon Network receivers heard your station in the last
hour. These views say `MEASURED`. The DX cluster view shows public spots
for all calls, labelled `REPORTED`. You can try all four in simulation.

DX and RBN share a plain-text connection to G1FEF's DXSpider node. The client
sends your callsign and the command `set/skimmer` to enable receiver reports.
It never posts spots. WSPR Live permits non-commercial use only and requires
results to be freely accessible to everyone.

## MQTT streams

The SDK's `ctx.subscribe_source(MqttRef(topic))` delivers the newest value of
one exact topic, which is right for tiles. Mesh gateways publish a stream across
wildcard topics, so the mesh apps use the public `ctx.topic_link()` (the same
connection behind `ctx.watch_topics`, see [plugins.md](plugins.md#mqtt-streams-every-message-on-a-topic-filter)):
they declare `mqtt` in `required_providers` and their providers watch the
gateway's filters on PixelHub's shared client. Raw payload bytes are available
(`raw=True`), so the Meshtastic protobuf topic could be read later; PixelHub
does not decode protobuf.
