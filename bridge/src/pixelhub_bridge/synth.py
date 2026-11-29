"""Deterministic synthetic simulators: what replay mode, the bundled recordings and the
tests run on when there is no iRacing or MSFS.

Nothing here is captured from a real simulator. The values are physically
plausible (a speed profile with braking and traction limits, gearing, fuel burn,
a 3° approach) and follow the SDKs' variable names and units, so the real
adapters process them exactly as they would live data. Everything depends only
on ``t`` (seconds from the start): same input, same output, on every machine.

* ``RaceStint``: an iRacing race at a road course, GT3 car in a two-class field:
  the end of lap 12 to the flag at the end of lap 16, a local yellow on lap 13,
  an off-track (1x) and a pit stop at the end of lap 14 (tyre data in the
  stall), the white flag, the chequered flag, cool-down, back to the pits and
  the sim closing.
* ``ShortHop``: an MSFS turboprop flight between two Channel Islands airports
  (coordinates approximate): engines start, pushback, taxi, take-off, climb to
  4000 ft, a short cruise, a continuous 3° descent, a -142 fpm touchdown, taxi
  in, shutdown and the sim closing.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, ClassVar

# -- iRacing -------------------------------------------------------------------------

TRACK_M = 4088.0
GRID = 2000
CORNERS = (  # (lap fraction, apex speed km/h)
    (0.075, 135.0),
    (0.135, 150.0),
    (0.215, 105.0),
    (0.265, 140.0),
    (0.345, 115.0),
    (0.47, 78.0),
    (0.80, 88.0),
    (0.835, 98.0),
    (0.955, 150.0),
)
V_MAX_KPH = 262.0
ACCEL = 5.2
BRAKE = 13.0
GEAR_TOP_KPH = (0.0, 92.0, 128.0, 163.0, 197.0, 230.0, 268.0)
REDLINE = 9400.0
SHIFT_FIRST, SHIFT_AT, SHIFT_LAST, SHIFT_BLINK = 7200.0, 8800.0, 9000.0, 9200.0
UPSHIFT = 8900.0
PIT_LIMIT_KPH = 72.0
PIT_IN, PIT_STALL, PIT_OUT = 0.93, 0.985, 0.06
STALL_S = 28.0
FUEL_PER_LAP = 3.05
FUEL_MAX = 104.0
FILL_RATE = 3.6
FUEL_FILL_TO = 14.5
START_LAP, START_PCT, FINAL_LAP = 12, 0.70, 16
YELLOW_LAP, YELLOW_FROM, YELLOW_TO = 13, 0.36, 0.53
OFF_TRACK_LAP, OFF_TRACK_PCT = 13, 0.30
PIT_LAP = 14
PLAYER_IDX = 7
FLAG_CHECKERED, FLAG_WHITE, FLAG_GREEN, FLAG_YELLOW, FLAG_YELLOW_WAVING = 0x1, 0x2, 0x4, 0x8, 0x100
STATE_RACING, STATE_CHECKERED, STATE_COOLDOWN = 4, 5, 6


def _profile() -> list[float]:
    """Speed (m/s) at GRID points around the lap: the slowest of the straight-line limit
    and every corner's braking/acceleration envelope."""
    speeds: list[float] = []
    for i in range(GRID):
        s = i / GRID * TRACK_M
        v = V_MAX_KPH / 3.6
        for pct, apex in CORNERS:
            c = pct * TRACK_M
            d = (s - c) % TRACK_M
            after = math.sqrt((apex / 3.6) ** 2 + 2 * ACCEL * d)
            before = math.sqrt((apex / 3.6) ** 2 + 2 * BRAKE * (TRACK_M - d))
            v = min(v, after, before)
        speeds.append(v)
    return speeds


@dataclass(frozen=True)
class Opponent:
    idx: int
    name: str
    number: str
    irating: int
    licence: str
    cls: str
    lap_s: float
    start: float
    """Race distance (laps) at t=0."""
    pit_at: float | None = None
    """Race distance where it stops for STALL_S + 12 s of pit lane."""


CLASSES = {
    "GTP": (4029, "#ff5888", "Cadillac V-Series.R", 70.6),
    "GT3": (4083, "#ffda59", "Porsche 911 GT3 R", 81.1),
}
_NAMES = (
    "Ava Lindqvist",
    "Ben Okafor",
    "Chiara Russo",
    "Dev Patel",
    "Elena Moreau",
    "Finn Byrne",
    "Grace Tan",
    "Hugo Almeida",
    "Isla Murray",
    "Jonas Weber",
    "Kenji Sato",
    "Lena Novak",
    "Marco Bianchi",
    "Nadia Haddad",
    "Oscar Lund",
    "Priya Nair",
    "Quinn Fraser",
    "Rosa Diaz",
    "Sven Holm",
)
PLAYER_NAME = "Sam Carter"


