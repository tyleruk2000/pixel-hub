"""Orbital elements (GP data, as OMM JSON) from CelesTrak.

``GET https://celestrak.org/NORAD/elements/gp.php?CATNR=<norad id>&FORMAT=json`` (no
key) returns a one-element list of Orbit Mean-Elements Message fields; an unknown
id answers ``404`` with the text ``No GP data found``. JSON avoids the TLE format's
five-digit catalogue number limit.

Usage policy (celestrak.org/NORAD/documentation/gp-data-formats.php): CelesTrak
refreshes GP data once every 2 hours, asks clients not to download the same data
more often, and blocks addresses that keep requesting (repeated 403/404 answers
lead to a firewall entry). PixelHub asks for each satellite at most every 8 hours,
backs off for at least 5 minutes after any failure, and keeps serving the last
elements it has (positions stay usable for days). See docs/data-sources.md.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from pixelhub.providers.base import Provider
from pixelhub.providers.netguard import read_limited

if TYPE_CHECKING:
    import httpx

GP_URL = "https://celestrak.org/NORAD/elements/gp.php"
ATTRIBUTION = "Orbital elements from CelesTrak (celestrak.org)"
ATTRIBUTION_URL = "https://celestrak.org/NORAD/documentation/gp-data-formats.php"
MAX_SATELLITES = 8
MAX_BYTES = 64_000
SIMULATED_SET = Path(__file__).parent / "data" / "celestrak_sim.json"
"""Real elements recorded from CelesTrak on 2026-11-29 for the curated satellites."""


class Elements(BaseModel):
    """One satellite's mean elements (OMM field names, as CelesTrak publishes them)."""

    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)

    name: str = Field(alias="OBJECT_NAME")
    object_id: str = Field(alias="OBJECT_ID")
    norad_id: int = Field(alias="NORAD_CAT_ID")
    epoch: datetime = Field(alias="EPOCH")
    mean_motion: float = Field(alias="MEAN_MOTION")
    """Revolutions per day."""
    eccentricity: float = Field(alias="ECCENTRICITY")
    inclination: float = Field(alias="INCLINATION")
    raan: float = Field(alias="RA_OF_ASC_NODE")
    arg_pericenter: float = Field(alias="ARG_OF_PERICENTER")
    mean_anomaly: float = Field(alias="MEAN_ANOMALY")
    bstar: float = Field(alias="BSTAR")
    mean_motion_dot: float = Field(alias="MEAN_MOTION_DOT")
    mean_motion_ddot: float = Field(alias="MEAN_MOTION_DDOT")
    element_set_no: int = Field(default=0, alias="ELEMENT_SET_NO")
    rev_at_epoch: int = Field(default=0, alias="REV_AT_EPOCH")

    @field_validator("epoch")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    @property
    def period(self) -> timedelta:
        return timedelta(days=1 / self.mean_motion)


_ElementList = TypeAdapter(list[Elements])


class ElementSet(BaseModel):
    model_config = ConfigDict(frozen=True)

    elements: tuple[Elements, ...] = ()
    missing: tuple[int, ...] = ()
    """Requested ids CelesTrak has no data for (decayed, or a mistyped id)."""

    def get(self, norad_id: int) -> Elements | None:
        return next((e for e in self.elements if e.norad_id == norad_id), None)


def parse_gp_json(text: str | bytes) -> tuple[Elements, ...]:
    return tuple(_ElementList.validate_json(text))


class SimulatedElements:
    """The bundled real snapshot (fixed epoch, so passes are reproducible offline)."""

    def __init__(self, norad_ids: Sequence[int]) -> None:
        self.norad_ids = tuple(norad_ids)

    def sample(self, now: datetime) -> ElementSet:
        del now  # a fixed recording: its age shows as the elements' epoch
        recorded = {e.norad_id: e for e in parse_gp_json(SIMULATED_SET.read_bytes())}
        return ElementSet(
            elements=tuple(recorded[i] for i in self.norad_ids if i in recorded),
            missing=tuple(i for i in self.norad_ids if i not in recorded),
        )


class CelestrakElements(Provider[ElementSet]):
    """Mean elements for up to ``MAX_SATELLITES`` satellites, one request each."""

    id = "celestrak"
    refresh_interval = timedelta(hours=8)
    stale_after = timedelta(days=2)
    timeout = timedelta(seconds=60)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(minutes=5)
    backoff_max = timedelta(hours=6)
    source = "celestrak.org"

    def __init__(self, norad_ids: Sequence[int]) -> None:
        self.norad_ids = tuple(dict.fromkeys(norad_ids))[:MAX_SATELLITES]

    @property
    def params(self) -> tuple[Hashable, ...]:
        return self.norad_ids

    async def fetch(self, client: httpx.AsyncClient) -> ElementSet:
        found: list[Elements] = []
        missing: list[int] = []
        for norad_id in self.norad_ids:
            query: dict[str, str | int] = {"CATNR": norad_id, "FORMAT": "json"}
            async with client.stream("GET", GP_URL, params=query) as response:
                if response.status_code == 404:  # noqa: PLR2004 - "No GP data found"
                    missing.append(norad_id)
                    continue
                response.raise_for_status()
                body = await read_limited(response, MAX_BYTES)
            found.extend(e for e in parse_gp_json(body) if e.norad_id == norad_id)
        return ElementSet(elements=tuple(found), missing=tuple(missing))

    def simulated(self) -> SimulatedElements:
        return SimulatedElements(self.norad_ids)

