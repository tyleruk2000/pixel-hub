# An independent Meshtastic gateway

**Design decision, 18 December 2026.** Keep PixelHub's [Meshtastic
app](radio.md#meshtastic) a read-only JSON subscriber. An owner who needs
data from an authorized private channel can run an independent gateway
beside their radio. This document specifies that interface. PixelHub does
not ship the gateway, decode radio packets or collect channel credentials.

![SIM · Stations and received Meshtastic messages](images/apps/meshtastic.png)

## Choose a route

- If the radio supports [MQTT JSON output](https://meshtastic.org/docs/configuration/module/mqtt/)
  and the whole uplink is appropriate for the broker, follow the existing
  [radio setup](radio.md#meshtastic). The upstream docs exclude nRF52 JSON
  support. A JSON uplink is readable by the broker even when radio traffic
  is encrypted.
- If that output is unavailable or too broad, use an independently installed,
  owner-controlled gateway. It receives authorized, already decoded events
  from the owner's radio client. For example, the [official Python client
  documentation](https://python.meshtastic.org/) describes local receive
  events. The gateway maps a permitted subset to ordinary MQTT JSON.
  It can serve any compatible consumer, with no dependency on PixelHub.
- If the only input available is an opaque envelope, leave the source
  unavailable. Never weaken channel protection to obtain JSON.

The [Meshtastic protobuf definitions](https://github.com/meshtastic/protobufs)
and [official Python client](https://github.com/meshtastic/python) are published
under GPL-3.0. Keep their code, generated modules, dependencies, packaging
and release process separate. PixelHub's MIT distribution contains no such
client, decoder or in-process plugin. A separate distributor must review
the terms of its exact dependencies and comply with applicable notices and
source obligations. Treat this as an engineering decision. Seek legal review before redistribution.

## Gateway contract

The proposed gateway should start with no forwarding rules. An owner selects
the receiving radio, permitted source nodes and permitted broadcast channel
in the gateway. Require authorization from the participants whose information
will be displayed. Reject packets with an unknown destination, unknown channel,
private recipient or missing authorization. Exclude direct messages, raw
payloads, text, location and user names from the initial contract. Honour
the sender's MQTT sharing preference. When in doubt, drop the event.

Publish a new JSON object built from permitted telemetry fields to
`<root>/2/json/<channel>/<gateway-id>`. Use a dedicated root such as
`owned/radio`, a fixed channel alias such as `Workshop`, and a single gateway
identifier. The gateway must map allowed channels explicitly. Never interpolate
untrusted topic fragments. Keep channels within 32 ASCII letters, digits,
hyphens or underscores. Never publish to command, downlink, PKI or binary
topics. Use a private broker with TLS and certificate verification.

The following **SIM** fixture is for the offline contract test. It illustrates
`owned/radio/2/json/Workshop/!00000002`. Do not send test traffic to a live
display, which treats incoming MQTT data as real.

```json
{
  "from": 1,
  "to": 4294967295,
  "id": 17,
  "sender": "!00000002",
  "type": "telemetry",
  "payload": { "battery_level": 79, "voltage": 4.05 }
}
```

Use the unsigned node and packet numbers from the event. The broadcast
destination is 4294967295. Preserve the nonzero packet ID so duplicates
through multiple gateways collapse. Omit unknown values. Battery levels
above 100 mean externally powered. A stable node identifier can identify
a participant even without their name. Do not publish it without permission.

Keep the message under 64 KiB. Publish without retention, offline queues or
historical replay. PixelHub dates each event on receipt. Broker connectivity
alone says nothing about the radio, so use the node's last-heard time to
check activity. On disconnect, discard pending events and resume only with
new, authorized readings. Log counts and error categories without payloads.

## Owner acceptance test

1. On a private broker, allow the gateway account to publish only to the
   agreed output topic. Grant a separate PixelHub account read access only
   to `owned/radio/2/json/Workshop/+`. Deny publishing and unrelated topics
   for this account. Use a broker that supports per-topic permissions.
2. In **Settings → MQTT** enter the private broker address, TLS trust and
   subscriber credentials. Test and save the connection. In **Applications
   → Meshtastic** enter root `owned/radio` and channel `Workshop`. An empty
   channel list follows every channel in the root. Disable both text options
   and choose the nodes or detail view. Text visibility affects the display.
   Enforce access at the broker.
3. Compare a new authorized battery reading against the radio client. Check
   the dashboard, event stream and every selected display. No text, private
   messages or locations should cross the gateway boundary. Confirm that a
   second channel is excluded at the gateway and denied by broker permissions.
4. Stop the gateway. Confirm that last-heard age increases and restarting it
   does not replay old data. To withdraw access, revoke both broker grants,
   stop the publisher, clear any retained data and remove the app assignment.

The [MQTT integration reference](https://meshtastic.org/docs/software/integrations/mqtt/)
and upstream licences were checked on 18 December 2026. The offline test
`tests/test_meshtastic_gateway.py` feeds the example into PixelHub's actual
consumer and checks subscription scope, deduplication, absence of extra data
and rejection of the binary topic. Radio, broker ACLs and a live external
gateway still need owner validation.