def _opponents() -> tuple[Opponent, ...]:
    out: list[Opponent] = []
    player_start = START_LAP - 1 + START_PCT
    for i, name in enumerate(_NAMES):
        idx = i + 1 if i + 1 < PLAYER_IDX else i + 2
        cls = "GTP" if i < 6 else "GT3"
        base = CLASSES[cls][3]
        lap_s = base + ((i * 37) % 11) * 0.11 - 0.4
        if cls == "GTP":
            start = player_start + 2.05 + (5 - i) * 0.09
        else:
            start = player_start + (10 - i) * 0.062
        pit = (
            player_start + 0.35 + ((i * 5) % 13) * 0.24
            if cls == "GT3" and i not in (8, 13)
            else None
        )
        out.append(
            Opponent(
                idx,
                name,
                str(10 + (i * 7) % 89),
                1400 + (i * 523) % 3600,
                f"{'ABCD'[i % 4]} {2.0 + (i * 0.37) % 2.9:.2f}",
                cls,
                lap_s,
                start,
                pit,
            )
        )
    return tuple(out)


@dataclass
class IRacingFrame:
    """One sample of the sim: telemetry variables and the session info YAML (parsed)."""

    vars: dict[str, Any]
    session: dict[str, Any]
    session_update: int


@dataclass
class _Player:
    t: float = 0.0
    dist: float = START_LAP - 1 + START_PCT
    """Laps travelled (integer part completed)."""
    lap_start_t: float = -START_PCT * 80.7
    lap_times: dict[int, float] = field(default_factory=dict)
    traces: dict[int, list[float]] = field(default_factory=dict)
    stall_left: float = STALL_S
    fuel: float = 10.2
    finished_at: float | None = None
    parked_at: float | None = None


