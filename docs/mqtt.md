# MQTT and Home Assistant

Everything on this page is set in the web UI under **Settings → MQTT** and
**Settings → Home Assistant**, and stored in the SQLite database. Passwords and
tokens are credentials (Settings → API credentials): write-only, never in
backups, never sent to display clients.

## Install

MQTT support is an optional extra so a plain install stays small:

```sh
pip install 'pixelhub[mqtt]'      # the client (paho-mqtt)
pip install 'pixelhub[broker]'    # also the bundled broker (amqtt)
```

On a Raspberry Pi, add `--with-mqtt` to your
[installer command](raspberry-pi.md#3-install-pixelhub) for a client, or
`--with-broker` for both. Enable MQTT in Settings after installation.

The Docker image includes both. Without them the settings page says
"not installed" and everything else works. Home Assistant needs no extra.

## Connecting to your broker

Host, port, username, password (stored as the credential `mqtt.password`),
TLS with an optional CA certificate (PEM) or, for a self-signed broker you
control, no certificate check, client id (default `pixelhub-<instance>-<id>`),
keepalive. **Test connection** connects once with what is in the form, using
its own client id, and says what happened ("broker refused: Not authorized",
"connection refused", "certificate not trusted", …).

The client is `paho-mqtt` 2.x with its network loop in its own thread, bridged
to asyncio; see ADR-16 in [architecture.md](architecture.md) for why. After a
lost connection it retries after 1 s, 2 s, 4 s … up to 60 s (with jitter) and
re-subscribes. Subscriptions are shared: ten tiles on one topic are one
subscription at the broker.

### Values and freshness

Each topic's newest message is kept in memory (at most 512 topics, 64 KB per
message; larger messages are counted and dropped). A payload that parses as
JSON is JSON (`21.5`, `{"value": 21.5}`), anything else is text. A topic's
value is stamped with the time PixelHub received it and goes **stale** after
*Values are stale after* (default 15 minutes): tiles grey it out and the frame
says `DATA 20M OLD`. While the broker is unreachable the value stays until it
is stale; nothing is ever made up. A retained message counts as received when
it arrives, so a retained value that is days old looks fresh at first: publish
with a timestamp if that matters to you.

### Streams for apps

