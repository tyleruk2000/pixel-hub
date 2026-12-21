"""The curated satellites offered in the satellite app's settings.

Frequencies (MHz) are each satellite's main amateur-radio channel as listed active in
the SatNOGS DB (db.satnogs.org/api/transmitters, credited to the SatNOGS project of
the Libre Space Foundation), checked 2026-11-29. Satellites change mode or fall
silent; the SatNOGS entry is the reference. Weather satellites were kept only if the
SatNOGS Network has recent good observations of them; NOAA-15/18/19 (APT) are not
listed because NOAA decommissioned them in 2025 (see docs/data-sources.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SatelliteKey = Literal[
    # stations
    "iss",
    "css",
    # weather (direct reception)
    "meteor-m2-3",
    "meteor-m2-4",
    "metop-b",
    "metop-c",
    # amateur radio
    "so-50",
    "ao-91",
    "po-101",
    "ao-27",
    "rs-44",
    "fo-29",
    "ao-7",
    "ao-73",
    "sonate-2",
    "tevel2-1",
    # science
    "hst",
]
"""In display order, grouped (the settings form lists them in this order)."""
Group = Literal["stations", "weather", "amateur", "science"]


@dataclass(frozen=True, slots=True)
class Satellite:
    norad_id: int
    group: Group | None
    """None for satellites the owner added by number."""
    short: str
    """At most 8 characters, for tables and headers."""
    downlink: float | None = None
    uplink: float | None = None
    mode: str | None = None
    """``FM``, ``LIN`` (linear transponder, SSB/CW), ``APRS``, ``LRPT``, ``AHRPT`` ..."""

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
    "iss": Satellite(25544, "stations", "ISS", 437.800, 145.990, "FM"),  # repeater, CTCSS 67
    "css": Satellite(48274, "stations", "TIANGONG", 145.985, 145.850, "FM"),  # crew voice V/V
    "meteor-m2-3": Satellite(57166, "weather", "MTR M2-3", 137.900, None, "LRPT"),  # HRPT 1700.0
    "meteor-m2-4": Satellite(59051, "weather", "MTR M2-4", 137.900, None, "LRPT"),
    "metop-b": Satellite(38771, "weather", "METOP-B", 1701.300, None, "AHRPT"),
    "metop-c": Satellite(43689, "weather", "METOP-C", 1701.300, None, "AHRPT"),
    "so-50": Satellite(27607, "amateur", "SO-50", 436.795, 145.850, "FM"),  # CTCSS 67
    "ao-91": Satellite(43017, "amateur", "AO-91", 145.960, 435.250, "FM"),
    "po-101": Satellite(43678, "amateur", "PO-101", 145.900, 437.500, "FM"),
    "ao-27": Satellite(22825, "amateur", "AO-27", 436.795, 145.850, "FM"),
    "rs-44": Satellite(44909, "amateur", "RS-44", 435.610, 145.935, "LIN"),
    "fo-29": Satellite(24278, "amateur", "FO-29", 435.800, 145.900, "LIN"),
    "ao-7": Satellite(7530, "amateur", "AO-7", 145.925, 432.125, "LIN"),  # mode B
    "ao-73": Satellite(39444, "amateur", "AO-73", 145.950, 435.130, "LIN"),
    "sonate-2": Satellite(59112, "amateur", "SONATE-2", 145.825, 145.825, "APRS"),  # digipeater
    "tevel2-1": Satellite(63217, "amateur", "TEVEL2-1", 436.400, 145.970, "FM"),
    "hst": Satellite(20580, "science", "HUBBLE"),  # no radio downlink to hobbyists; bright passes
}


def custom(norad_id: int) -> Satellite:
    """A satellite the owner added by catalogue number."""
    return Satellite(norad_id, None, f"#{norad_id}"[:8])
