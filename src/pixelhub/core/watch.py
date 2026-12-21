"""A value that tasks can wait on to change."""

from __future__ import annotations

import asyncio
from typing import Generic, TypeVar

T = TypeVar("T")


class Watched(Generic[T]):
    """Holds a value; ``wait_change`` returns as soon as it differs from what the caller saw."""

    def __init__(self, value: T) -> None:
        self._value = value
        self._changed = asyncio.Event()

    @property
    def value(self) -> T:
        return self._value

    def set(self, value: T) -> bool:
        """Store ``value``; wakes waiters and returns True only if it differs."""
        if value == self._value:
            return False
        self._value = value
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()
        return True

    async def wait_change(self, seen: T) -> T:
        while self._value == seen:
            await self._changed.wait()
        return self._value
