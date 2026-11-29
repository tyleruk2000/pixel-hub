"""NOAA Space Weather Prediction Center public JSON products, for HF radio conditions.

Four small documents per refresh from ``https://services.swpc.noaa.gov``:

* ``/products/summary/10cm-flux.json`` - the latest 10.7 cm solar flux (SFI), sfu;
* ``/products/noaa-planetary-k-index.json`` - 3-hourly planetary Kp with the matching
  ap value (``a_running``); the A index shown is the mean ap of the last 8 intervals;
* ``/products/noaa-scales.json`` - current NOAA R (radio blackout), S (radiation)
  and G (geomagnetic storm) scale levels;
* ``/json/goes/primary/xray-flares-latest.json`` - GOES X-ray background class and
  the latest flare's peak class.

No key, no published rate limit; NOAA data is public domain (credit NOAA SWPC,
do not imply endorsement). The products update every 1-3 hours, so a 15-minute
refresh is plenty. See docs/data-sources.md.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

from pixelhub.providers.base import Provider, get_json

if TYPE_CHECKING:
    import httpx

BASE = "https://services.swpc.noaa.gov"
FLUX_URL = f"{BASE}/products/summary/10cm-flux.json"
KP_URL = f"{BASE}/products/noaa-planetary-k-index.json"
SCALES_URL = f"{BASE}/products/noaa-scales.json"
FLARES_URL = f"{BASE}/json/goes/primary/xray-flares-latest.json"
ATTRIBUTION = "Space weather data: NOAA Space Weather Prediction Center"
ATTRIBUTION_URL = "https://www.swpc.noaa.gov/"
A_INDEX_INTERVALS = 8
"""Eight 3-hour intervals: a 24-hour A index."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class KpPoint(_Frozen):
    time: datetime
    """Start of the 3-hour interval."""
    kp: float
    ap: int | None


class SpaceWeather(_Frozen):
    sfi: float | None
    """10.7 cm solar flux, solar flux units."""
    sfi_time: datetime | None
    kp: float | None
    """The latest planetary K index (0-9, thirds)."""
    kp_time: datetime | None
    kp_history: tuple[KpPoint, ...]
    """Up to the last 8 intervals (24 hours), oldest first."""
    a_index: int | None
    """Mean ap over ``kp_history``: a running 24-hour planetary A index."""
    r_scale: int | None
    s_scale: int | None
    g_scale: int | None
    xray_class: str | None
    """Current GOES long-channel X-ray class, e.g. ``B3.9``."""
    flare_class: str | None
    """Peak class of the latest flare event."""
    flare_time: datetime | None


# -- wire format ---------------------------------------------------------------------------


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class _Timed(BaseModel):
    time_tag: datetime

    @field_validator("time_tag")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return _aware(value)


class _Flux(_Timed):
    flux: float


class _FluxList(RootModel[list[_Flux]]):
    pass


class _Kp(_Timed):
    Kp: float = Field(ge=0, le=9)
    a_running: int | None = None


class _KpList(RootModel[list[_Kp]]):
    pass


class _Scale(BaseModel):
    Scale: str | None = None


class _ScaleDay(BaseModel):
    R: _Scale = Field(default_factory=_Scale)
    S: _Scale = Field(default_factory=_Scale)
    G: _Scale = Field(default_factory=_Scale)


class _Scales(RootModel[dict[str, _ScaleDay]]):
    pass


class _Flare(_Timed):
    current_class: str | None = None
    max_class: str | None = None
    max_time: datetime | None = None


class _FlareList(RootModel[list[_Flare]]):
    pass


def _level(scale: _Scale) -> int | None:
    try:
        return int(scale.Scale) if scale.Scale is not None else None
    except ValueError:
        return None


