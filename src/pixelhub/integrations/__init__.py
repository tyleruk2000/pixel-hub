"""Owner-configured live data: MQTT (client, bundled broker, state bridge), Home
Assistant, and custom sources (HTTP JSON, RSS/Atom, webhooks, local files).

Everything here is configured in the web UI and stored in SQLite; see
docs/mqtt.md and docs/custom-sources.md. Optional libraries (``paho-mqtt``,
``amqtt``) are imported lazily, so a plain install runs without them and the UI
reports "not installed".
"""
