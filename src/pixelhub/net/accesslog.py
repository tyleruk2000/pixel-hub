"""Quiet access logging: successful health checks and device polls are not logged.

Devices poll every few seconds and monitoring probes ``/api/health``; logging each
success buries everything else. Errors (status 400 and up) are still logged.
"""

from __future__ import annotations

import logging

from pixelhub.devices.protocol import BASE_PATH

QUIET_PATHS = ("/api/health",)
QUIET_PREFIXES = tuple(
    f"{BASE_PATH}/{name}" for name in ("frame", "status", "config", "pairing/", "info")
)
CLIENT_ERROR = 400


class QuietAccessFilter(logging.Filter):
    """For the ``uvicorn.access`` logger, whose records carry
    ``(client, method, path, http_version, status)`` as ``args``."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) < 5:  # noqa: PLR2004
            return True
        path, status = str(args[2]).split("?", 1)[0], args[4]
        if isinstance(status, int) and status >= CLIENT_ERROR:
            return True
        return not (path in QUIET_PATHS or path.startswith(QUIET_PREFIXES))


def install() -> None:
    logging.getLogger("uvicorn.access").addFilter(QuietAccessFilter())
