"""The curated satellites offered in the satellite app's settings.

Frequencies (MHz) are each satellite's main amateur-radio channel as listed active in
the SatNOGS DB (db.satnogs.org/api/transmitters, credited to the SatNOGS project of
the Libre Space Foundation), checked 2026-11-29. Satellites change mode or fall
silent; the SatNOGS entry is the reference.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SatelliteKey = Literal[
    "iss",
    "css",
    "hst",
    "so-50",
    "ao-91",
    "po-101",
    "ao-27",
    "rs-44",
    "fo-29",
    "ao-7",
    "ao-73",
    "meteor-m2-3",
]


@dataclass(frozen=True, slots=True)
class Satellite:
    norad_id: int
    short: str
    """At most 8 characters, for tables and headers."""
    downlink: float | None = None
    uplink: float | None = None
    mode: str | None = None
    """``FM``, ``LIN`` (linear transponder, SSB/CW), ``APT``/``LRPT`` ..."""

    @property
    def radio(self) -> str | None:
        """``DN 437.800 UP 145.990 FM`` or None."""
        parts = []
        if self.downlink is not None:
            parts.append(f"DN {self.downlink:.3f}")
        if self.uplink is not None:
            parts.append(f"UP {self.uplink:.3f}")
        if parts and self.mode:
            parts.append(self.mode)
        return " ".join(parts) or None


CATALOG: dict[SatelliteKey, Satellite] = {
    "iss": Satellite(25544, "ISS", 437.800, 145.990, "FM"),  # cross-band repeater, CTCSS 67
    "css": Satellite(48274, "TIANGONG", 145.985, 145.850, "FM"),  # crew voice V/V
    "hst": Satellite(20580, "HUBBLE"),  # no amateur radio; bright visual passes
    "so-50": Satellite(27607, "SO-50", 436.795, 145.850, "FM"),  # CTCSS 67
    "ao-91": Satellite(43017, "AO-91", 145.960, 435.250, "FM"),
    "po-101": Satellite(43678, "PO-101", 145.900, 437.500, "FM"),
    "ao-27": Satellite(22825, "AO-27", 436.795, 145.850, "FM"),
    "rs-44": Satellite(44909, "RS-44", 435.610, 145.935, "LIN"),
    "fo-29": Satellite(24278, "FO-29", 435.800, 145.900, "LIN"),
    "ao-7": Satellite(7530, "AO-7", 145.925, 432.125, "LIN"),  # mode B
    "ao-73": Satellite(39444, "AO-73", 145.950, 435.130, "LIN"),
    "meteor-m2-3": Satellite(57166, "METEOR", 137.900, None, "LRPT"),
}


def custom(norad_id: int) -> Satellite:
    """A satellite the owner added by catalogue number."""
    return Satellite(norad_id, f"#{norad_id}"[:8])
