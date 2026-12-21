"""Transport for London Unified API: line status and arrivals at stops.

``GET https://api.tfl.gov.uk/Line/Mode/{modes}/Status`` returns one entry per line
with ``lineStatuses[{statusSeverity, statusSeverityDescription, reason}]``;
``GET https://api.tfl.gov.uk/StopPoint/{naptanId}/Arrivals`` returns predictions
(``lineName``, ``destinationName``, ``towards``, ``platformName``, ``timeToStation``,
``expectedArrival``). Anonymous use is allowed (TfL says 50 requests a minute); a
free ``app_key`` raises it to 500 a minute. Data: "Powered by TfL Open Data"
(Open Government Licence based terms). See docs/data-sources.md.
"""

from __future__ import annotations

import hashlib
from collections.abc import Hashable, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, RootModel

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

BASE = "https://api.tfl.gov.uk"
ATTRIBUTION = "Powered by TfL Open Data. Contains OS data (c) Crown copyright and database rights"
ATTRIBUTION_URL = "https://tfl.gov.uk/info-for/open-data-users/"
GOOD_SERVICE = 10
SEVERITY_ORDER: dict[int, int] = {
    # TfL's statusSeverity codes (GET /Line/Meta/Severity) ranked worst first.
    1: 0,  # Closed
    2: 1,  # Suspended
    16: 2,  # Not Running
    3: 3,  # Part Suspended
    4: 4,  # Planned Closure
    5: 5,  # Part Closure
    11: 6,  # Part Closed
    6: 7,  # Severe Delays
    7: 8,  # Reduced Service
    15: 9,  # Diverted
    9: 10,  # Minor Delays
    8: 11,  # Bus Service
    14: 12,  # Change of frequency
    12: 13,  # Exit Only
    13: 14,  # No Step Free Access
    17: 15,  # Issues Reported
    0: 16,  # Special Service
    19: 17,  # Information
    20: 18,  # Service Closed (the line's normal overnight closure)
    18: 19,  # No Issues
    10: 20,  # Good Service
}
MAX_ARRIVALS = 60


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class LineState(_Frozen):
    severity: int
    description: str
    reason: str | None = None


class Line(_Frozen):
    id: str
    name: str
    mode: str
    statuses: tuple[LineState, ...] = ()

    @property
    def worst(self) -> LineState | None:
        return min(self.statuses, key=lambda s: SEVERITY_ORDER.get(s.severity, 15), default=None)

    @property
    def good(self) -> bool:
        worst = self.worst
        return worst is not None and worst.severity in {GOOD_SERVICE, 18}


class LineStatus(_Frozen):
    lines: tuple[Line, ...] = ()


class Arrival(_Frozen):
    line: str
    """``lineName``: a route number (``N87``) or a line name (``Victoria``)."""
    line_id: str
    mode: str
    destination: str | None = None
    platform: str | None = None
    expected: datetime
    vehicle: str | None = None


class StopArrivals(_Frozen):
    stop_id: str
    stop_name: str | None = None
    arrivals: tuple[Arrival, ...] = ()


# -- wire ----------------------------------------------------------------------------------


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _WireLineStatus(_Wire):
    statusSeverity: int  # noqa: N815 - the wire name
    statusSeverityDescription: str  # noqa: N815
    reason: str | None = None


class _WireLine(_Wire):
    id: str
    name: str
    modeName: str  # noqa: N815
    lineStatuses: list[_WireLineStatus] = []  # noqa: N815 - pydantic copies defaults


class _WireLines(RootModel[list[_WireLine]]):
    pass


class _WirePrediction(_Wire):
    lineId: str  # noqa: N815
    lineName: str  # noqa: N815
    modeName: str  # noqa: N815
    stationName: str | None = None  # noqa: N815
    destinationName: str | None = None  # noqa: N815
    towards: str | None = None
    platformName: str | None = None  # noqa: N815
    expectedArrival: datetime  # noqa: N815
    vehicleId: str | None = None  # noqa: N815


class _WirePredictions(RootModel[list[_WirePrediction]]):
    pass