def build(flux: _FluxList, kp: _KpList, scales: _Scales, flares: _FlareList) -> SpaceWeather:
    latest_flux = max(flux.root, key=lambda f: f.time_tag, default=None)
    points = sorted(kp.root, key=lambda k: k.time_tag)[-A_INDEX_INTERVALS:]
    history = tuple(KpPoint(time=p.time_tag, kp=p.Kp, ap=p.a_running) for p in points)
    aps = [p.ap for p in history if p.ap is not None]
    now_scales = scales.root.get("0")
    flare = max(flares.root, key=lambda f: f.time_tag, default=None)
    return SpaceWeather(
        sfi=latest_flux.flux if latest_flux else None,
        sfi_time=latest_flux.time_tag if latest_flux else None,
        kp=history[-1].kp if history else None,
        kp_time=history[-1].time if history else None,
        kp_history=history,
        a_index=round(sum(aps) / len(aps)) if len(aps) == A_INDEX_INTERVALS else None,
        r_scale=_level(now_scales.R) if now_scales else None,
        s_scale=_level(now_scales.S) if now_scales else None,
        g_scale=_level(now_scales.G) if now_scales else None,
        xray_class=flare.current_class if flare else None,
        flare_class=flare.max_class if flare else None,
        flare_time=_aware(flare.max_time) if flare and flare.max_time else None,
    )


def parse_payloads(flux: str, kp: str, scales: str, flares: str) -> SpaceWeather:
    """Build from recorded response bodies (tests)."""
    return build(
        _FluxList.model_validate_json(flux),
        _KpList.model_validate_json(kp),
        _Scales.model_validate_json(scales),
        _FlareList.model_validate_json(flares),
    )


# -- simulation ----------------------------------------------------------------------------


def _kp_to_ap(kp: float) -> int:
    """The standard Kp -> ap conversion table (thirds rounded to the nearest step)."""
    table = (0, 2, 3, 4, 5, 6, 7, 9, 12, 15, 18, 22, 27, 32, 39, 48, 56, 67, 80, 94, 111,
             132, 154, 179, 207, 236, 300, 400)  # fmt: skip
    return table[min(len(table) - 1, round(kp * 3))]


class SimulatedSpaceWeather:
    """A slow cycle from quiet to a G1 storm and back, with flux following a 27-day rhythm."""

    def sample(self, now: datetime) -> SpaceWeather:
        now = now.astimezone(UTC)
        slot0 = now.replace(hour=now.hour - now.hour % 3, minute=0, second=0, microsecond=0)
        history = []
        for i in range(A_INDEX_INTERVALS):
            at = slot0 - timedelta(hours=3 * (A_INDEX_INTERVALS - 1 - i))
            phase = at.timestamp() / 3600 / 30  # one storm cycle every ~8 days
            raw = 2.2 + 2.4 * math.sin(phase) + 0.8 * math.sin(phase * 5.3)
            kp = round(min(9.0, max(1 / 3, raw)) * 3) / 3
            history.append(KpPoint(time=at, kp=kp, ap=_kp_to_ap(kp)))
        days = now.timestamp() / 86400
        sfi = round(120 + 45 * math.sin(days / 27 * 2 * math.pi))
        kp_now = history[-1].kp
        flare_classes = ("B4.9", "C1.2", "C7.4", "M1.6", "B2.1", "X1.1")
        flare = flare_classes[int(days * 3) % len(flare_classes)]
        r = 3 if flare.startswith("X") else (1 if flare.startswith("M") else 0)
        return SpaceWeather(
            sfi=float(sfi),
            sfi_time=(now - timedelta(hours=3)).replace(minute=0, second=0, microsecond=0),
            kp=kp_now,
            kp_time=history[-1].time,
            kp_history=tuple(history),
            a_index=round(sum(p.ap or 0 for p in history) / len(history)),
            r_scale=r,
            s_scale=0,
            g_scale=max(0, min(5, math.floor(kp_now) - 4)),
            xray_class="B3.1",
            flare_class=flare,
            flare_time=now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=2),
        )


# -- the provider --------------------------------------------------------------------------


