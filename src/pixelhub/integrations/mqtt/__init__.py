"""MQTT: the client connection, topic providers, the bundled broker and the state bridge."""

from importlib.util import find_spec


def client_available() -> bool:
    """True if ``paho-mqtt`` is installed (``pixelhub[mqtt]``)."""
    return find_spec("paho") is not None and find_spec("paho.mqtt") is not None


def broker_available() -> bool:
    """True if ``amqtt`` is installed (``pixelhub[broker]``)."""
    return find_spec("amqtt") is not None
