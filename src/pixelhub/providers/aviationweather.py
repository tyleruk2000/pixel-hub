"""AviationWeather.gov Data API (NOAA/NWS Aviation Weather Center): METAR and TAF.

Endpoints ``https://aviationweather.gov/api/data/metar`` and ``.../taf`` with
``ids=<ICAO,...>&format=json`` (no key). The service asks for a custom
User-Agent, at most 100 requests a minute, and requests "limited in scope and
frequency"; ``204 No Content`` means "valid, but no data". NWS information is
public domain; do not imply NWS endorsement. See docs/data-sources.md.

Flight category: the API's ``fltCat`` is used when present; otherwise it is
computed with the FAA rules in ``flight_category``. The FAA categories are a US
convention, so for stations outside the US it is labelled indicative.
"""

from __future__ import annotations

import re
from collections.abc import Hashable, Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

METAR_URL = "https://aviationweather.gov/api/data/metar"
TAF_URL = "https://aviationweather.gov/api/data/taf"
ATTRIBUTION = "METAR/TAF from AviationWeather.gov (NOAA/NWS); not for flight planning"
ATTRIBUTION_URL = "https://aviationweather.gov/data/api/"
MAX_STATIONS = 10
ICAO_PATTERN = r"^[A-Z][A-Z0-9]{3}$"
HPA_PER_INHG = 33.8638866667
US_PREFIXES = ("K", "PA", "PH", "PG", "PF", "PO", "PP", "TJ", "TI")
"""ICAO prefixes of US stations (contiguous states, Alaska, Hawaii, Guam, PR, USVI)."""
CEILING_COVERS = frozenset({"BKN", "OVC", "OVX", "VV"})


class FlightCategory(StrEnum):
    VFR = "VFR"
    MVFR = "MVFR"
    IFR = "IFR"
    LIFR = "LIFR"


_RANK = {
    FlightCategory.VFR: 0,
    FlightCategory.MVFR: 1,
    FlightCategory.IFR: 2,
    FlightCategory.LIFR: 3,
}


def flight_category(ceiling_ft: int | None, visibility_sm: float | None) -> FlightCategory | None:
    """FAA categories (AIM 7-1-7), the worse of ceiling and visibility; None if both unknown.

    LIFR: ceiling < 500 ft or visibility < 1 SM. IFR: ceiling 500 to < 1 000 ft or
    visibility 1 to < 3 SM. MVFR: ceiling 1 000 to 3 000 ft or visibility 3 to 5 SM.
    VFR: ceiling above 3 000 ft (or none) and visibility above 5 SM.
    """
    if ceiling_ft is None and visibility_sm is None:
        return None
    by_ceiling = FlightCategory.VFR
    if ceiling_ft is not None:
        if ceiling_ft < 500:  # noqa: PLR2004
            by_ceiling = FlightCategory.LIFR
        elif ceiling_ft < 1000:  # noqa: PLR2004
            by_ceiling = FlightCategory.IFR
        elif ceiling_ft <= 3000:  # noqa: PLR2004
            by_ceiling = FlightCategory.MVFR
    by_visibility = FlightCategory.VFR
    if visibility_sm is not None:
        if visibility_sm < 1:
            by_visibility = FlightCategory.LIFR
        elif visibility_sm < 3:  # noqa: PLR2004
            by_visibility = FlightCategory.IFR
        elif visibility_sm <= 5:  # noqa: PLR2004
            by_visibility = FlightCategory.MVFR
    return max(by_ceiling, by_visibility, key=_RANK.__getitem__)


def is_us_station(icao: str) -> bool:
    return icao.upper().startswith(US_PREFIXES)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Cloud(_Frozen):
    cover: str
    """FEW, SCT, BKN, OVC, OVX, VV (vertical visibility), CLR/SKC/NSC..."""
    base_ft: int | None = None
    """Above ground level."""


def ceiling(clouds: Sequence[Cloud], vertical_visibility_ft: int | None = None) -> int | None:
    """The lowest broken/overcast layer or vertical visibility, feet AGL."""
    bases = [c.base_ft for c in clouds if c.cover in CEILING_COVERS and c.base_ft is not None]
    if vertical_visibility_ft is not None:
        bases.append(vertical_visibility_ft)
    return min(bases) if bases else None


class Visibility(_Frozen):
    statute_miles: float
    plus: bool = False
    """``10+``/``6+``: at least this much (for 9999 m, the API reports ``6+``)."""


