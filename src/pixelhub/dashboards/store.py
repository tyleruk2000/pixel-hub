"""Dashboard rows in the shared SQLite file (migration 5, ``DASHBOARDS_TABLES``).

``dashboards`` holds one JSON document per dashboard (published, plus the editor's
draft) in list order; ``dashboard_tokens`` holds at most one display-link token hash
per dashboard. Tokens are never in documents, backups or exports.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from pixelhub.dashboards.model import BrowserScreen, StoredDashboard
from pixelhub.store.store import _upsert_setting

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.store import Store


@dataclass(frozen=True, slots=True)
class DashboardToken:
    dashboard_id: str
    token_hash: str
    control: bool
    created_at: datetime


def _dumps(value: StoredDashboard) -> str:
    return json.dumps(value.model_dump(mode="json"), separators=(",", ":"), sort_keys=True)


class DashboardStore:
    """Reads and writes through the hub's ``Store`` (its lock and transactions)."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def load(self) -> list[tuple[str, str]]:
        """``(id, raw JSON)`` in list order; the caller validates each one."""
        rows = self._store._query("SELECT id, document FROM dashboards ORDER BY position, id")
        return [(r["id"], r["document"]) for r in rows]

    def load_screens(self) -> list[BrowserScreen]:
        raw = self._store.settings().get("browser_screens", [])
        return [BrowserScreen.model_validate(row) for row in raw]

    def put_screens(self, screens: Sequence[BrowserScreen]) -> None:
        self._store.put_setting("browser_screens", [s.model_dump(mode="json") for s in screens])

    def put(self, stored: StoredDashboard, screens: Sequence[BrowserScreen] | None = None) -> None:
        """Insert (at the end) or update."""
        with self._store._locked() as conn:
            if screens is not None:
                _upsert_setting(
                    conn, "browser_screens", [s.model_dump(mode="json") for s in screens]
                )
            row = conn.execute(
                "SELECT position FROM dashboards WHERE id = ?", (stored.dashboard.id,)
            ).fetchone()
            if row is None:
                last = conn.execute("SELECT MAX(position) FROM dashboards").fetchone()[0]
                position = 0 if last is None else int(last) + 1
            else:
                position = int(row[0])
            conn.execute(
                "INSERT INTO dashboards (id, position, document) VALUES (?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET document = excluded.document",
                (stored.dashboard.id, position, _dumps(stored)),
            )

    def order(self, ids: Sequence[str]) -> None:
        with self._store._locked() as conn:
            for position, dashboard_id in enumerate(ids):
                conn.execute(
                    "UPDATE dashboards SET position = ? WHERE id = ?", (position, dashboard_id)
                )

    def delete(self, dashboard_id: str) -> bool:
        with self._store._locked() as conn:
            cursor = conn.execute("DELETE FROM dashboards WHERE id = ?", (dashboard_id,))
            return cursor.rowcount > 0

    def replace_all(
        self, stored: Sequence[StoredDashboard], screens: Sequence[BrowserScreen]
    ) -> None:
        """A restore: these dashboards, in this order, and no tokens."""
        with self._store._locked() as conn:
            _upsert_setting(conn, "browser_screens", [s.model_dump(mode="json") for s in screens])
            conn.execute("DELETE FROM dashboards")
            for position, item in enumerate(stored):
                conn.execute(
                    "INSERT INTO dashboards (id, position, document) VALUES (?, ?, ?)",
                    (item.dashboard.id, position, _dumps(item)),
                )

    def tokens(self) -> list[DashboardToken]:
        rows = self._store._query("SELECT * FROM dashboard_tokens")
        return [
            DashboardToken(
                r["dashboard_id"],
                r["token_hash"],
                bool(r["control"]),
                datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    def put_token(self, token: DashboardToken) -> None:
        with self._store._locked() as conn:
            conn.execute(
                "INSERT INTO dashboard_tokens (dashboard_id, token_hash, control, created_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT (dashboard_id) DO UPDATE SET "
                "token_hash = excluded.token_hash, control = excluded.control, "
                "created_at = excluded.created_at",
                (
                    token.dashboard_id,
                    token.token_hash,
                    int(token.control),
                    token.created_at.isoformat(),
                ),
            )

    def delete_token(self, dashboard_id: str) -> bool:
        with self._store._locked() as conn:
            cursor = conn.execute(
                "DELETE FROM dashboard_tokens WHERE dashboard_id = ?", (dashboard_id,)
            )
            return cursor.rowcount > 0