Tiles show the newest value of a topic. Apps that need every message on a
wildcard filter (the Meshtastic and MeshCore apps, plugins) use
`ctx.watch_topics(filter)` on the same connection; each filter is subscribed
once however many apps watch it, binary payloads are available to them as bytes,
and nothing is delivered while MQTT is simulated. See
[plugins.md](plugins.md#mqtt-streams-every-message-on-a-topic-filter).

### Topic inspector

With MQTT connected, the inspector subscribes to a pattern (`+` is one level,
`#` the rest) and lists the newest message on up to 50 topics. It stops two
minutes after the page stops asking. Use it to find the topics and payload
shapes for tiles.

## The bundled broker

For homes without a broker: one switch runs an MQTT 3.1.1 broker
([amqtt](https://github.com/Yakifo/amqtt), MIT) inside PixelHub.

- **Off by default.** Listens on `127.0.0.1:1883` until you choose *My local
  network*.
- **Authentication always on** for the network: username (default `pixelhub`)
  and a password stored as the credential `mqtt.broker.password`, generated
  when you first turn the broker on; **New password** shows a new one once.
  Anonymous clients are possible only while listening on localhost.
- **Nothing on disk.** No persistence plugin: retained messages and sessions
  are lost on restart, and the SD card is never written. No `$SYS` tree,
  at most 32 connections.
- PixelHub's own client connects to it when *Broker* is *The broker bundled
  with PixelHub*.
- Status: listening address, connected clients, messages per second.

**Why amqtt, and its limits.** Evaluated on 2026-11-29 with 0.12.2 (released
2026-11-13; releases monthly since mid-2026; Python 3.10–3.14 classifiers,
MIT): it passed retained messages, last will, wrong password and anonymous
refusal, broker restart, and 5 000 messages in about 1.2 s with paho clients
on Python 3.11 and 3.13 with warnings as errors. Importing it adds about 8–11
MB of memory, running it 1.5–3 MB plus traffic. One problem was found: on
Python 3.12+ `Server.wait_closed` waits for open connections and amqtt's
shutdown could hang; PixelHub drops client connections first and bounds the
shutdown to 5 s. Its dependencies are heavier than it needs (typer, rich,
argon2 for its own CLI and password files; `websockets` pinned exactly),
which is why it is a separate extra. For a busy installation (hundreds of
clients, MQTT 5, bridges, persistence) run Mosquitto instead:

```yaml
# compose.yaml, next to the pixelhub service
  mosquitto:
    image: eclipse-mosquitto:2
    ports: ["1883:1883"]
    volumes:
      - ./mosquitto.conf:/mosquitto/config/mosquitto.conf:ro
      - ./passwd:/mosquitto/config/passwd:ro
# mosquitto.conf:
#   listener 1883
#   allow_anonymous false
#   password_file /mosquitto/config/passwd
```

When PixelHub itself runs in Docker and you use the bundled broker from other
devices, publish its port too (`-p 1883:1883`) and choose *My local network*.

## Publishing PixelHub's state

*Publish state* (off by default) publishes under `<base topic>/<instance>`,
default `pixelhub/main`:

| Topic | | Payload |
|---|---|---|
| `pixelhub/main/status` | retained | `online`; `offline` as the last will and on a clean stop |
| `pixelhub/main/app` | retained | app id on the main display |
| `pixelhub/main/brightness` | retained | 0–100 |
| `pixelhub/main/event` | | *Publish events*: JSON of every event (`source`, `kind`, `title`, …, `outcome`) |

### Commands (off by default)

With *Accept commands* on:

| Topic | Payload | Does |
|---|---|---|
| `pixelhub/main/set/app` | `weather` | Show now (a pin, exactly like *Show now*); only enabled apps |
| `pixelhub/main/set/brightness` | `40` | Set the display brightness setting |
| `pixelhub/main/set/event` | `{"kind": "doorbell", "title": "Front door", "priority": "high"}` | Raise an event, validated like `POST /api/events` (source is `mqtt`) |
| `pixelhub/main/set/action` | `timers/start` | Run an app action (`<app>/<action>`, the app's buttons; only enabled apps). Refused actions are logged |
| `pixelhub/main/notify` | `Dinner is ready` | Raise `mqtt`/`notify` with that title |

Events go through the owner's triggers with their cooldowns, caps and quiet
hours, like any other. All commands share a rate limit (burst 5, then 1 per
second); invalid or retained commands are ignored and logged.

**Trust.** Anyone who can publish to the broker can then change what the
display shows and raise alerts on it. Use broker credentials and topic ACLs,
and do not turn commands on with an anonymous, network-wide broker.

### Home Assistant MQTT discovery

*Home Assistant discovery* publishes one retained device-based discovery
message (verified against home-assistant.io's MQTT integration and its select,
number and notify platforms) at
`homeassistant/device/pixelhub_<instance>/config`: a device *PixelHub main*
with availability on `…/status` and

- with commands on: **App** (`select`, options = enabled apps), **Brightness**
  (`number`, 0–100, slider) and **Message** (`notify`, sends to `…/notify`);
- with commands off: **App** and **Brightness** as read-only `sensor`s.

It is published again when Home Assistant announces itself on
`homeassistant/status`, and removed (an empty retained message) when you turn
discovery off.

## Victron Venus OS

Venus OS (via `dbus-flashmq`) publishes `N/<portal id>/<service>/<instance>/<path>`
with JSON payloads `{"value": …}`, and stops 60 s after the last keepalive.
Set the **Victron portal id** (Venus OS: Settings → VRM online portal → VRM
Portal ID) and PixelHub publishes `R/<portal id>/keepalive` every 30 s: an
empty payload after each connect (asking for a full republish) and then
`{"keepalive-options": ["suppress-republish"]}`. The tile preset *Energy
(Victron Venus OS)* uses `system/0` summary paths such as `Dc/Pv/Power`,
`Dc/Battery/Soc` and `Ac/Grid/L1/Power`; which exist depends on your
installation, so check with the topic inspector (`N/+/system/0/#`). No Victron
hardware was available when this was written: the topic structure and
keepalive follow the dbus-flashmq README, not a recording.

## Home Assistant (REST and WebSocket)

Settings → Home Assistant: the base URL (e.g. `http://homeassistant.local:8123`),
*It is on my local network* (the SSRF guard otherwise allows only public
addresses), and a long-lived access token (profile → Security), stored as the
credential `homeassistant.token`.

- PixelHub follows only the entities tiles use, with the WebSocket API's
  `subscribe_entities` (auth with `auth`/`auth_ok`, compressed states,
  `ping` every 30 s). A pong re-stamps the followed states, so a sensor that
  has not changed for hours is still current; values go stale about 100 s
  after the connection is lost.
- If the WebSocket cannot be used but REST answers, the entities are polled
  (`GET /api/states/<entity>`, every 30 s) for ten minutes, then the
  WebSocket is tried again. A rejected token is an error, not a fallback.
- The entity picker searches `GET /api/states` (cached for a minute).
- The address is resolved and checked once per connection and the socket
  connects to that address (TLS still checks the host name), so DNS
  rebinding cannot redirect the token.
- A tile's value is `{"state": "21.5", "attributes": {...}, "last_changed": ...}`:
  `state | number` for a sensor, `attributes.temperature` for an attribute.

Tested against a fake server that follows the documented protocol; no real
Home Assistant was available.
