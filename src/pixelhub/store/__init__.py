"""SQLite persistence (stdlib ``sqlite3``, one file, WAL) for everything edited in the UI."""

from pixelhub.store.database import DB_FILENAME, MIGRATIONS, StoreError
from pixelhub.store.store import AppRecord, SecretInfo, SessionRecord, Store

__all__ = [
    "DB_FILENAME",
    "MIGRATIONS",
    "AppRecord",
    "SecretInfo",
    "SessionRecord",
    "Store",
    "StoreError",
]