def _clean(text: str | None) -> str | None:
    text = " ".join((text or "").split())
    return text or None


def status_from_wire(lines: Sequence[_WireLine]) -> LineStatus:
    return LineStatus(
        lines=tuple(
            Line(
                id=w.id,
                name=w.name,
                mode=w.modeName,
                statuses=tuple(
                    LineState(
                        severity=s.statusSeverity,
                        description=s.statusSeverityDescription,
                        reason=_clean(s.reason),
                    )
                    for s in w.lineStatuses
                ),
            )
            for w in lines
        )
    )


def parse_status_json(text: str | bytes) -> LineStatus:
    return status_from_wire(_WireLines.model_validate_json(text).root)


def _destination(w: _WirePrediction) -> str | None:
    towards = _clean(w.towards)
    name = _clean(w.destinationName)
    if name is None:
        return None if towards in {None, "Check Front of Train"} else towards
    return name


def arrivals_from_wire(stop_id: str, predictions: Sequence[_WirePrediction]) -> StopArrivals:
    ordered = sorted(predictions, key=lambda p: p.expectedArrival)[:MAX_ARRIVALS]
    return StopArrivals(
        stop_id=stop_id,
        stop_name=next((_clean(p.stationName) for p in ordered if p.stationName), None),
        arrivals=tuple(
            Arrival(
                line=p.lineName,
                line_id=p.lineId,
                mode=p.modeName,
                destination=_destination(p),
                platform=_clean(p.platformName),
                expected=p.expectedArrival,
                vehicle=_clean(p.vehicleId),
            )
            for p in ordered
        ),
    )


def parse_arrivals_json(stop_id: str, text: str | bytes) -> StopArrivals:
    return arrivals_from_wire(stop_id, _WirePredictions.model_validate_json(text).root)


# -- simulated -----------------------------------------------------------------------------

_SIM_LINES = (
    ("bakerloo", "Bakerloo", "tube"),
    ("central", "Central", "tube"),
    ("circle", "Circle", "tube"),
    ("district", "District", "tube"),
    ("hammersmith-city", "Hammersmith & City", "tube"),
    ("jubilee", "Jubilee", "tube"),
    ("metropolitan", "Metropolitan", "tube"),
    ("northern", "Northern", "tube"),
    ("piccadilly", "Piccadilly", "tube"),
    ("victoria", "Victoria", "tube"),
    ("waterloo-city", "Waterloo & City", "tube"),
    ("dlr", "DLR", "dlr"),
    ("elizabeth", "Elizabeth line", "elizabeth-line"),
    ("liberty", "Liberty", "overground"),
    ("lioness", "Lioness", "overground"),
    ("mildmay", "Mildmay", "overground"),
    ("suffragette", "Suffragette", "overground"),
    ("weaver", "Weaver", "overground"),
    ("windrush", "Windrush", "overground"),
)
_SIM_PROBLEMS = (
    (9, "Minor Delays", "minor delays due to an earlier signal failure."),
    (6, "Severe Delays", "severe delays due to a faulty train. Tickets are being accepted."),
    (5, "Part Closure", "no service between two stations due to planned engineering work."),
    (3, "Part Suspended", "no service on part of the line while we fix a track fault."),
)
_SIM_PERIOD = timedelta(minutes=20)