def parse_visibility(value: object) -> Visibility | None:
    """The API sends a number of statute miles, or a string such as ``"10+"``."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return Visibility(statute_miles=float(value))
    text = str(value).strip()
    plus = text.endswith("+")
    text = text.rstrip("+").strip()
    match = re.fullmatch(r"(?:(\d+)\s+)?(\d+)/(\d+)", text)
    try:
        if match:
            whole = int(match.group(1) or 0)
            miles = whole + int(match.group(2)) / int(match.group(3))
        else:
            miles = float(text)
    except (ValueError, ZeroDivisionError):
        return None
    return Visibility(statute_miles=miles, plus=plus)


class Metar(_Frozen):
    station: str
    name: str | None
    observed: datetime
    raw: str
    temperature_c: float | None
    dewpoint_c: float | None
    wind_direction: int | None
    """Degrees true the wind blows from; None if calm, variable or missing."""
    wind_variable: bool
    wind_kt: int | None
    gust_kt: int | None
    visibility: Visibility | None
    altimeter_hpa: float | None
    weather: str | None
    """Present weather, e.g. ``-RA BR``."""
    cover: str | None
    clouds: tuple[Cloud, ...]
    category: FlightCategory | None
    category_computed: bool
    """True if PixelHub derived the category (the API did not supply one)."""

    @property
    def ceiling_ft(self) -> int | None:
        return ceiling(self.clouds)

    @property
    def category_indicative(self) -> bool:
        """FAA categories are a US convention: elsewhere they are indicative only."""
        return not is_us_station(self.station)

    @property
    def altimeter_inhg(self) -> float | None:
        return None if self.altimeter_hpa is None else self.altimeter_hpa / HPA_PER_INHG


class TafPeriod(_Frozen):
    start: datetime
    end: datetime
    change: str | None
    """None for the opening group; FM, BECMG, TEMPO or PROB."""
    probability: int | None
    wind_direction: int | None
    wind_kt: int | None
    gust_kt: int | None
    visibility: Visibility | None
    weather: str | None
    clouds: tuple[Cloud, ...]
    vertical_visibility_ft: int | None
    category: FlightCategory | None
    """From the conditions in force during this group (stated elements over the
    prevailing ones); see ``parse_taf``."""


class Taf(_Frozen):
    station: str
    issued: datetime
    valid_from: datetime
    valid_to: datetime
    raw: str
    periods: tuple[TafPeriod, ...]


class StationReports(_Frozen):
    """One provider value: the latest METAR (and TAF, if asked) per requested station."""

    metars: tuple[Metar, ...] = ()
    tafs: tuple[Taf, ...] = ()

    def metar(self, station: str) -> Metar | None:
        return next((m for m in self.metars if m.station == station), None)

    def taf(self, station: str) -> Taf | None:
        return next((t for t in self.tafs if t.station == station), None)


# -- wire format ---------------------------------------------------------------------------


class _Cloud(BaseModel):
    cover: str
    base: int | None = None


class _Metar(BaseModel):
    icaoId: str  # noqa: N815 - the API's field names
    name: str | None = None
    obsTime: int  # noqa: N815
    rawOb: str  # noqa: N815
    temp: float | None = None
    dewp: float | None = None
    wdir: int | str | None = None
    wspd: int | None = None
    wgst: int | None = None
    visib: float | str | None = None
    altim: float | None = None
    wxString: str | None = None  # noqa: N815
    cover: str | None = None
    clouds: list[_Cloud] = Field(default_factory=list)
    fltCat: str | None = None  # noqa: N815


class _MetarList(RootModel[list[_Metar]]):
    pass


class _Fcst(BaseModel):
    timeFrom: int  # noqa: N815
    timeTo: int  # noqa: N815
    fcstChange: str | None = None  # noqa: N815
    probability: int | None = None
    wdir: int | str | None = None
    wspd: int | None = None
    wgst: int | None = None
    visib: float | str | None = None
    wxString: str | None = None  # noqa: N815
    vertVis: int | None = None  # noqa: N815
    clouds: list[_Cloud] = Field(default_factory=list)


class _Taf(BaseModel):
    icaoId: str  # noqa: N815
    issueTime: datetime  # noqa: N815
    validTimeFrom: int  # noqa: N815
    validTimeTo: int  # noqa: N815
    rawTAF: str  # noqa: N815
    fcsts: list[_Fcst] = Field(default_factory=list)

    @field_validator("issueTime")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class _TafList(RootModel[list[_Taf]]):
    pass


def _ts(value: int) -> datetime:
    return datetime.fromtimestamp(value, tz=UTC)


def _wind(value: int | str | None) -> tuple[int | None, bool]:
    if isinstance(value, int):
        return value, False
    return None, value == "VRB"


def _clouds(raw: Sequence[_Cloud]) -> tuple[Cloud, ...]:
    return tuple(Cloud(cover=c.cover, base_ft=c.base) for c in raw)


def parse_metars(raw: Sequence[_Metar]) -> tuple[Metar, ...]:
    out = []
    for m in raw:
        direction, variable = _wind(m.wdir)
        clouds = _clouds(m.clouds)
        visibility = parse_visibility(m.visib)
        try:
            category = FlightCategory(m.fltCat) if m.fltCat else None
        except ValueError:
            category = None
        computed = category is None
        if computed:
            ceiling_ft = ceiling(clouds)
            if m.cover == "CAVOK":
                ceiling_ft, visibility = None, visibility or Visibility(statute_miles=6, plus=True)
            category = flight_category(ceiling_ft, visibility.statute_miles if visibility else None)
        out.append(
            Metar(
                station=m.icaoId,
                name=m.name,
                observed=_ts(m.obsTime),
                raw=m.rawOb,
                temperature_c=m.temp,
                dewpoint_c=m.dewp,
                wind_direction=direction,
                wind_variable=variable,
                wind_kt=m.wspd,
                gust_kt=m.wgst,
                visibility=visibility,
                altimeter_hpa=m.altim,
                weather=m.wxString,
                cover=m.cover,
                clouds=clouds,
                category=category,
                category_computed=computed and category is not None,
            )
        )
    return tuple(out)


def _group_category(
    visibility: Visibility | None, clouds: tuple[Cloud, ...], vv: int | None
) -> FlightCategory | None:
    return flight_category(ceiling(clouds, vv), visibility.statute_miles if visibility else None)


def parse_taf(raw: _Taf) -> Taf:
    """Decode groups; a group's category uses its stated visibility/clouds and the
    prevailing (FM/BECMG) values for anything it does not state."""
    prevailing_vis: Visibility | None = None
    prevailing_clouds: tuple[Cloud, ...] = ()
    prevailing_vv: int | None = None
    periods = []
    for f in raw.fcsts:
        visibility = parse_visibility(f.visib)
        clouds = _clouds(f.clouds)
        temporary = f.fcstChange in ("TEMPO", "PROB")
        vis_in_force = visibility or prevailing_vis
        has_sky = bool(clouds) or f.vertVis is not None
        clouds_in_force = clouds if has_sky else prevailing_clouds
        vv_in_force = f.vertVis if has_sky else prevailing_vv
        if not temporary:
            if f.fcstChange in (None, "FM"):
                prevailing_vis, prevailing_clouds, prevailing_vv = visibility, clouds, f.vertVis
            else:  # BECMG changes only what it states
                prevailing_vis, prevailing_clouds, prevailing_vv = (
                    vis_in_force,
                    clouds_in_force,
                    vv_in_force,
                )
        direction, _variable = _wind(f.wdir)
        periods.append(
            TafPeriod(
                start=_ts(f.timeFrom),
                end=_ts(f.timeTo),
                change=f.fcstChange,
                probability=f.probability,
                wind_direction=direction,
                wind_kt=f.wspd,
                gust_kt=f.wgst,
                visibility=visibility,
                weather=f.wxString,
                clouds=clouds,
                vertical_visibility_ft=f.vertVis,
                category=_group_category(vis_in_force, clouds_in_force, vv_in_force),
            )
        )
    return Taf(
        station=raw.icaoId,
        issued=raw.issueTime,
        valid_from=_ts(raw.validTimeFrom),
        valid_to=_ts(raw.validTimeTo),
        raw=raw.rawTAF,
        periods=tuple(periods),
    )


def parse_metar_json(payload: str | bytes) -> tuple[Metar, ...]:
    return parse_metars(_MetarList.model_validate_json(payload).root)


def parse_taf_json(payload: str | bytes) -> tuple[Taf, ...]:
    return tuple(parse_taf(t) for t in _TafList.model_validate_json(payload).root)


# -- simulation ----------------------------------------------------------------------------

_SIM_CASES = (
    # wind dir, speed, gust, vis SM (plus), clouds, weather, temp, dew, hPa
    (250, 12, 22, (10.0, True), (("FEW", 3500), ("SCT", 12000)), None, 9.0, 3.0, 1012.0),
    (200, 8, None, (4.0, False), (("BKN", 2200), ("OVC", 4000)), "-RA", 7.0, 5.0, 1004.0),
    (None, 3, None, (2.0, False), (("OVC", 700),), "BR", 6.0, 6.0, 1009.0),
    (70, 6, None, (0.5, False), (("VV", 200),), "FG", 2.0, 2.0, 1028.0),
)


class SimulatedReports:
    """Rotates each station through VFR, MVFR, IFR and LIFR, one step per hour."""

    def __init__(self, stations: Sequence[str], *, with_taf: bool) -> None:
        self.stations = tuple(stations)
        self.with_taf = with_taf

    def _metar(self, station: str, index: int, now: datetime) -> Metar:
        observed = now.replace(minute=50, second=0, microsecond=0)
        if observed > now:
            observed -= timedelta(hours=1)
        wdir, wspd, wgst, (vis, plus), layers, wx, temp, dew, hpa = _SIM_CASES[
            (index + observed.hour) % len(_SIM_CASES)
        ]
        clouds = tuple(Cloud(cover=c, base_ft=b) for c, b in layers)
        visibility = Visibility(statute_miles=vis, plus=plus)
        stamp = observed.strftime("%d%H%MZ")
        wind = f"{wdir:03d}" if wdir is not None else "VRB"
        gust = f"G{wgst:02d}" if wgst else ""
        sky = " ".join(f"{c.cover}{(c.base_ft or 0) // 100:03d}" for c in clouds)
        raw = f"METAR {station} {stamp} {wind}{wspd:02d}{gust}KT {sky} SIMULATED"
        return Metar(
            station=station,
            name=f"{station} (simulated)",
            observed=observed,
            raw=raw,
            temperature_c=temp,
            dewpoint_c=dew,
            wind_direction=wdir,
            wind_variable=wdir is None,
            wind_kt=wspd,
            gust_kt=wgst,
            visibility=visibility,
            altimeter_hpa=hpa,
            weather=wx,
            cover=clouds[-1].cover if clouds else None,
            clouds=clouds,
            category=_group_category(visibility, clouds, None),
            category_computed=True,
        )

    def _taf(self, station: str, index: int, now: datetime) -> Taf:
        issued = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=now.hour % 6)
        periods = []
        for step in range(4):
            case = _SIM_CASES[(index + step) % len(_SIM_CASES)]
            wdir, wspd, wgst, (vis, plus), layers, wx = case[:6]
            clouds = tuple(Cloud(cover=c, base_ft=b) for c, b in layers)
            visibility = Visibility(statute_miles=vis, plus=plus)
            start = issued + timedelta(hours=6 * step)
            periods.append(
                TafPeriod(
                    start=start,
                    end=start + timedelta(hours=6),
                    change=None if step == 0 else ("TEMPO" if step == 2 else "FM"),  # noqa: PLR2004
                    probability=None,
                    wind_direction=wdir,
                    wind_kt=wspd,
                    gust_kt=wgst,
                    visibility=visibility,
                    weather=wx,
                    clouds=clouds,
                    vertical_visibility_ft=None,
                    category=_group_category(visibility, clouds, None),
                )
            )
        return Taf(
            station=station,
            issued=issued,
            valid_from=issued,
            valid_to=issued + timedelta(hours=24),
            raw=f"TAF {station} {issued:%d%H%MZ} SIMULATED",
            periods=tuple(periods),
        )

    def sample(self, now: datetime) -> StationReports:
        now = now.astimezone(UTC)
        metars = tuple(self._metar(s, i, now) for i, s in enumerate(self.stations))
        tafs = (
            tuple(self._taf(s, i, now) for i, s in enumerate(self.stations))
            if self.with_taf
            else ()
        )
        return StationReports(metars=metars, tafs=tafs)


# -- the provider --------------------------------------------------------------------------


def normalise_stations(stations: Sequence[str]) -> tuple[str, ...]:
    """Upper-case, de-duplicated, order kept."""
    return tuple(dict.fromkeys(s.strip().upper() for s in stations if s.strip()))


class AviationWeatherReports(Provider[StationReports]):
    """Latest METARs (and optionally TAFs) for up to ``MAX_STATIONS`` stations.

    One request per product covers all stations; METARs update about hourly (more
    often in changing weather), so polling every 5 minutes is polite and current.
    """

    id = "aviationweather"
    refresh_interval = timedelta(minutes=5)
    stale_after = timedelta(minutes=30)
    timeout = timedelta(seconds=15)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(seconds=30)
    source = "aviationweather.gov"

    def __init__(self, stations: Sequence[str], *, with_taf: bool = True) -> None:
        self.stations = normalise_stations(stations)[:MAX_STATIONS]
        self.with_taf = with_taf

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (",".join(self.stations), self.with_taf)

    async def fetch(self, client: httpx.AsyncClient) -> StationReports:
        ids = ",".join(self.stations)
        query = {"ids": ids, "format": "json"}
        metars = await get_json(
            client, METAR_URL, _MetarList, params=query, no_content=_MetarList([])
        )
        tafs = (
            await get_json(client, TAF_URL, _TafList, params=query, no_content=_TafList([]))
            if self.with_taf
            else _TafList([])
        )
        return StationReports(
            metars=parse_metars(metars.root), tafs=tuple(parse_taf(t) for t in tafs.root)
        )

    def simulated(self) -> SimulatedReports:
        return SimulatedReports(self.stations, with_taf=self.with_taf)
