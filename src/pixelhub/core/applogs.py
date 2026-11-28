"""Recent log lines per app, captured from the standard ``logging`` tree into small rings."""

from __future__ import annotations

import logging
from collections import deque
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable

LINES_PER_APP = 100
MAX_MESSAGE = 500


class LogLine(BaseModel):
    at: datetime
    level: str
    message: str


class AppLogs(logging.Handler):
    """A handler that keeps the last ``LINES_PER_APP`` records of each app.

    A record belongs to an app if it carries ``extra={"app_id": ...}`` (the
    engine logs this way) or comes from the app's module or a submodule of it
    (``logging.getLogger(__name__)`` inside a plugin).
    """

    def __init__(self, module_of: Callable[[], dict[str, str]]) -> None:
        super().__init__(level=logging.INFO)
        self._module_of = module_of
        self._lines: dict[str, deque[LogLine]] = {}

    def emit(self, record: logging.LogRecord) -> None:
        app_id = getattr(record, "app_id", None) or self._app_for(record.name)
        if app_id is None:
            return
        message = record.getMessage()
        if record.exc_info and record.exc_info[1] is not None:
            message = f"{message}: {record.exc_info[1]!r}"
        line = LogLine(
            at=datetime.fromtimestamp(record.created, tz=UTC),
            level=record.levelname.lower(),
            message=message[:MAX_MESSAGE],
        )
        self._lines.setdefault(app_id, deque(maxlen=LINES_PER_APP)).append(line)

    def _app_for(self, logger_name: str) -> str | None:
        for app_id, module in self._module_of().items():
            if logger_name == module or logger_name.startswith(f"{module}."):
                return app_id
        return None

    def lines(self, app_id: str) -> list[LogLine]:
        """Oldest first."""
        return list(self._lines.get(app_id, ()))