class SpaceWeatherProvider(Provider[SpaceWeather]):
    id = "noaa-swpc"
    refresh_interval = timedelta(minutes=15)
    stale_after = timedelta(hours=1)
    timeout = timedelta(seconds=20)
    backoff_base = timedelta(seconds=30)
    source = "swpc.noaa.gov"

    async def fetch(self, client: httpx.AsyncClient) -> SpaceWeather:
        flux, kp, scales, flares = await asyncio.gather(
            get_json(client, FLUX_URL, _FluxList),
            get_json(client, KP_URL, _KpList),
            get_json(client, SCALES_URL, _Scales),
            get_json(client, FLARES_URL, _FlareList, no_content=_FlareList([])),
        )
        return build(flux, kp, scales, flares)

    def simulated(self) -> SimulatedSpaceWeather:
        return SimulatedSpaceWeather()


# -- the HF heuristic ----------------------------------------------------------------------

BANDS: tuple[str, ...] = ("80-40", "30-20", "17-15", "12-10")
"""Band groups in metres, as amateur radio conditions boards show them."""

POOR, FAIR, GOOD = 0, 1, 2
CONDITION_NAMES = ("POOR", "FAIR", "GOOD")

# Minimum SFI for FAIR and GOOD, per band group, by day and by night.
_DAY_THRESHOLDS = {"80-40": (0, 0), "30-20": (0, 70), "17-15": (90, 120), "12-10": (110, 150)}
_NIGHT_THRESHOLDS = {"80-40": (0, 0), "30-20": (90, 150), "17-15": (150, 200), "12-10": (200, 260)}


def estimate_band(
    band: str, sfi: float | None, kp: float | None, r_scale: int | None, *, day: bool
) -> int | None:
    """A theoretical estimate of HF conditions (POOR/FAIR/GOOD) from SFI, Kp and R.

    This is **not** measured propagation. Rules (documented in docs/data-sources.md):
    higher bands need more solar flux (stricter at night, when the F layer weakens);
    geomagnetic activity lowers every band one step from Kp 4 and two from Kp 6;
    by day a radio blackout (R2) lowers every band one step and R3+ makes them poor.
    """
    if sfi is None or kp is None:
        return None
    fair, good = (_DAY_THRESHOLDS if day else _NIGHT_THRESHOLDS)[band]
    level = GOOD if sfi >= good else FAIR if sfi >= fair else POOR
    if kp >= 6:  # noqa: PLR2004
        level -= 2
    elif kp >= 4:  # noqa: PLR2004
        level -= 1
    if day and r_scale is not None:
        if r_scale >= 3:  # noqa: PLR2004
            level = POOR
        elif r_scale == 2:  # noqa: PLR2004
            level -= 1
    return max(POOR, level)


def geomagnetic_state(kp: float | None) -> str | None:
    """NOAA's wording for the K index: quiet, unsettled, active, storm."""
    if kp is None:
        return None
    if kp < 3:  # noqa: PLR2004
        return "QUIET"
    if kp < 4:  # noqa: PLR2004
        return "UNSETTLED"
    if kp < 5:  # noqa: PLR2004
        return "ACTIVE"
    return "STORM"


def is_daytime(latitude: float, longitude: float, at: datetime) -> bool:
    """Sun above the horizon (NOAA's simple solar-position approximation)."""
    at = at.astimezone(UTC)
    day_of_year = at.timetuple().tm_yday
    hour = at.hour + at.minute / 60
    gamma = 2 * math.pi / 365 * (day_of_year - 1 + (hour - 12) / 24)
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    solar_minutes = hour * 60 + eqtime + 4 * longitude
    hour_angle = math.radians(solar_minutes / 4 - 180)
    lat = math.radians(latitude)
    elevation = math.asin(
        math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(hour_angle)
    )
    return elevation > math.radians(-0.833)


def kp_values(history: Sequence[KpPoint]) -> list[float | None]:
    return [p.kp for p in history]
