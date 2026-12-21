"""UK rail departure and arrival boards from the Rail Data Marketplace "Live Departure
Board" product (Darwin LDBWS as REST/JSON). **Requires a free RDM subscription and its
consumer key.**

``GET {base}/api/20220120/GetDepBoardWithDetails/{CRS}?numRows&filterCrs&filterType
&timeOffset&timeWindow`` with the header ``x-apikey``; ``{base}`` is the product's
URL as shown on raildata.org.uk, e.g.
``https://api1.raildata.org.uk/1010-live-departure-board-dep1_2/LDBWS``. The answer
is a ``StationBoardWithDetails``: ``generatedAt``, ``locationName``, ``crs``,
``filterLocationName``, ``nrccMessages[{"Value": html}]``, ``platformAvailable`` and
``trainServices``/``busServices`` with ``std``/``etd`` (or ``sta``/``eta``),
``platform``, ``operator``, ``isCancelled``, ``cancelReason``, ``delayReason``,
``length``, ``origin``/``destination`` and ``subsequentCallingPoints[{callingPoint:
[...]}]``. Field names are from the product's published Swagger document. Live departures
were verified against Wandsworth Town on 2026-11-29; edge cases use fixtures. The base URL
is user-supplied, so requests go through the SSRF guard (public addresses only).
See docs/data-sources.md.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections.abc import Hashable, Sequence
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, Field

from pixelhub.providers.base import Provider
from pixelhub.providers.netguard import (
    check_content_type,
    guarded_client,
    read_limited,
    system_resolver,
)

if TYPE_CHECKING:
    from pixelhub.providers.netguard import Resolver

UK = ZoneInfo("Europe/London")
DEFAULT_BASE_URL = "https://api1.raildata.org.uk/1010-live-departure-board-dep1_2/LDBWS"
API_VERSION = "20220120"
OPERATIONS = {"departures": "GetDepBoardWithDetails", "arrivals": "GetArrBoardWithDetails"}
ATTRIBUTION = "Train times: National Rail Enquiries (Darwin) via the Rail Data Marketplace"
ATTRIBUTION_URL = "https://raildata.org.uk/"
MAX_ROWS = 9
"""The WithDetails operations accept 0 < numRows < 10."""
MAX_BYTES = 400_000
BoardKind = Literal["departures", "arrivals"]
FilterType = Literal["to", "from"]
_TAGS = re.compile(r"<[^>]+>")
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class CallingPoint(_Frozen):
    name: str
    crs: str | None = None
    scheduled: str | None = None
    """``HH:MM``, UK local time."""
    estimate: str | None = None
    """``On time``, ``HH:MM``, ``Cancelled``, ``Delayed``, ``No report`` (or an actual time)."""
    cancelled: bool = False


class Service(_Frozen):
    service_id: str | None = None
    kind: str = "train"
    """``train``, ``bus`` (replacement) or ``ferry``."""
    scheduled: str | None = None
    """``std`` (departures) or ``sta`` (arrivals), ``HH:MM`` UK local time."""
    estimate: str | None = None
    """``etd``/``eta`` exactly as Darwin gives it."""
    place: str
    """Destination (departures) or origin (arrivals); several joined with ``&``."""
    via: str | None = None
    platform: str | None = None
    operator: str | None = None
    operator_code: str | None = None
    cancelled: bool = False
    cancel_reason: str | None = None
    delay_reason: str | None = None
    coaches: int | None = None
    calling_at: tuple[CallingPoint, ...] = ()


class StationBoard(_Frozen):
    crs: str
    name: str
    kind: BoardKind
    generated_at: datetime
    filter_name: str | None = None
    platforms: bool = True
    messages: tuple[str, ...] = ()
    services: tuple[Service, ...] = ()


# -- the wire format -----------------------------------------------------------------------


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class _WireLocation(_Wire):
    locationName: str | None = None  # noqa: N815 - the wire name
    crs: str | None = None
    via: str | None = None


class _WireCallingPoint(_Wire):
    locationName: str | None = None  # noqa: N815
    crs: str | None = None
    st: str | None = None
    et: str | None = None
    at: str | None = None
    isCancelled: bool | None = None  # noqa: N815


class _WireCallingPoints(_Wire):
    callingPoint: list[_WireCallingPoint] | None = None  # noqa: N815


class _WireService(_Wire):
    serviceID: str | None = None  # noqa: N815
    serviceType: str | None = None  # noqa: N815
    std: str | None = None
    etd: str | None = None
    sta: str | None = None
    eta: str | None = None
    platform: str | None = None
    operator: str | None = None
    operatorCode: str | None = None  # noqa: N815
    isCancelled: bool | None = None  # noqa: N815
    cancelReason: str | None = None  # noqa: N815
    delayReason: str | None = None  # noqa: N815
    length: int | None = None
    origin: list[_WireLocation] | None = None
    destination: list[_WireLocation] | None = None
    subsequentCallingPoints: list[_WireCallingPoints] | None = None  # noqa: N815


class _WireMessage(_Wire):
    value: str | None = Field(default=None, alias="Value")


class _WireBoard(_Wire):
    generatedAt: datetime  # noqa: N815
    locationName: str | None = None  # noqa: N815
    crs: str | None = None
    filterLocationName: str | None = None  # noqa: N815
    platformAvailable: bool | None = None  # noqa: N815
    nrccMessages: list[_WireMessage | str] | None = None  # noqa: N815
    trainServices: list[_WireService] | None = None  # noqa: N815
    busServices: list[_WireService] | None = None  # noqa: N815
    ferryServices: list[_WireService] | None = None  # noqa: N815


def plain_text(markup: str) -> str:
    """NRCC messages are HTML fragments: tags dropped, entities decoded, spaces collapsed."""
    return " ".join(html.unescape(_TAGS.sub(" ", markup)).split())


def _clean(text: str | None) -> str | None:
    text = " ".join((text or "").split())
    return text or None


def _places(locations: list[_WireLocation] | None) -> tuple[str, str | None]:
    names = [loc.locationName for loc in locations or [] if loc.locationName]
    vias = [loc.via for loc in locations or [] if loc.via]
    return (" & ".join(names) or "--"), _clean(vias[0]) if vias else None


def _service(w: _WireService, kind: BoardKind, default_type: str) -> Service:
    place, via = _places(w.destination if kind == "departures" else w.origin)
    points = [p for group in w.subsequentCallingPoints or [] for p in group.callingPoint or []]
    return Service(
        service_id=w.serviceID,
        kind=(w.serviceType or default_type).lower(),
        scheduled=w.std if kind == "departures" else w.sta,
        estimate=_clean(w.etd if kind == "departures" else w.eta),
        place=place,
        via=via,
        platform=_clean(w.platform),
        operator=_clean(w.operator),
        operator_code=_clean(w.operatorCode),
        cancelled=bool(w.isCancelled),
        cancel_reason=_clean(w.cancelReason),
        delay_reason=_clean(w.delayReason),
        coaches=w.length or None,
        calling_at=tuple(
            CallingPoint(
                name=p.locationName or p.crs or "--",
                crs=p.crs if p.crs != "???" else None,
                scheduled=p.st,
                estimate=_clean(p.at or p.et),
                cancelled=bool(p.isCancelled),
            )
            for p in points
        ),
    )


def board_from_wire(w: _WireBoard, crs: str, kind: BoardKind) -> StationBoard:
    services = [_service(s, kind, "train") for s in w.trainServices or []]
    services += [_service(s, kind, "bus") for s in w.busServices or []]
    services += [_service(s, kind, "ferry") for s in w.ferryServices or []]
    generated = w.generatedAt.astimezone(UK)
    services.sort(key=lambda s: service_time(s.scheduled, generated) or generated)
    messages = []
    for m in w.nrccMessages or []:
        text = plain_text(m if isinstance(m, str) else m.value or "")
        if text:
            messages.append(text)
    return StationBoard(
        crs=(w.crs or crs).upper(),
        name=w.locationName or crs,
        kind=kind,
        generated_at=w.generatedAt,
        filter_name=_clean(w.filterLocationName),
        platforms=w.platformAvailable is not False,
        messages=tuple(messages),
        services=tuple(services),
    )


def parse_board_json(text: str | bytes, crs: str, kind: BoardKind = "departures") -> StationBoard:
    return board_from_wire(_WireBoard.model_validate_json(text), crs, kind)


def service_time(hhmm: str | None, around: datetime) -> datetime | None:
    """``HH:MM`` (UK local) as the datetime nearest to ``around`` (handles midnight)."""
    match = _HHMM.fullmatch((hhmm or "").strip())
    if match is None:
        return None
    local = around.astimezone(UK)
    at = time(int(match.group(1)), int(match.group(2)))
    best: datetime | None = None
    for days in (-1, 0, 1):
        candidate = datetime.combine(local.date() + timedelta(days=days), at, UK)
        if best is None or abs(candidate - local) < abs(best - local):
            best = candidate
    return best


# -- simulated -----------------------------------------------------------------------------

_SIM_ROUTES = (
    ("Leeds", "GR", "London North Eastern Railway", ("Stevenage", "Peterborough", "Doncaster"), 9),
    ("Cambridge", "GN", "Great Northern", ("Finsbury Park", "Stevenage", "Royston"), 8),
    ("Edinburgh", "GR", "London North Eastern Railway", ("Peterborough", "York", "Newcastle"), 10),
    ("Peterborough", "TL", "Thameslink", ("Finsbury Park", "Hitchin", "Huntingdon"), 8),
    ("Hull", "HT", "Hull Trains", ("Grantham", "Doncaster", "Selby"), 5),
    ("Welwyn Garden City", "GN", "Great Northern", ("Finsbury Park", "Alexandra Palace"), 6),
)
_SIM_SPACING_MIN = 6
_SIM_MESSAGE = (
    "Disruption between Peterborough and Doncaster: trains may be delayed by up to "
    "20 minutes. (Simulated message.)"
)
_SIM_REASONS = (
    "This train has been delayed by a fault with the signalling system",
    "This train has been cancelled because of a shortage of train crew",
)


class SimulatedBoard:
    """A realistic board for any station, a function of ``now`` only: a service every
    six minutes, some late, one in eleven cancelled, a rail replacement bus each hour
    and an NRCC message. Operators and places are real; the services are not."""

    def __init__(self, crs: str, kind: BoardKind) -> None:
        self.crs, self.kind = crs, kind

    def _service(self, slot: int) -> Service:
        start = datetime.fromtimestamp(slot * _SIM_SPACING_MIN * 60, UK)
        seed = hashlib.sha256(f"{self.crs}{slot}".encode()).digest()
        place, code, operator, stops, coaches = _SIM_ROUTES[seed[0] % len(_SIM_ROUTES)]
        late = (0, 0, 0, 0, 3, 8, 17)[seed[1] % 7]
        cancelled = slot % 11 == 0
        bus = slot % 10 == 5  # noqa: PLR2004
        estimate = "Cancelled" if cancelled else "On time"
        if late and not cancelled:
            estimate = (start + timedelta(minutes=late)).strftime("%H:%M")
        points = tuple(
            CallingPoint(
                name=name,
                scheduled=(start + timedelta(minutes=12 * (i + 1))).strftime("%H:%M"),
                estimate="Cancelled" if cancelled else "On time",
                cancelled=cancelled,
            )
            for i, name in enumerate((*stops, place))
        )
        return Service(
            service_id=f"SIM{slot}",
            kind="bus" if bus else "train",
            scheduled=start.strftime("%H:%M"),
            estimate=estimate,
            place=place,
            platform=None if bus else str(1 + seed[2] % 11),
            operator=operator,
            operator_code=code,
            cancelled=cancelled,
            cancel_reason=_SIM_REASONS[1] if cancelled else None,
            delay_reason=_SIM_REASONS[0] if late >= 5 and not cancelled else None,  # noqa: PLR2004
            coaches=None if bus else coaches,
            calling_at=points,
        )

    def sample(self, now: datetime) -> StationBoard:
        first = int(now.timestamp() // (_SIM_SPACING_MIN * 60)) + 1
        return StationBoard(
            crs=self.crs,
            name=f"{self.crs} (simulated)",
            kind=self.kind,
            generated_at=now,
            messages=(_SIM_MESSAGE,),
            services=tuple(self._service(slot) for slot in range(first, first + MAX_ROWS)),
        )


# -- the provider --------------------------------------------------------------------------


def normalise_base_url(url: str) -> str:
    """The product's base URL: anything from ``/api/`` on (an operation pasted from the
    RDM page) is dropped, as is a trailing slash."""
    url = url.strip()
    cut = url.find("/api/")
    if cut != -1:
        url = url[:cut]
    return url.rstrip("/")


class RailBoardError(Exception):
    """The service answered with something that is not a board."""


class RailDataBoard(Provider[StationBoard]):
    """One station's live board (Rail Data Marketplace LDB; key required)."""

    id = "raildata-ldb"
    refresh_interval = timedelta(seconds=60)
    stale_after = timedelta(minutes=5)
    timeout = timedelta(seconds=15)
    min_request_interval = timedelta(seconds=1)
    backoff_base = timedelta(seconds=30)
    source = "raildata.org.uk"

    def __init__(
        self,
        crs: str,
        *,
        api_key: str | None,
        base_url: str = DEFAULT_BASE_URL,
        kind: BoardKind = "departures",
        rows: int = MAX_ROWS,
        filter_crs: str | None = None,
        filter_type: FilterType = "to",
        time_offset: int = 0,
        time_window: int = 120,
        refresh: timedelta = timedelta(seconds=60),
        resolver: Resolver | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.crs = crs.upper()
        self.base_url = normalise_base_url(base_url)
        self.kind = kind
        self.rows = max(1, min(MAX_ROWS, rows))
        self.filter_crs = filter_crs.upper() if filter_crs else None
        self.filter_type = filter_type
        self.time_offset, self.time_window = time_offset, time_window
        self.refresh_interval = refresh
        self.stale_after = max(refresh * 5, timedelta(minutes=5))
        self._api_key = api_key
        self._resolver = resolver
        self._transport = transport

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (
            self.base_url,
            self.crs,
            self.kind,
            self.rows,
            self.filter_crs,
            self.filter_type,
            self.time_offset,
            self.time_window,
            int(self.refresh_interval.total_seconds()),
        )

    def url(self) -> httpx.URL:
        query: dict[str, str | int] = {"numRows": self.rows}
        if self.filter_crs:
            query |= {"filterCrs": self.filter_crs, "filterType": self.filter_type}
        if self.time_offset:
            query["timeOffset"] = self.time_offset
        query["timeWindow"] = self.time_window
        path = f"{self.base_url}/api/{API_VERSION}/{OPERATIONS[self.kind]}/{self.crs}"
        return httpx.URL(path, params=query)

    async def fetch(self, client: httpx.AsyncClient) -> StationBoard:
        del client  # the base URL is user-supplied: never the shared client
        if not self._api_key:
            raise RailBoardError("A key is required for live rail departures")
        resolver = self._resolver or system_resolver
        async with guarded_client(
            timeout=12.0, inner=self._transport, resolver=resolver
        ) as guarded:
            headers = {"x-apikey": self._api_key, "Accept": "application/json"}
            async with guarded.stream("GET", self.url(), headers=headers) as response:
                response.raise_for_status()
                check_content_type(response, ("application/json",))
                body = await read_limited(response, MAX_BYTES)
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise RailBoardError("the answer is not JSON") from exc
        return board_from_wire(_WireBoard.model_validate(data), self.crs, self.kind)

    def simulated(self) -> SimulatedBoard:
        return SimulatedBoard(self.crs, self.kind)


def estimate_is_time(estimate: str | None) -> bool:
    return bool(_HHMM.fullmatch((estimate or "").rstrip("*")))


def stations_text(points: Sequence[CallingPoint]) -> str:
    """``Stevenage, Peterborough and Leeds``."""
    names = [p.name for p in points if not p.cancelled]
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"
