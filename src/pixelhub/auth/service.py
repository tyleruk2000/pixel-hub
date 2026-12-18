"""Management sessions and optional first-run preferences on a trusted network."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from pixelhub.auth.sessions import Sessions

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from pixelhub.store import Store


class AuthService:
    def __init__(self, store: Store, now: Callable[[], datetime]) -> None:
        self._store = store
        self.setup_required = store.settings().get("setup_complete") is not True
        self.sessions = Sessions(store, now)

    async def complete_setup(self) -> bool:
        """Record Finish or Skip once, independently of session creation."""
        if not self.setup_required:
            return False
        changed = await asyncio.to_thread(self._store.put_setting, "setup_complete", value=True)
        self.setup_required = False
        return changed
