"""HTTP layer: REST, WebSocket and static UI. Contains no rendering or app logic."""

from pixelhub.api.app import create_app

__all__ = ["create_app"]
