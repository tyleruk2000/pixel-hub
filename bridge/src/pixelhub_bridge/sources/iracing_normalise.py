"""iRacing SDK values to protocol messages: pure functions, tested against fakes.

Variable names and units are the iRacing SDK's (irsdk_defines.h and the
variable list the sim publishes, e.g. ``Speed`` m/s, ``FuelLevel`` litres,
``FuelUsePerHour`` kg/h, ``LFwearM`` 0-1). Session data is the parsed session
info YAML (``WeekendInfo``, ``SessionInfo``, ``DriverInfo``). Invalid markers
become ``None``: negative lap times, ``LapDeltaToBestLap`` while its ``_OK``
flag is false, "unlimited" laps or time.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

Get = Callable[[str], Any]

UNLIMITED_TIME_S = 604800.0
"""iRacing reports a week for sessions without a time limit."""
UNLIMITED_LAPS = 32767
MAX_CARS = 64
CORNERS = {"lf": "LF", "rf": "RF", "lr": "LR", "rr": "RR"}


def _num(value: Any) -> float | None:  # noqa: ANN401
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _int(value: Any, default: int | None = None) -> int | None:  # noqa: ANN401
    number = _num(value)
    return int(number) if number is not None else default


def _lap_time(value: Any) -> float | None:  # noqa: ANN401
    number = _num(value)
    return number if number is not None and number > 0 else None


def _ok(get: Get, name: str) -> float | None:
    return _num(get(name)) if get(f"{name}_OK") else None


def _clamp(value: float | None, low: float, high: float) -> float | None:
    return None if value is None else max(low, min(high, value))


def telemetry(get: Get) -> dict[str, Any]:
    remain = _num(get("SessionTimeRemain"))
    laps_remain = _int(get("SessionLapsRemainEx"))
    in_stall = bool(get("PlayerCarInPitStall"))
    data: dict[str, Any] = {
        "speed_mps": max(0.0, _num(get("Speed")) or 0.0),
        "gear": max(-1, min(12, _int(get("Gear"), 0) or 0)),
        "rpm": max(0.0, _num(get("RPM")) or 0.0),
        "throttle": _clamp(_num(get("Throttle")), 0, 1),
        "brake": _clamp(_num(get("Brake")), 0, 1),
        "lap": max(0, _int(get("Lap"), 0) or 0),
        "lap_completed": max(-1, _int(get("LapCompleted"), 0) or 0),
        "lap_dist_pct": _clamp(_num(get("LapDistPct")), 0, 1),
        "lap_current_s": _num(get("LapCurrentLapTime")),
        "lap_last_s": _lap_time(get("LapLastLapTime")),
        "lap_best_s": _lap_time(get("LapBestLapTime")),
        "delta_best_s": _ok(get, "LapDeltaToBestLap"),
        "delta_optimal_s": _ok(get, "LapDeltaToOptimalLap"),
        "delta_session_best_s": _ok(get, "LapDeltaToSessionBestLap"),
        "fuel_l": _clamp(_num(get("FuelLevel")), 0, 1000),
        "fuel_pct": _clamp(_num(get("FuelLevelPct")), 0, 1),
        "fuel_use_kg_h": _clamp(_num(get("FuelUsePerHour")), 0, 1000),
        "position": _int(get("PlayerCarPosition")),
        "class_position": _int(get("PlayerCarClassPosition")),
        "incidents": _int(get("PlayerCarMyIncidentCount")),
        "session_num": _int(get("SessionNum")),
        "session_time_s": _num(get("SessionTime")),
        "session_time_remain_s": (
            remain if remain is not None and 0 <= remain < UNLIMITED_TIME_S else None
        ),
        "session_laps_remain": (
            laps_remain if laps_remain is not None and 0 <= laps_remain < UNLIMITED_LAPS else None
        ),
        "session_flags": (_int(get("SessionFlags"), 0) or 0) & 0xFFFFFFFF,
        "session_state": max(0, min(10, _int(get("SessionState"), 0) or 0)),
        "on_pit_road": bool(get("OnPitRoad")),
        "in_pit_stall": in_stall,
        "on_track": bool(get("IsOnTrack")),
        "track_surface": max(-1, min(10, _int(get("PlayerTrackSurface"), -1) or 0))
        if _int(get("PlayerTrackSurface")) is not None
        else -1,
        "track_temp_c": _num(get("TrackTempCrew")),
        "air_temp_c": _num(get("AirTemp")),
        "track_wetness": _int(get("TrackWetness")),
        "tyres": tyres(get) if in_stall else None,
    }
    return data


def tyres(get: Get) -> dict[str, Any] | None:
    """Wear and carcass temperatures: iRacing measures them in the pit stall only.
    Outer first: L is the outside of a left tyre, R the outside of a right one."""
    out: dict[str, Any] = {}
    for key, prefix in CORNERS.items():
        sides = ("L", "M", "R") if key[0] == "l" else ("R", "M", "L")
        wear = [_num(get(f"{prefix}wear{s}")) for s in sides]
        temp = [_num(get(f"{prefix}tempC{s}")) for s in sides]
        out[key] = {
            "wear_pct": [round(w * 100, 1) for w in wear if w is not None] or None,
            "temp_c": [t for t in temp if t is not None] or None,
        }
        for field in ("wear_pct", "temp_c"):
            if out[key][field] is not None and len(out[key][field]) != len(sides):
                out[key][field] = None
    if all(c["wear_pct"] is None and c["temp_c"] is None for c in out.values()):
        return None
    return out


_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _measure(text: Any) -> float | None:  # noqa: ANN401
    """``"4.09 km"`` → 4.09, ``"24.40 C"`` → 24.4."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    if not isinstance(text, str):
        return None
    match = _NUMBER.search(text)
    return float(match.group()) if match else None


