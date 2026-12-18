"""What every simulator adapter provides."""

from __future__ import annotations

from typing import Protocol

from pixelhub_bridge.protocol import Sample


class SourceLostError(Exception):
    """The simulator went away (closed, crashed, or left the session)."""


class SimSource(Protocol):
    sim: str
    """Protocol sim id: ``iracing``, ``msfs``, ``forza``."""
    poll_interval: float
    """Seconds between ``read`` calls while attached."""

    def available(self) -> tuple[bool, str]:
        """Whether this adapter can work here at all (library or DLL found), and why not."""
        ...

    def open(self) -> bool:
        """Attach if the sim is running; False (cheaply) if it is not."""
        ...

    def read(self, now: float) -> list[Sample]:
        """One poll: the samples to consider sending. Raises ``SourceLostError``."""
        ...

    def close(self) -> None: ...

    def version(self) -> str | None:
        """The simulator's version string, if it reports one."""
        ...