class SimulatedLineStatus:
    """Mostly good service; every 20 minutes a few lines get a (made-up) problem.

    Between 01:00 and 05:00 UTC tube lines show TfL's overnight "Service Closed".
    """

    def __init__(self, modes: Sequence[str]) -> None:
        self.modes = tuple(modes)

    def sample(self, now: datetime) -> LineStatus:
        epoch = int(now.timestamp() // _SIM_PERIOD.total_seconds())
        night = 1 <= now.astimezone(UTC).hour < 5  # noqa: PLR2004 - roughly London's night
        lines = []
        for i, (line_id, name, mode) in enumerate(_SIM_LINES):
            if mode not in self.modes:
                continue
            seed = hashlib.sha256(f"{epoch}:{line_id}".encode()).digest()[0]
            if night and mode == "tube":
                state = LineState(severity=20, description="Service Closed")
            elif seed % 5 == 0 or (i + epoch) % 9 == 0:
                severity, text, why = _SIM_PROBLEMS[seed % len(_SIM_PROBLEMS)]
                state = LineState(
                    severity=severity, description=text, reason=f"{name.upper()}: {why} (SIM)"
                )
            else:
                state = LineState(severity=GOOD_SERVICE, description="Good Service")
            lines.append(Line(id=line_id, name=name, mode=mode, statuses=(state,)))
        return LineStatus(lines=tuple(lines))


_SIM_ROUTES = (
    ("24", "24", "bus", "Pimlico", 6),
    ("88", "88", "bus", "Clapham Common", 8),
    ("N87", "n87", "bus", "Kingston", 15),
    ("Victoria", "victoria", "tube", "Brixton", 3),
    ("Victoria", "victoria", "tube", "Walthamstow Central", 3),
    ("Central", "central", "tube", "Ealing Broadway", 4),
)


class SimulatedArrivals:
    """Buses and trains at fixed headways (each its own phase), as a function of ``now``."""

    def __init__(self, stop_id: str) -> None:
        self.stop_id = stop_id

    def sample(self, now: datetime) -> StopArrivals:
        out = []
        t = now.timestamp()
        for k, (name, line_id, mode, destination, headway) in enumerate(_SIM_ROUTES):
            period = headway * 60
            phase = (t + k * 97) % period
            for n in range(3):
                seconds = period - phase + n * period
                out.append(
                    Arrival(
                        line=name,
                        line_id=line_id,
                        mode=mode,
                        destination=destination,
                        platform=None if mode == "bus" else f"Platform {k + 1}",
                        expected=now + timedelta(seconds=round(seconds)),
                    )
                )
        out.sort(key=lambda a: a.expected)
        return StopArrivals(stop_id=self.stop_id, stop_name="Simulated Stop", arrivals=tuple(out))


# -- providers -----------------------------------------------------------------------------


def _key_params(app_key: str | None) -> dict[str, str | int | float]:
    return {"app_key": app_key} if app_key else {}


class TflLineStatus(Provider[LineStatus]):
    """Status of every line of the given modes (one request)."""

    id = "tfl-status"
    refresh_interval = timedelta(minutes=2)
    stale_after = timedelta(minutes=15)
    timeout = timedelta(seconds=15)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(seconds=30)
    source = "api.tfl.gov.uk"

    def __init__(self, modes: Sequence[str], *, app_key: str | None = None) -> None:
        self.modes = tuple(sorted(set(modes)))
        self._app_key = app_key

    @property
    def params(self) -> tuple[Hashable, ...]:
        return self.modes

    async def fetch(self, client: httpx.AsyncClient) -> LineStatus:
        url = f"{BASE}/Line/Mode/{','.join(self.modes)}/Status"
        wire = await get_json(client, url, _WireLines, params=_key_params(self._app_key))
        return status_from_wire(wire.root)

    def simulated(self) -> SimulatedLineStatus:
        return SimulatedLineStatus(self.modes)


class TflArrivals(Provider[StopArrivals]):
    """Predicted arrivals at one StopPoint (a bus stop or a station's NaPTAN id)."""

    id = "tfl-arrivals"
    refresh_interval = timedelta(seconds=30)
    stale_after = timedelta(minutes=3)
    timeout = timedelta(seconds=15)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(seconds=30)
    source = "api.tfl.gov.uk"

    def __init__(self, stop_id: str, *, app_key: str | None = None) -> None:
        self.stop_id = stop_id
        self._app_key = app_key

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.stop_id,)

    async def fetch(self, client: httpx.AsyncClient) -> StopArrivals:
        url = f"{BASE}/StopPoint/{self.stop_id}/Arrivals"
        wire = await get_json(client, url, _WirePredictions, params=_key_params(self._app_key))
        return arrivals_from_wire(self.stop_id, wire.root)

    def simulated(self) -> SimulatedArrivals:
        return SimulatedArrivals(self.stop_id)