def _limit(value: Any) -> int | None:  # noqa: ANN401
    if isinstance(value, str) and value.strip().lower().startswith("unlimited"):
        return None
    number = _measure(value)
    return int(number) if number is not None else None


def _colour(value: Any) -> str | None:  # noqa: ANN401
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return f"#{value & 0xFFFFFF:06x}"
    if isinstance(value, str):
        text = value.strip().lower().removeprefix("0x").removeprefix("#")
        if re.fullmatch(r"[0-9a-f]{1,6}", text):
            return f"#{int(text, 16):06x}"
    return None


def _text(value: Any, limit: int = 64) -> str:  # noqa: ANN401
    return str(value).strip()[:limit] if value is not None else ""


def driver(raw: Mapping[str, Any], player_idx: int | None) -> dict[str, Any] | None:
    idx = _int(raw.get("CarIdx"))
    if idx is None or not 0 <= idx < MAX_CARS:
        return None
    irating = _int(raw.get("IRating"))
    return {
        "car_idx": idx,
        "name": _text(raw.get("UserName")),
        "abbrev": _text(raw.get("Initials"), 8),
        "car_number": _text(raw.get("CarNumber"), 8),
        "irating": irating if irating is not None and 0 <= irating <= 20000 else None,
        "licence": _text(raw.get("LicString"), 12),
        "licence_color": _colour(raw.get("LicColor")),
        "class_id": max(0, _int(raw.get("CarClassID"), 0) or 0),
        "class_name": _text(raw.get("CarClassShortName")),
        "class_color": _colour(raw.get("CarClassColor")),
        "car_name": _text(raw.get("CarScreenNameShort")),
        "is_player": idx == player_idx,
        "is_pace_car": bool(raw.get("CarIsPaceCar")),
        "is_spectator": bool(raw.get("IsSpectator")),
    }


