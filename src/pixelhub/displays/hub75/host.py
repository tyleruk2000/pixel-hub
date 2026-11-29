"""Facts about the machine that decide whether the driver may be started at all.

The driver ends the whole process (``exit(1)``) in two situations we can see
coming, so they are checked first: the hardware pulse generator is in use and
either the process is not root or the on-board sound module is loaded.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROC_MODULES = Path("/proc/modules")
BOARD_MODEL = Path("/proc/device-tree/model")
SOUND_MODULE = "snd_bcm2835"


@dataclass(frozen=True, slots=True)
class Host:
    euid: int
    sound_module_loaded: bool
    model: str
    """e.g. ``Raspberry Pi Zero 2 W Rev 1.0``; empty when not a Raspberry Pi."""

    @property
    def is_pi5(self) -> bool:
        return "Raspberry Pi 5" in self.model or "Raspberry Pi 500" in self.model


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def probe_host() -> Host:
    modules = {line.split(" ", 1)[0] for line in _read(PROC_MODULES).splitlines()}
    return Host(
        euid=os.geteuid(),
        sound_module_loaded=SOUND_MODULE in modules,
        model=_read(BOARD_MODEL).strip("\x00\n "),
    )
