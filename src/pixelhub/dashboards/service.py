"""The dashboards service: storage, drafts and publishing, display links, access, feeds.

Access (see docs/dashboards.md):

* **Signed in** (the management session cookie): every dashboard, live preview of
  unsaved edits, action buttons.
* **Display link**: ``?token=phdl_…`` (one per dashboard, shown once, stored as a
  SHA-256 hash, revocable by regenerating or revoking). It opens that dashboard only,
  read-only unless it was issued with control (action buttons, dismissing a takeover).
* **Public on my network**: anyone who can reach PixelHub sees the dashboard, without
  the system source or the keys an app marks ``sensitive_state``; action buttons only
  if ``public_control``.

Private is the default. A token is never in a document, backup or export.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import ValidationError

from pixelhub.core.errors import ConfigInvalidError, SettingsError
from pixelhub.core.watch import Watched
from pixelhub.dashboards.feeds import FeedHub
from pixelhub.dashboards.model import (
    MAX_BROWSER_SCREENS,
    MAX_DASHBOARDS,
    SYSTEM_SOURCE,
    BrowserAssignment,
    BrowserScreen,
    Dashboard,
    DashboardBody,
    StoredDashboard,
)
from pixelhub.dashboards.store import DashboardStore, DashboardToken
from pixelhub.dashboards.templates import template

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pixelhub.core.hub import Hub

log = logging.getLogger(__name__)

TOKEN_PREFIX = "phdl_"  # noqa: S105 - a prefix, not a secret
TOKEN_BYTES = 24


class ScreenConflictError(ValueError):
    """The screen was removed or edited since the client read it."""


class DashboardNotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class Grant:
    """What a viewer may do with one dashboard."""

    dashboard_id: str
    signed_in: bool
    control: bool
    public: bool
    """An anonymous viewer of a public dashboard (sensitive keys removed)."""
    via: str
    """``session``, ``token`` or ``public``."""


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_id(prefix: str, taken: set[str]) -> str:
    while True:
        candidate = f"{prefix}{secrets.token_hex(5)}"
        if candidate not in taken:
            return candidate


_Document = TypeVar("_Document", BrowserScreen, Dashboard)


def _restored(document: _Document, current: _Document | None) -> _Document:
    """Never reuse a live revision number for different restored content."""
    if current is None or document == current or document.revision > current.revision:
        return document
    return document.model_copy(update={"revision": current.revision + 1})


class DashboardService:
    def __init__(self, hub: Hub) -> None:
        self._hub = hub
        self._store = DashboardStore(hub.store)
        self._items: dict[str, StoredDashboard] = {}
        self._tokens: dict[str, DashboardToken] = {}
        self._screens: dict[str, BrowserScreen] = {}
        self._layout_lock = asyncio.Lock()
        self.changes: Watched[int] = Watched(0)
        """Bumped on every published change or access change; display streams re-check."""
        self.feeds = FeedHub(
            engine=hub.engine,
            registry=hub.registry,
            statuses=hub.app_provider_statuses,
            system=self._system,
            now=hub.clock.now,
        )
        self._load()

    # -- loading ---------------------------------------------------------------------

    def _load(self) -> None:
        for dashboard_id, raw in self._store.load():
            try:
                self._items[dashboard_id] = StoredDashboard.model_validate_json(raw)
            except ValidationError as exc:
                log.warning("dashboard %s is not valid and was skipped: %s", dashboard_id, exc)
        self._tokens = {t.dashboard_id: t for t in self._store.tokens()}
        try:
            self._screens = {
                s.id: s.resolved(self.get(s.dashboard_id).dashboard)
                for s in self._store.load_screens()
                if s.dashboard_id in self._items
            }
        except (ValidationError, TypeError):
            log.warning("Skipped invalid browser screen settings")

    def _bump(self) -> None:
        self.changes.set(self.changes.value + 1)

    async def close(self) -> None:
        await self.feeds.close()

    # -- reading ---------------------------------------------------------------------

    def all(self) -> list[StoredDashboard]:
        return list(self._items.values())

    def get(self, dashboard_id: str) -> StoredDashboard:
        stored = self._items.get(dashboard_id)
        if stored is None:
            raise DashboardNotFoundError(dashboard_id)
        return stored

    def default_id(self) -> str | None:
        return next(iter(self._items), None)

    def resolve(self, dashboard_id: str | None) -> str | None:
        """``None`` or ``default``: the first dashboard."""
        if dashboard_id in (None, "", "default"):
            return self.default_id()
        screen = self._screens.get(dashboard_id)
        if screen:
            return screen.dashboard_id
        return dashboard_id if dashboard_id in self._items else None

    def screens(self) -> list[BrowserScreen]:
        return list(self._screens.values())

    def screen(self, screen_id: str) -> BrowserScreen | None:
        return self._screens.get(screen_id)

    def _require_screen(self, screen_id: str, revision: int) -> BrowserScreen:
        current = self.screen(screen_id)
        if current is None or current.revision != revision:
            raise ScreenConflictError("This screen changed or was removed. Reload before editing.")
        return current

    async def _save_screens(self, screens: dict[str, BrowserScreen]) -> None:
        await asyncio.to_thread(self._store.put_screens, list(screens.values()))
        self._screens = screens
        self._hub.events.emit("settings.changed", "Browser screens updated")
        self._bump()

    async def save_screen(
        self, body: BrowserAssignment, *, screen_id: str | None = None, revision: int = 0
    ) -> BrowserScreen:
        async with self._layout_lock:
            if screen_id is None:
                if len(self._screens) >= MAX_BROWSER_SCREENS:
                    raise SettingsError(f"At most {MAX_BROWSER_SCREENS} browser screens")
                screen_id = _new_id("br_", set(self._screens))
            else:
                self._require_screen(screen_id, revision)
            board = self._items.get(body.dashboard_id)
            if board is None:
                raise SettingsError("Choose an existing dashboard.")
            screen = BrowserScreen(id=screen_id, revision=revision + 1, **body.model_dump())
            if screen.resolved(board.dashboard) != screen:
                raise SettingsError("Choose a page from the published dashboard.")
            await self._save_screens({**self._screens, screen_id: screen})
            return screen

    async def remove_screen(self, screen_id: str, revision: int) -> None:
        async with self._layout_lock:
            self._require_screen(screen_id, revision)
            await self._save_screens({k: v for k, v in self._screens.items() if k != screen_id})

    def token_info(self, dashboard_id: str) -> DashboardToken | None:
        return self._tokens.get(dashboard_id)

    # -- validation ------------------------------------------------------------------

    def _check_sources(self, body: DashboardBody) -> None:
        installed = set(self._hub.registry.apps) | {SYSTEM_SOURCE}
        errors: list[dict[str, Any]] = []
        for p, page in enumerate(body.pages):
            for w, widget in enumerate(page.widgets):
                for index, content in enumerate((widget, *widget.children), start=-1):
                    if content.app is None or content.app in installed:
                        continue
                    location: list[str | int] = ["body", "pages", p, "widgets", w]
                    if index >= 0:
                        location.extend(("children", index))
                    errors.append(
                        {
                            "loc": [*location, "app"],
                            "msg": f"no app {content.app!r} is installed",
                            "type": "value_error",
                        }
                    )
        if errors:
            raise ConfigInvalidError(errors)

    # -- writing ---------------------------------------------------------------------

    async def _write(self, stored: StoredDashboard) -> StoredDashboard:
        await asyncio.to_thread(self._store.put, stored)
        self._items[stored.dashboard.id] = stored
        return stored

    async def create(self, body: DashboardBody) -> StoredDashboard:
        if len(self._items) >= MAX_DASHBOARDS:
            raise SettingsError(f"at most {MAX_DASHBOARDS} dashboards")
        self._check_sources(body)
        dashboard_id = _new_id("db_", set(self._items))
        dashboard = Dashboard(
            id=dashboard_id, updated_at=self._hub.clock.now(), **body.model_dump()
        )
        stored = await self._write(StoredDashboard(dashboard=dashboard))
        self._hub.events.emit("settings.changed", f"Dashboard {body.name!r} created")
        self._bump()
        return stored

    async def create_from_template(self, template_id: str, name: str | None) -> StoredDashboard:
        found = template(template_id)
        if found is None:
            raise DashboardNotFoundError(f"template {template_id}")
        body = found.build()
        if name:
            body = body.model_copy(update={"name": name})
        return await self.create(body)

    async def publish(self, dashboard_id: str, body: DashboardBody) -> StoredDashboard:
        """Replace the published dashboard (and drop the draft): displays update live."""
        async with self._layout_lock:
            current = self.get(dashboard_id)
            self._check_sources(body)
            dashboard = Dashboard(
                id=dashboard_id,
                updated_at=self._hub.clock.now(),
                revision=current.dashboard.revision + 1,
                **body.model_dump(),
            )
            screens = {
                s.id: s.resolved(dashboard) if s.dashboard_id == dashboard_id else s
                for s in self._screens.values()
            }
            stored = StoredDashboard(dashboard=dashboard)
            updates = list(screens.values()) if screens != self._screens else None
            await asyncio.to_thread(self._store.put, stored, updates)
            self._items[dashboard_id] = stored
            self._screens = screens
            self._bump()
            return stored

    async def save_draft(self, dashboard_id: str, body: DashboardBody) -> StoredDashboard:
        """The editor's autosave: kept beside the published dashboard until published."""
        async with self._layout_lock:
            current = self.get(dashboard_id)
            self._check_sources(body)
            stored = current.model_copy(
                update={"draft": body, "draft_saved_at": self._hub.clock.now()}
            )
            return await self._write(stored)

    async def discard_draft(self, dashboard_id: str) -> StoredDashboard:
        async with self._layout_lock:
            current = self.get(dashboard_id)
            return await self._write(
                current.model_copy(update={"draft": None, "draft_saved_at": None})
            )

    async def duplicate(self, dashboard_id: str) -> StoredDashboard:
        source = self.get(dashboard_id).dashboard
        body = DashboardBody.model_validate(
            {
                **source.model_dump(include=set(DashboardBody.model_fields)),
                "name": f"{source.name} copy"[:60],
                "access": "private",
            }
        )
        return await self.create(body)

    async def delete(self, dashboard_id: str) -> None:
        async with self._layout_lock:
            self.get(dashboard_id)
            if any(s.dashboard_id == dashboard_id for s in self._screens.values()):
                raise SettingsError("Reassign or remove linked browser screens in Devices first.")
            await asyncio.to_thread(self._store.delete, dashboard_id)
            name = self._items.pop(dashboard_id).dashboard.name
            self._tokens.pop(dashboard_id, None)
            self._hub.events.emit("settings.changed", f"Dashboard {name!r} deleted")
            self._bump()

    async def reorder(self, ids: Sequence[str]) -> None:
        if sorted(ids) != sorted(self._items):
            raise SettingsError("the order must list every dashboard once")
        await asyncio.to_thread(self._store.order, ids)
        self._items = {i: self._items[i] for i in ids}
        self._bump()

    # -- display links ---------------------------------------------------------------

    async def issue_token(self, dashboard_id: str, *, control: bool) -> str:
        """A new display link token (replacing any earlier one). Returned only here."""
        self.get(dashboard_id)
        token = TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)
        record = DashboardToken(dashboard_id, hash_token(token), control, self._hub.clock.now())
        await asyncio.to_thread(self._store.put_token, record)
        self._tokens[dashboard_id] = record
        self._hub.events.emit("settings.changed", "Dashboard display link created")
        self._bump()
        return token

    async def revoke_token(self, dashboard_id: str) -> bool:
        self.get(dashboard_id)
        removed = await asyncio.to_thread(self._store.delete_token, dashboard_id)
        self._tokens.pop(dashboard_id, None)
        if removed:
            self._hub.events.emit("settings.changed", "Dashboard display link revoked")
            self._bump()
        return removed

    # -- access ----------------------------------------------------------------------

    def access(self, dashboard_id: str, *, signed_in: bool, token: str | None) -> Grant | None:
        """What this viewer may do with the dashboard, or None (no access)."""
        stored = self._items.get(dashboard_id)
        if stored is None:
            return None
        if signed_in:
            return Grant(dashboard_id, signed_in=True, control=True, public=False, via="session")
        record = self._tokens.get(dashboard_id)
        if (
            token
            and record is not None
            and hmac.compare_digest(record.token_hash, hash_token(token))
        ):
            return Grant(
                dashboard_id, signed_in=False, control=record.control, public=False, via="token"
            )
        dashboard = stored.dashboard
        if dashboard.access == "public":
            return Grant(
                dashboard_id,
                signed_in=False,
                control=dashboard.public_control,
                public=True,
                via="public",
            )
        return None

    # -- backup ----------------------------------------------------------------------

    def for_backup(self) -> list[Dashboard]:
        return [s.dashboard for s in self._items.values()]

    async def restore(
        self, dashboards: Sequence[Dashboard], screens: Sequence[BrowserScreen] | None = None
    ) -> list[str]:
        """Replace every dashboard; display links are not restored. Returns notes."""
        async with self._layout_lock:
            live = {item.dashboard.id: item.dashboard for item in self._items.values()}
            by_id = {d.id: _restored(d, live.get(d.id)) for d in dashboards}
            items = [StoredDashboard(dashboard=d) for d in by_id.values()]
            previous = self.screens() if screens is None else screens
            linked = [
                _restored(s.resolved(by_id[s.dashboard_id]), self.screen(s.id))
                for s in previous
                if s.dashboard_id in by_id
            ]
            await asyncio.to_thread(self._store.replace_all, items, linked)
            self._screens = {s.id: s for s in linked}
            self._items = {s.dashboard.id: s for s in items}
            self._tokens = {}
            self._bump()
            notes = []
            if len(linked) < len(previous):
                notes.append("Removed browser screens with layouts missing from the backup")
            if any(d.access == "private" for d in dashboards):
                notes.append("Private dashboards need a new display link for wall screens")
            return notes

    # -- the system source -----------------------------------------------------------

    def _system(self) -> dict[str, Any]:
        info = self._hub.system.snapshot()
        data: dict[str, Any] = json.loads(info.model_dump_json())
        keep = ("version", "uptime_s", "host_uptime_s", "cpu_percent", "cpu_count")
        out: dict[str, Any] = {k: data.get(k) for k in keep}
        out["load_average"] = data.get("load_average")
        out["memory"] = data.get("memory")
        out["disk"] = {k: v for k, v in (data.get("disk") or {}).items() if k != "path"}
        out["temperature_c"] = data.get("temperature_c")
        out["apps_running"] = sum(
            1 for app_id in self._hub.registry.apps if self._hub.engine.is_running(app_id)
        )
        return out
