"""Adapters for the specific reports the owner selected. No position extrapolation."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, ValidationError

from pixelhub.providers.adsb import Traffic
from pixelhub.providers.raildata import StationBoard

Mode = Literal["road", "flight", "train", "ship"]
Latitude = Annotated[float, Field(strict=True, ge=-90, le=90)]
Longitude = Annotated[float, Field(strict=True, ge=-180, le=180)]
Point = tuple[Latitude, Longitude]
MAX_SHIPS = 512


class Report(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, frozen=True, str_strip_whitespace=True
    )
    id: str = Field(min_length=1, max_length=96)
    observed_at: AwareDatetime
    status: str = Field(min_length=1, max_length=48)
    origin: str = Field(default="", max_length=64)
    destination: str = Field(default="", max_length=64)
    position: Point | None = None
    progress: float | None = Field(default=None, strict=True, ge=0, le=100)
    eta: AwareDatetime | None = None
    detail: str = Field(default="", max_length=96)


class Vessel(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, str_strip_whitespace=True)
    mmsi: int = Field(strict=True, gt=0, le=999999999)
    name: str | None = Field(default=None, max_length=64)
    last_seen: AwareDatetime
    lat: Latitude
    lon: Longitude
    speed_kn: float | None = Field(default=None, strict=True, ge=0, lt=102.3)


def ship(data: JsonValue, target: str, now: datetime) -> Report | None:
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) > MAX_SHIPS:
        raise ValueError("Bad vessel feed")
    latest = None
    for row in rows:
        try:
            vessel = Vessel.model_validate(row)
        except ValidationError:
            continue
        if (
            str(vessel.mmsi) == target
            and vessel.last_seen <= now
            and (not latest or latest.last_seen < vessel.last_seen)
        ):
            latest = vessel
    if not latest:
        return None
    speed = f"{latest.speed_kn:.1f} kt" if latest.speed_kn is not None else "-- kt"
    return Report(
        id=latest.name or target,
        observed_at=latest.last_seen,
        position=(latest.lat, latest.lon),
        status=speed,
        detail=f"MMSI {target}",
    )


def flight(traffic: Traffic, target: str, fetched: datetime) -> Report | None:
    found = [
        a for a in traffic.aircraft if target.upper() in (a.hex.upper(), a.callsign, a.registration)
    ]
    if len(found) != 1:
        return None
    plane = found[0]
    stamp = (traffic.observed_at or fetched) - timedelta(seconds=plane.seen_s or 0)
    altitude = f"{plane.altitude_ft} ft" if plane.altitude_ft is not None else "-- ft"
    speed = f"{plane.ground_speed_kt:.0f} kt" if plane.ground_speed_kt is not None else "-- kt"
    return Report(
        id=plane.callsign or plane.registration or target,
        observed_at=stamp,
        position=(plane.latitude, plane.longitude),
        status="On ground" if plane.on_ground else altitude,
        detail=f"{plane.registration or plane.hex.upper()} · {speed}",
    )


def train(board: StationBoard, target: str) -> Report | None:
    matches = [s for s in board.services if target in (s.scheduled, s.service_id)]
    if len(matches) != 1:
        return None
    item = matches[0]
    return Report(
        id=f"{board.crs} {item.scheduled or '--'}",
        observed_at=board.generated_at,
        origin=board.name,
        destination=item.place,
        status="Cancelled" if item.cancelled else item.estimate or "--",
        detail=f"Platform {item.platform or '--'} · {item.operator or '--'}",
    )


def sample(mode: Mode, now: datetime) -> Report:
    name, origin, destination, position, detail = {
        "road": ("Coast drive", "Bristol", "Brighton", (51.07, -1.79), "A36  ·  86 km covered"),
        "ship": ("Meridian", "Dover", "Calais", (51.02, 1.56), "13.2 kt"),
        "train": ("PAD 08:15", "Paddington", "Reading", (51.52, -0.61), "Platform 8"),
        "flight": ("PH 418", "London", "Paris", (50.58, 1.13), "31,000 ft  ·  410 kt"),
    }[mode]
    return Report(
        id=name,
        origin=origin,
        destination=destination,
        position=position,
        observed_at=now,
        status="En route",
        progress=42,
        eta=now + timedelta(hours=1, minutes=12),
        detail=detail,
    )