def session(info: Mapping[str, Any], session_num: int | None) -> dict[str, Any]:
    weekend = info.get("WeekendInfo") or {}
    drivers_info = info.get("DriverInfo") or {}
    sessions = (info.get("SessionInfo") or {}).get("Sessions") or []
    current = next(
        (s for s in sessions if _int(s.get("SessionNum")) == session_num),
        sessions[-1] if sessions else {},
    )
    player = _int(drivers_info.get("DriverCarIdx"))
    options = weekend.get("WeekendOptions") or {}
    time_limit = current.get("SessionTime")
    time_s = None if _limit(time_limit) is None else _measure(time_limit)
    wind = _measure(weekend.get("TrackWindVel"))
    drivers = [d for raw in drivers_info.get("Drivers") or [] if (d := driver(raw, player))]
    return {
        "track_name": _text(weekend.get("TrackDisplayName") or weekend.get("TrackName")),
        "track_config": _text(weekend.get("TrackConfigName")),
        "track_length_km": _measure(weekend.get("TrackLength")),
        "track_city": _text(weekend.get("TrackCity")),
        "track_country": _text(weekend.get("TrackCountry")),
        "session_num": _int(current.get("SessionNum"), session_num),
        "session_type": _text(current.get("SessionType")),
        "session_name": _text(current.get("SessionName")),
        "event_type": _text(weekend.get("EventType")),
        "session_laps": _limit(current.get("SessionLaps")),
        "session_time_s": time_s,
        "official": bool(_int(weekend.get("Official"), 0)),
        "incident_limit": _limit(options.get("IncidentLimit")),
        "player_car_idx": player if player is not None and 0 <= player < MAX_CARS else None,
        "car_name": next((d["car_name"] for d in drivers if d["is_player"]), ""),
        "shift_first_rpm": _num(drivers_info.get("DriverCarSLFirstRPM")),
        "shift_rpm": _num(drivers_info.get("DriverCarSLShiftRPM")),
        "shift_last_rpm": _num(drivers_info.get("DriverCarSLLastRPM")),
        "shift_blink_rpm": _num(drivers_info.get("DriverCarSLBlinkRPM")),
        "redline_rpm": _num(drivers_info.get("DriverCarRedLine")),
        "fuel_max_l": _num(drivers_info.get("DriverCarFuelMaxLtr")),
        "skies": _text(weekend.get("TrackSkies")),
        "weather_temp_c": _measure(weekend.get("TrackAirTemp")),
        "track_temp_c": _measure(weekend.get("TrackSurfaceTemp")),
        "wind_kph": round(wind * 3.6, 1) if wind is not None else None,
        "drivers": drivers[:MAX_CARS],
    }


def standings(get: Get, excluded: set[int]) -> dict[str, Any]:
    """One entry per car in the world (``CarIdxTrackSurface`` not -1) or classified."""

    def column(name: str) -> list[Any]:
        values = get(name)
        return list(values) if isinstance(values, (list, tuple)) else []

    surface = column("CarIdxTrackSurface")
    position = column("CarIdxPosition")
    cols = {
        name: column(name)
        for name in (
            "CarIdxClassPosition",
            "CarIdxLap",
            "CarIdxLapDistPct",
            "CarIdxF2Time",
            "CarIdxEstTime",
            "CarIdxLastLapTime",
            "CarIdxBestLapTime",
            "CarIdxOnPitRoad",
        )
    }

    def at(name: str, idx: int) -> Any:  # noqa: ANN401
        values = cols[name]
        return values[idx] if idx < len(values) else None

    cars: list[dict[str, Any]] = []
    for idx in range(min(MAX_CARS, max(len(surface), len(position)))):
        if idx in excluded:
            continue
        surf = _int(surface[idx] if idx < len(surface) else None, -1)
        pos = _int(position[idx] if idx < len(position) else None, 0) or 0
        if surf == -1 and pos <= 0:
            continue
        pct = _num(at("CarIdxLapDistPct", idx))
        cars.append(
            {
                "car_idx": idx,
                "position": max(0, min(MAX_CARS, pos)),
                "class_position": max(
                    0, min(MAX_CARS, _int(at("CarIdxClassPosition", idx), 0) or 0)
                ),
                "lap": max(-1, _int(at("CarIdxLap", idx), 0) or 0),
                "lap_dist_pct": max(-1.0, min(1.0, pct)) if pct is not None else 0.0,
                "f2_time_s": _num(at("CarIdxF2Time", idx)),
                "est_time_s": _num(at("CarIdxEstTime", idx)),
                "last_lap_s": _lap_time(at("CarIdxLastLapTime", idx)),
                "best_lap_s": _lap_time(at("CarIdxBestLapTime", idx)),
                "on_pit_road": bool(at("CarIdxOnPitRoad", idx)),
                "track_surface": max(-1, min(10, surf if surf is not None else -1)),
            }
        )
    return {"cars": cars}