class RaceStint:
    """The race as a function of time (stepped internally at ``dt`` and cached)."""

    def __init__(self, dt: float = 0.05) -> None:
        self.dt = dt
        self.opponents = _opponents()
        self._speeds = _profile()
        self._frames: list[tuple[float, dict[str, Any]]] = []
        self._simulate()

    @cached_property
    def duration(self) -> float:
        return self._frames[-1][0] + 15.0

    def speed_at(self, pct: float) -> float:
        return self._speeds[int(pct % 1.0 * GRID) % GRID]

    # -- the player's car, stepped -------------------------------------------------------

    def _simulate(self) -> None:
        p = _Player()
        best: float | None = 80.92
        best_trace: list[float] | None = self._reference(80.92)
        incidents = 0
        while True:
            lap = int(p.dist) + 1
            pct = p.dist % 1.0
            elapsed = p.t - p.lap_start_t
            on_pit_road = (lap == PIT_LAP and pct >= PIT_IN) or (
                lap == PIT_LAP + 1 and pct < PIT_OUT
            )
            cooling = p.finished_at is not None
            entering = cooling and pct >= PIT_IN
            in_stall = False
            v = self.speed_at(pct)
            if lap == YELLOW_LAP and YELLOW_FROM <= pct <= YELLOW_TO:
                v *= 0.82
            if lap == OFF_TRACK_LAP and abs(pct - OFF_TRACK_PCT) < 0.004:
                v *= 0.7
            v *= 1.0 - ((lap * 13) % 7) * 0.0012
            if cooling:
                v *= 0.62
            if on_pit_road or entering:
                v = min(v, PIT_LIMIT_KPH / 3.6)
            stall_here = (lap == PIT_LAP and pct >= PIT_STALL and p.stall_left > 0) or (
                entering and pct >= PIT_STALL
            )
            if stall_here:
                v, in_stall = 0.0, True
                if entering and p.parked_at is None:
                    p.parked_at = p.t
                if not entering:
                    p.stall_left -= self.dt
                    p.fuel = (
                        min(FUEL_FILL_TO, p.fuel + FILL_RATE * self.dt)
                        if p.stall_left < 24
                        else p.fuel
                    )
            flags = FLAG_GREEN
            if lap == YELLOW_LAP and YELLOW_FROM - 0.03 <= pct <= YELLOW_TO:
                flags = FLAG_YELLOW | FLAG_YELLOW_WAVING
            if lap == FINAL_LAP:
                flags = FLAG_WHITE
            if cooling:
                flags = FLAG_CHECKERED
            if lap == OFF_TRACK_LAP and abs(pct - OFF_TRACK_PCT) < 0.002 and incidents == 0:
                incidents = 1
            if lap == PIT_LAP + 1 and pct > 0.6 and incidents == 1:
                incidents = 3
            trace = p.traces.setdefault(lap, [])
            bin_ = int(pct * 200)
            while len(trace) <= bin_:
                trace.append(elapsed)
            delta = None
            if (
                best_trace is not None
                and lap != PIT_LAP + 1
                and not cooling
                and bin_ < len(best_trace)
            ):
                delta = elapsed - best_trace[bin_]
            gear, rpm = self._gear(v, in_stall)
            nxt = self.speed_at(pct + 0.002)
            throttle = 0.0 if in_stall else (1.0 if nxt >= v * 0.999 else 0.15)
            brake = 0.0 if in_stall or nxt >= v * 0.97 else min(1.0, (v - nxt) / v * 12)
            surface = 3
            if on_pit_road or entering:
                surface = 2
            if in_stall:
                surface = 1
            if lap == OFF_TRACK_LAP and abs(pct - OFF_TRACK_PCT) < 0.003:
                surface = 0
            frame = {
                "lap": lap,
                "pct": pct,
                "speed": v,
                "gear": gear,
                "rpm": rpm,
                "throttle": throttle,
                "brake": brake,
                "elapsed": elapsed,
                "last": p.lap_times.get(lap - 1),
                "best": best,
                "delta": delta,
                "fuel": p.fuel,
                "incidents": incidents,
                "flags": flags,
                "on_pit_road": on_pit_road or entering,
                "in_stall": in_stall,
                "surface": surface,
                "on_track": p.parked_at is None or p.t - p.parked_at < 8,
                "state": STATE_COOLDOWN if cooling else STATE_RACING,
                "dist": p.dist,
            }
            self._frames.append((p.t, frame))
            if p.parked_at is not None and p.t - p.parked_at > 8:
                break
            step = v * self.dt / TRACK_M
            p.fuel = max(0.0, p.fuel - FUEL_PER_LAP * step * (0.4 + 0.6 * throttle) / 0.85)
            before = p.dist
            p.dist += step
            p.t += self.dt
            if int(p.dist) > int(before):
                done = int(before) + 1
                p.lap_times[done] = p.t - p.lap_start_t
                if done not in (START_LAP, PIT_LAP, PIT_LAP + 1) and (
                    best is None or p.lap_times[done] < best
                ):
                    best = p.lap_times[done]
                    best_trace = p.traces.get(done)
                p.lap_start_t = p.t
                if done == FINAL_LAP:
                    p.finished_at = p.t

    def _reference(self, lap_s: float) -> list[float]:
        """Elapsed time at each 1/200 of a lap on a clean lap of ``lap_s`` (the best lap
        from before the recording starts)."""
        step = TRACK_M / 200
        times = [0.0]
        for i in range(199):
            times.append(times[-1] + step / self.speed_at((i + 0.5) / 200))
        scale = lap_s / (times[-1] + step / self.speed_at(0.9975))
        return [t * scale for t in times]

    @staticmethod
    def _gear(v: float, in_stall: bool) -> tuple[int, float]:
        if in_stall:
            return 0, 1450.0
        kph = v * 3.6
        for gear in range(1, len(GEAR_TOP_KPH)):
            rpm = kph / GEAR_TOP_KPH[gear] * REDLINE
            if rpm <= UPSHIFT or gear == len(GEAR_TOP_KPH) - 1:
                return gear, max(3200.0, rpm)
        return 6, REDLINE

    # -- sampling ------------------------------------------------------------------------

    @cached_property
    def _times(self) -> list[float]:
        return [f[0] for f in self._frames]

    def _frame(self, t: float) -> dict[str, Any]:
        i = max(0, bisect.bisect_right(self._times, t) - 1)
        return self._frames[i][1]

    def running(self, t: float) -> bool:
        return 0 <= t < self._frames[-1][0]

    def _opponent_dist(self, o: Opponent, t: float) -> tuple[float, bool]:
        dist = o.start + t / o.lap_s
        on_pit = False
        if o.pit_at is not None and dist > o.pit_at:
            loss = min(STALL_S + 12.0, (dist - o.pit_at) * o.lap_s)
            dist = o.start + (t - loss) / o.lap_s
            on_pit = dist > o.pit_at - 0.06 and loss < STALL_S + 12.0
        return dist, on_pit

    def frame(self, t: float) -> IRacingFrame:
        f = self._frame(t)
        cars: dict[int, tuple[float, float, bool, Opponent | None]] = {}
        for o in self.opponents:
            dist, on_pit = self._opponent_dist(o, t)
            cars[o.idx] = (dist, o.lap_s, on_pit, o)
        cars[PLAYER_IDX] = (f["dist"], CLASSES["GT3"][3], f["on_pit_road"], None)
        order = sorted(cars, key=lambda idx: -cars[idx][0])
        leader = cars[order[0]][0]
        position = {idx: n + 1 for n, idx in enumerate(order)}
        class_of = {o.idx: o.cls for o in self.opponents} | {PLAYER_IDX: "GT3"}
        class_pos: dict[int, int] = {}
        for cls in CLASSES:
            members = [idx for idx in order if class_of[idx] == cls]
            class_pos.update({idx: n + 1 for n, idx in enumerate(members)})
        n = 1 + max(cars)
        arrays: dict[str, list[Any]] = {
            name: [default] * 64
            for name, default in (
                ("CarIdxPosition", 0),
                ("CarIdxClassPosition", 0),
                ("CarIdxLap", -1),
                ("CarIdxLapDistPct", -1.0),
                ("CarIdxF2Time", 0.0),
                ("CarIdxEstTime", 0.0),
                ("CarIdxLastLapTime", -1.0),
                ("CarIdxBestLapTime", -1.0),
                ("CarIdxOnPitRoad", False),
                ("CarIdxTrackSurface", -1),
            )
        }
        for idx in range(n):
            if idx not in cars:
                continue
            dist, lap_s, on_pit, opponent = cars[idx]
            arrays["CarIdxPosition"][idx] = position[idx]
            arrays["CarIdxClassPosition"][idx] = class_pos[idx]
            arrays["CarIdxLap"][idx] = int(dist) + 1
            arrays["CarIdxLapDistPct"][idx] = dist % 1.0
            arrays["CarIdxF2Time"][idx] = (leader - dist) * lap_s
            arrays["CarIdxEstTime"][idx] = (dist % 1.0) * lap_s
            jitter = ((idx * 31 + int(dist)) % 9) * 0.07
            arrays["CarIdxLastLapTime"][idx] = (
                (f["last"] or -1.0) if opponent is None else lap_s + jitter
            )
            arrays["CarIdxBestLapTime"][idx] = (
                (f["best"] or -1.0) if opponent is None else lap_s - 0.21
            )
            arrays["CarIdxOnPitRoad"][idx] = on_pit
            arrays["CarIdxTrackSurface"][idx] = 2 if on_pit else 3
        laps_done = int(f["dist"])
        tyres: dict[str, float] = {}
        if f["in_stall"]:
            for corner, base in (("LF", 0.71), ("RF", 0.64), ("LR", 0.80), ("RR", 0.76)):
                for k, side in enumerate("LMR"):
                    tyres[f"{corner}wear{side}"] = base + k * 0.02
                    tyres[f"{corner}tempC{side}"] = 88.0 + k * 3.5 + (5 if corner[1] == "F" else 0)
        variables: dict[str, Any] = {
            "Speed": f["speed"],
            "Gear": f["gear"],
            "RPM": f["rpm"],
            "Throttle": f["throttle"],
            "Brake": f["brake"],
            "Lap": f["lap"],
            "LapCompleted": laps_done,
            "LapDistPct": f["pct"],
            "LapCurrentLapTime": f["elapsed"],
            "LapLastLapTime": f["last"] if f["last"] is not None else -1.0,
            "LapBestLapTime": f["best"] if f["best"] is not None else -1.0,
            "LapDeltaToBestLap": f["delta"] if f["delta"] is not None else 0.0,
            "LapDeltaToBestLap_OK": f["delta"] is not None,
            "LapDeltaToOptimalLap": (f["delta"] + 0.31) if f["delta"] is not None else 0.0,
            "LapDeltaToOptimalLap_OK": f["delta"] is not None,
            "LapDeltaToSessionBestLap": (f["delta"] + 0.84) if f["delta"] is not None else 0.0,
            "LapDeltaToSessionBestLap_OK": f["delta"] is not None,
            "FuelLevel": f["fuel"],
            "FuelLevelPct": f["fuel"] / FUEL_MAX,
            "FuelUsePerHour": 30.0 + 70.0 * f["throttle"] if not f["in_stall"] else 2.0,
            "PlayerCarPosition": position[PLAYER_IDX],
            "PlayerCarClassPosition": class_pos[PLAYER_IDX],
            "PlayerCarMyIncidentCount": f["incidents"],
            "PlayerCarIdx": PLAYER_IDX,
            "SessionNum": 2,
            "SessionTime": 2410.0 + t,
            "SessionTimeRemain": 604800.0,
            "SessionLapsRemainEx": max(0, FINAL_LAP - laps_done),
            "SessionFlags": f["flags"],
            "SessionState": f["state"],
            "OnPitRoad": f["on_pit_road"],
            "PlayerCarInPitStall": f["in_stall"],
            "IsOnTrack": f["on_track"],
            "PlayerTrackSurface": f["surface"],
            "TrackTempCrew": 34.1 - t / 600,
            "AirTemp": 24.4,
            "TrackWetness": 1,
            **arrays,
            **tyres,
        }
        update = 2 if f["state"] == STATE_COOLDOWN else 1
        return IRacingFrame(variables, self.session_info(), update)

    def session_info(self) -> dict[str, Any]:
        drivers: list[dict[str, Any]] = [
            {
                "CarIdx": 0,
                "UserName": "Pace Car",
                "Initials": "",
                "CarNumber": "0",
                "IRating": 0,
                "LicString": "",
                "LicColor": 0xFFFFFF,
                "CarClassID": 11,
                "CarClassShortName": "Safety Car",
                "CarClassColor": 0xFFFFFF,
                "CarScreenNameShort": "Safety Car",
                "IsSpectator": 0,
                "CarIsPaceCar": 1,
            },
            {
                "CarIdx": PLAYER_IDX,
                "UserName": PLAYER_NAME,
                "Initials": "SC",
                "CarNumber": "44",
                "IRating": 2874,
                "LicString": "A 3.41",
                "LicColor": 0x0153DB,
                "CarClassID": CLASSES["GT3"][0],
                "CarClassShortName": "GT3",
                "CarClassColor": 0xFFDA59,
                "CarScreenNameShort": CLASSES["GT3"][2],
                "IsSpectator": 0,
                "CarIsPaceCar": 0,
            },
        ]
        for o in self.opponents:
            cid, colour, car, _ = CLASSES[o.cls]
            first, last = o.name.split(" ", 1)
            drivers.append(
                {
                    "CarIdx": o.idx,
                    "UserName": o.name,
                    "Initials": first[0] + last[0],
                    "CarNumber": o.number,
                    "IRating": o.irating,
                    "LicString": o.licence,
                    "LicColor": "0x0153db" if o.licence[0] == "A" else "0x00c702",
                    "CarClassID": cid,
                    "CarClassShortName": o.cls,
                    "CarClassColor": f"0x{colour[1:]}",
                    "CarScreenNameShort": car,
                    "IsSpectator": 0,
                    "CarIsPaceCar": 0,
                }
            )
        return {
            "WeekendInfo": {
                "TrackName": "roadatlanta full",
                "TrackDisplayName": "Road Atlanta",
                "TrackConfigName": "Full Course",
                "TrackLength": "4.09 km",
                "TrackCity": "Braselton",
                "TrackCountry": "USA",
                "TrackSkies": "Partly Cloudy",
                "TrackSurfaceTemp": "34.12 C",
                "TrackAirTemp": "24.40 C",
                "TrackWindVel": "2.10 m/s",
                "EventType": "Race",
                "Official": 1,
                "WeekendOptions": {"IncidentLimit": 17},
            },
            "SessionInfo": {
                "Sessions": [
                    {
                        "SessionNum": 0,
                        "SessionType": "Practice",
                        "SessionName": "PRACTICE",
                        "SessionLaps": "unlimited",
                        "SessionTime": "600.0000 sec",
                    },
                    {
                        "SessionNum": 1,
                        "SessionType": "Lone Qualify",
                        "SessionName": "QUALIFY",
                        "SessionLaps": "2",
                        "SessionTime": "unlimited",
                    },
                    {
                        "SessionNum": 2,
                        "SessionType": "Race",
                        "SessionName": "RACE",
                        "SessionLaps": FINAL_LAP,
                        "SessionTime": "unlimited",
                    },
                ]
            },
            "DriverInfo": {
                "DriverCarIdx": PLAYER_IDX,
                "DriverCarSLFirstRPM": SHIFT_FIRST,
                "DriverCarSLShiftRPM": SHIFT_AT,
                "DriverCarSLLastRPM": SHIFT_LAST,
                "DriverCarSLBlinkRPM": SHIFT_BLINK,
                "DriverCarRedLine": REDLINE,
                "DriverCarFuelMaxLtr": FUEL_MAX,
                "Drivers": drivers,
            },
        }


