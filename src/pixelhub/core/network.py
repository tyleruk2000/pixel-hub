"""Network settings: the public address and the web flasher link (Settings -> Network)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from pixelhub.core.system import primary_address
from pixelhub.net.address import PublicAddress, in_container, resolve
from pixelhub.net.settings import NetworkSettings

if TYPE_CHECKING:
    from pixelhub.config import BootConfig
    from pixelhub.store import Store


def public_address(
    settings: NetworkSettings, boot: BootConfig, *, container: bool
) -> PublicAddress:
    return resolve(
        settings.public_url,
        boot.host,
        boot.port,
        lan_address=None if container else primary_address(),
        container=container,
    )


class NetworkService:
    def __init__(self, store: Store, boot: BootConfig, settings: NetworkSettings) -> None:
        self._store = store
        self._boot = boot
        self.settings = settings
        self.container = in_container()

    def address(self) -> PublicAddress:
        return public_address(self.settings, self._boot, container=self.container)

    async def save(self, settings: NetworkSettings) -> bool:
        """Store the settings; True if they changed."""
        await asyncio.to_thread(
            self._store.put_setting, "network", settings.model_dump(mode="json")
        )
        changed, self.settings = settings != self.settings, settings
        return changed
