"""Background task helpers that never hide failures or our own cancellation."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Coroutine
    from typing import Any

log = logging.getLogger(__name__)


def spawn(coro: Coroutine[Any, Any, None], name: str) -> asyncio.Task[None]:
    """Start ``coro`` as a task whose unexpected failure is logged when it happens."""
    task = asyncio.create_task(coro, name=name)
    task.add_done_callback(_log_failure)
    return task


def _log_failure(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and (exc := task.exception()) is not None:
        log.error("background task %s crashed", task.get_name(), exc_info=exc)


async def cancel_and_wait(task: asyncio.Task[Any]) -> None:
    """Cancel ``task`` and wait until it has finished.

    Uses ``asyncio.wait`` rather than awaiting the task so that if *we* are
    cancelled meanwhile, our own ``CancelledError`` propagates unchanged
    (structured-concurrency libraries such as AnyIO rely on its identity).
    """
    task.cancel()
    await asyncio.wait({task})