# -- Microsoft Flight Simulator --------------------------------------------------------

EARTH_NM = 3440.065
KT = 1 / 3600  # nm per second per knot

TAXI_OUT = ((49.20720, -2.18980), (49.20790, -2.18600), (49.20640, -2.18140))
RUNWAY_OUT = ((49.20640, -2.18140), (49.20975, -2.21900))
AIR = (
    (49.20975, -2.21900),
    (49.23200, -2.30500),
    (49.33500, -2.39500),
    (49.43980, -2.46600),
    (49.43470, -2.59450),
)
WAYPOINTS = (("EGJJ", 0), ("PIXEL", 1), ("HUBSY", 2), ("GUR27", 3), ("EGJB", 4))
LANDING_ROLL = ((49.43470, -2.59450), (49.43560, -2.60950))
TAXI_IN = ((49.43560, -2.60950), (49.43420, -2.60700), (49.43330, -2.60080))
ELEV_DEP, ELEV_ARR = 277.0, 336.0
CRUISE_FT = 4000.0
GLIDE_FT_PER_NM = 318.0
TOUCHDOWN_FPM = -142.0
WIND_FROM, WIND_KT = 260.0, 11.0


def _dist_nm(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = (
        math.sin((la2 - la1) / 2) ** 2
        + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    )
    return 2 * EARTH_NM * math.asin(math.sqrt(h))


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return math.degrees(math.atan2(y, x)) % 360


@dataclass(frozen=True)
class _Path:
    points: tuple[tuple[float, float], ...]

    @cached_property
    def legs(self) -> list[float]:
        return [_dist_nm(a, b) for a, b in zip(self.points, self.points[1:], strict=False)]

    @property
    def length(self) -> float:
        return sum(self.legs)

    def at(self, d: float) -> tuple[float, float, float, int]:
        """Position, track and leg index ``d`` nm along the path."""
        d = max(0.0, min(d, self.length))
        for i, leg in enumerate(self.legs):
            if d <= leg or i == len(self.legs) - 1:
                f = d / leg if leg else 0.0
                a, b = self.points[i], self.points[i + 1]
                return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, _bearing(a, b), i
            d -= leg
        raise AssertionError


@dataclass
class _Phase:
    name: str
    start: float
    end: float


class ShortHop:
    """The flight as a function of time; ``simvars(t)`` gives SimConnect-style values
    keyed like the bridge's data definitions."""

    def __init__(self, dt: float = 0.05) -> None:
        self.dt = dt
        self.air = _Path(AIR)
        self._track: list[tuple[float, dict[str, Any]]] = []
        self._fly()

    @cached_property
    def duration(self) -> float:
        return self._track[-1][0] + 15.0

    def running(self, t: float) -> bool:
        return 0 <= t < self._track[-1][0]

    def _fly(self) -> None:
        t, gs, vs = 0.0, 0.0, 0.0
        alt = ELEV_DEP
        fuel = 1450.0
        flaps, gear, ap = 1, True, False
        ground = _Path(TAXI_OUT)
        runway = _Path(RUNWAY_OUT)
        d = 0.0
        phase = "parked"
        engines = 0
        brake = True
        hdg = 80.0
        lat, lon = TAXI_OUT[0]
        touchdown_t: float | None = None
        rollout = _Path(LANDING_ROLL)
        taxi_in = _Path(TAXI_IN)
        while True:
            fast_vs = vs
            if phase == "parked":
                engines = 0 if t < 8 else (1 if t < 14 else 2)
                if t >= 24:
                    phase, brake = "taxi", False
            elif phase == "taxi":
                gs = (
                    min(14.0, gs + 1.5 * self.dt)
                    if d < ground.length - 0.05
                    else max(4.0, gs - 2 * self.dt)
                )
                d += gs * KT * self.dt
                lat, lon, hdg, _ = ground.at(d)
                if d >= ground.length:
                    phase, d, gs = "lineup", 0.0, 0.0
            elif phase == "lineup":
                hdg = _bearing(*RUNWAY_OUT) if t > 0 else hdg
                if t >= self._phase_time("lineup", t, 12.0):
                    phase = "takeoff"
            elif phase == "takeoff":
                gs += 3.6 * self.dt
                d += gs * KT * self.dt
                lat, lon, hdg, _ = runway.at(d)
                if gs >= 112:
                    phase, d = "climb", 0.0
                    vs = 400.0
            elif phase in ("climb", "cruise", "descent", "approach"):
                remaining = self.air.length - d
                target_gs = {"climb": 175.0, "cruise": 225.0}.get(phase, 0.0)
                if phase in ("descent", "approach"):
                    target_gs = 130.0 if remaining < 4 else (165.0 if remaining < 9 else 200.0)
                gs += max(-1.2 * self.dt, min(1.0 * self.dt, target_gs - gs))
                d += gs * KT * self.dt
                lat, lon, track, _leg = self.air.at(d)
                hdg += max(-3 * self.dt, min(3 * self.dt, ((track - hdg + 540) % 360) - 180))
                hdg %= 360
                glide = ELEV_ARR + GLIDE_FT_PER_NM * remaining
                if phase == "climb":
                    vs = min(1800.0, vs + 200 * self.dt)
                    if t > self._mark("gear", t, 6.0):
                        gear = False
                    if alt > ELEV_DEP + 1500:
                        flaps, ap = 0, True
                    if alt >= CRUISE_FT:
                        alt, vs, phase = CRUISE_FT, 0.0, "cruise"
                elif phase == "cruise":
                    vs = 0.0
                    if glide <= CRUISE_FT:
                        phase = "descent"
                else:
                    vs = -(gs * 6076.0 / 60.0) * (GLIDE_FT_PER_NM / 6076.0)
                    alt = glide
                    if remaining < 7 and flaps < 2:
                        flaps = 1
                    if remaining < 5:
                        phase, gear, flaps = "approach", True, 3
                    if remaining < 2.5:
                        ap = False
                    height = alt - ELEV_ARR
                    if height < 40:
                        vs = TOUCHDOWN_FPM + (vs - TOUCHDOWN_FPM) * height / 40
                        fast_vs = vs
                    if remaining <= 0.001:
                        phase, d, touchdown_t = "rollout", 0.0, t
                        alt, fast_vs = ELEV_ARR, TOUCHDOWN_FPM
                if phase in ("climb", "cruise"):
                    alt += vs / 60 * self.dt
            elif phase == "rollout":
                vs = 0.0
                gs = max(15.0, gs - 4.0 * self.dt)
                d += gs * KT * self.dt
                lat, lon, hdg, _ = rollout.at(d)
                flaps = 0 if t - (touchdown_t or t) > 12 else flaps
                if d >= rollout.length or gs <= 15.0:
                    phase, d = "taxi_in", 0.0
            elif phase == "taxi_in":
                gs = 12.0 if d < taxi_in.length - 0.03 else max(0.0, gs - 3 * self.dt)
                d += gs * KT * self.dt
                lat, lon, hdg, _ = taxi_in.at(d)
                if d >= taxi_in.length or gs <= 0.0:
                    phase, gs, brake = "shutdown", 0.0, True
                    self._shutdown_at = t
            elif phase == "shutdown":
                engines = 2 if t - self._shutdown_at < 10 else 0
                if t - self._shutdown_at > 20:
                    break
            on_ground = phase in (
                "parked",
                "taxi",
                "lineup",
                "takeoff",
                "rollout",
                "taxi_in",
                "shutdown",
            )
            if phase == "takeoff":
                alt = ELEV_DEP
            headwind = WIND_KT * math.cos(math.radians(WIND_FROM - hdg))
            ias = 0.0 if gs < 2 and on_ground else max(0.0, gs + headwind)
            tas = ias * (1 + (alt / 1000) * 0.02)
            flow = (
                0.0
                if engines == 0
                else (
                    55.0
                    if phase in ("climb", "takeoff")
                    else 38.0
                    if phase == "cruise"
                    else 24.0
                    if not on_ground
                    else 12.0
                )
                * engines
                / 2
            )
            fuel = max(0.0, fuel - flow * self.dt / 3600)
            wp = (
                self._next_waypoint(d) if phase in ("climb", "cruise", "descent", "approach") else 1
            )
            next_pt = AIR[min(wp, len(AIR) - 1)]
            wp_nm = _dist_nm((lat, lon), next_pt)
            to_go = (
                self.air.length - d
                if phase in ("climb", "cruise", "descent", "approach")
                else (self.air.length if phase in ("parked", "taxi", "lineup", "takeoff") else 0.0)
            )
            self._track.append(
                (
                    t,
                    {
                        "lat": lat,
                        "lon": lon,
                        "altitude_ft": alt,
                        "indicated_altitude_ft": alt - 20,
                        "agl_ft": max(
                            0.0,
                            alt
                            - (
                                ELEV_ARR
                                if phase
                                in ("descent", "approach", "rollout", "taxi_in", "shutdown")
                                else ELEV_DEP
                            ),
                        ),
                        "ias_kt": ias,
                        "tas_kt": tas,
                        "gs_kt": gs,
                        "vs_fpm": vs if not on_ground else 0.0,
                        "fast_vs_fpm": fast_vs,
                        "heading_true_deg": hdg,
                        "heading_mag_deg": (hdg + 2.0) % 360,
                        "on_ground": 1 if on_ground else 0,
                        "parking_brake": 1 if brake else 0,
                        "gear_down": 1 if gear else 0,
                        "flaps_index": flaps,
                        "fuel_gal": fuel / 6.7,
                        "fuel_lb": fuel,
                        "ff1": flow / 2 / 6.7 if engines else 0.0,
                        "ff2": flow / 2 / 6.7 if engines > 1 else 0.0,
                        "ff3": 0.0,
                        "ff4": 0.0,
                        "eng1": 1 if engines >= 1 else 0,
                        "eng2": 1 if engines >= 2 else 0,
                        "eng3": 0,
                        "eng4": 0,
                        "engines": 2,
                        "ap_master": 1 if ap else 0,
                        "ap_heading": 0,
                        "ap_altitude": 1 if ap and phase == "cruise" else 0,
                        "ap_nav": 1 if ap else 0,
                        "ap_approach": 1 if ap and phase == "approach" else 0,
                        "ap_vs": 1 if ap and phase in ("climb", "descent") else 0,
                        "ap_speed": 0,
                        "ap_alt_set": CRUISE_FT
                        if phase in ("climb", "cruise", "taxi", "lineup", "takeoff")
                        else 2000.0,
                        "ap_hdg_set": 263.0,
                        "com1": 120.455 if wp < 2 else 119.950,
                        "com1_sb": 119.950 if wp < 2 else 118.900,
                        "com2": 121.500,
                        "nav1": 109.100 if phase in ("descent", "approach") else 112.200,
                        "nav2": 112.200,
                        "xpdr": 0x4621
                        if not on_ground or phase in ("lineup", "takeoff")
                        else 0x7000,
                        "gps_plan": 1,
                        "gps_wp_m": wp_nm * 1852.0,
                        "gps_wp_ete": wp_nm / max(gs, 1) * 3600 if gs > 30 else 0.0,
                        "gps_ete": to_go / max(gs, 1) * 3600 if gs > 30 else 0.0,
                        "gps_index": wp,
                        "gps_count": len(WAYPOINTS),
                        "next_wp": WAYPOINTS[min(wp, len(WAYPOINTS) - 1)][0],
                        "prev_wp": WAYPOINTS[max(0, wp - 1)][0],
                        "approach_airport": "EGJB",
                        "touchdown_fps": abs(TOUCHDOWN_FPM) / 60
                        if touchdown_t is not None
                        else 0.0,
                        "g": 1.18
                        if touchdown_t is not None and 0 <= t - touchdown_t < 0.3
                        else 1.0,
                        "phase": phase,
                    },
                )
            )
            t += self.dt

    _marks: dict[str, float]
    _shutdown_at: float = 0.0

    def _mark(self, name: str, t: float, after: float) -> float:
        marks: dict[str, float] = self.__dict__.setdefault("_marks", {})
        return marks.setdefault(name, t + after)

    def _phase_time(self, name: str, t: float, hold: float) -> float:
        return self._mark(f"phase:{name}", t, hold)

    def _next_waypoint(self, d: float) -> int:
        passed = 0.0
        for i, leg in enumerate(self.air.legs):
            passed += leg
            if d < passed:
                return i + 1
        return len(AIR) - 1

    @cached_property
    def _times(self) -> list[float]:
        return [s[0] for s in self._track]

    def simvars(self, t: float) -> dict[str, Any]:
        i = max(0, bisect.bisect_right(self._times, t) - 1)
        return dict(self._track[i][1])

    TEXT: ClassVar[dict[str, str]] = {
        "title": "ATR 72-600 Pixel Air",
        "atc_id": "G-PHUB",
        "atc_model": "AT76",
        "atc_type": "ATR",
        "atc_airline": "Pixel Air",
        "atc_flight_number": "214",
    }
