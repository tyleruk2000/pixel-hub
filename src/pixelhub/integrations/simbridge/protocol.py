"""The sim telemetry ingest protocol, version 1 (docs/sim-bridge.md).

The PixelHub Sim Bridge (``bridge/``) sends small JSON messages, one per
WebSocket text frame or a batch per HTTP POST::

    {"v": 1, "sim": "iracing", "kind": "telemetry", "seq": 812, "t": 1764400000.25,
     "data": {...}}

These Pydantic models are the single source of truth: the JSON Schema in
``protocol/sim-bridge/v1/messages.schema.json`` is generated from them
(``scripts/gen_sim_bridge_schema.py``; a test fails when it drifts) and the
bridge's own tests validate everything it sends against that file.

Units are SI-ish and fixed per field (named in the field): metres per second,
litres, seconds, feet, knots, degrees. ``None`` means the sim did not report
the value or reported it as invalid; nothing is ever made up.
Unknown fields inside ``data`` are ignored, so a newer bridge keeps working
with an older server; the envelope is strict.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 64 * 1024
"""One message (a WebSocket text frame); standings with 64 cars are about 8 KiB."""
MAX_BATCH = 32
"""Messages per HTTP POST."""
MAX_BATCH_BYTES = 256 * 1024
MAX_CARS = 64
MAX_TEXT = 64

Sim = Literal["iracing", "msfs", "xplane", "forza"]
Kind = Literal["status", "telemetry", "session", "standings", "event"]
Text = Annotated[str, Field(max_length=MAX_TEXT)]
Seconds = Annotated[float, Field(ge=-1e7, le=1e7)]


class _Data(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


# -- shared ----------------------------------------------------------------------------------


class Status(_Data):
    """The bridge's view of the simulator: sent on change and every 5 s."""

    connected: bool = Field(description="The simulator is running and the bridge reads it")
    bridge_version: Text = ""
    sim_version: Text | None = None
    detail: Annotated[str, Field(max_length=200)] | None = None


class Event(_Data):
    """Something the bridge saw between samples (it samples faster than it sends)."""

    type: Literal["touchdown", "takeoff", "pit_entry", "pit_exit", "lap", "session_change"]
    fpm: float | None = Field(
        default=None, ge=-20000, le=20000, description="touchdown: vertical speed, ft/min"
    )
    g: float | None = Field(default=None, ge=-20, le=20, description="touchdown: peak load, g")
    ias_kt: float | None = Field(default=None, ge=0, le=2000)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    lap: int | None = Field(default=None, ge=0, le=100000)
    lap_time_s: float | None = Field(default=None, ge=0, le=36000)


# -- iRacing --------------------------------------------------------------------------------


class TyreCorner(_Data):
    wear_pct: tuple[float, float, float] | None = Field(
        default=None, description="Tread remaining, outer/middle/inner, 0-100"
    )
    temp_c: tuple[float, float, float] | None = Field(
        default=None, description="Carcass temperature, outer/middle/inner"
    )


class Tyres(_Data):
    """iRacing reports wear and carcass temperatures only while the car is in its pit
    stall (the crew measures them); the bridge sends them only then."""

    lf: TyreCorner = TyreCorner()
    rf: TyreCorner = TyreCorner()
    lr: TyreCorner = TyreCorner()
    rr: TyreCorner = TyreCorner()


class ForzaTelemetry(_Data):
    """Selected Dash fields. Retain raw gear and lap numbers as supplied by the game."""

    speed_mps: float = Field(ge=0, le=250)
    rpm: float = Field(ge=0, le=50000)
    max_rpm: float | None = Field(default=None, gt=0, le=50000)
    gear: int = Field(ge=0, le=255)
    lap: int = Field(ge=0, le=65535)
    position: int | None = Field(default=None, ge=1, le=255)
    throttle: float = Field(ge=0, le=1)
    brake: float = Field(ge=0, le=1)
    lap_best_s: float | None = Field(default=None, gt=0, le=86400)
    lap_last_s: float | None = Field(default=None, gt=0, le=86400)
    lap_current_s: float | None = Field(default=None, ge=0, le=86400)


class IRacingTelemetry(_Data):
    speed_mps: float = Field(ge=0, le=200)
    gear: int = Field(ge=-1, le=12, description="-1 reverse, 0 neutral")
    rpm: float = Field(ge=0, le=30000)
    throttle: float | None = Field(default=None, ge=0, le=1)
    brake: float | None = Field(default=None, ge=0, le=1)
    lap: int = Field(default=0, ge=0, le=100000, description="Laps started")
    lap_completed: int = Field(default=0, ge=-1, le=100000)
    lap_dist_pct: float | None = Field(default=None, ge=0, le=1)
    lap_current_s: Seconds | None = None
    lap_last_s: Seconds | None = None
    lap_best_s: Seconds | None = None
    delta_best_s: Seconds | None = Field(
        default=None, description="LapDeltaToBestLap, only while LapDeltaToBestLap_OK"
    )
    delta_optimal_s: Seconds | None = None
    delta_session_best_s: Seconds | None = None
    fuel_l: float | None = Field(default=None, ge=0, le=1000)
    fuel_pct: float | None = Field(default=None, ge=0, le=1)
    fuel_use_kg_h: float | None = Field(default=None, ge=0, le=1000)
    position: int | None = Field(default=None, ge=0, le=MAX_CARS)
    class_position: int | None = Field(default=None, ge=0, le=MAX_CARS)
    incidents: int | None = Field(default=None, ge=0, le=10000)
    session_num: int | None = Field(default=None, ge=0, le=100)
    session_time_s: Seconds | None = None
    session_time_remain_s: Seconds | None = Field(
        default=None, description="None when the session is not timed"
    )
    session_laps_remain: int | None = Field(
        default=None, ge=0, le=100000, description="SessionLapsRemainEx; None when unlimited"
    )
    session_flags: int = Field(default=0, ge=0, le=0xFFFFFFFF, description="irsdk_Flags bits")
    session_state: int = Field(default=0, ge=0, le=10, description="irsdk_SessionState")
    on_pit_road: bool = False
    in_pit_stall: bool = False
    on_track: bool = Field(default=False, description="IsOnTrack: in the car, physics running")
    track_surface: int = Field(default=-1, ge=-1, le=10, description="irsdk_TrkLoc")
    track_temp_c: float | None = Field(default=None, ge=-60, le=100)
    air_temp_c: float | None = Field(default=None, ge=-60, le=70)
    track_wetness: int | None = Field(default=None, ge=0, le=10)
    tyres: Tyres | None = None


class IRacingDriver(_Data):
    car_idx: int = Field(ge=0, lt=MAX_CARS)
    name: Text = ""
    abbrev: Annotated[str, Field(max_length=8)] = ""
    car_number: Annotated[str, Field(max_length=8)] = ""
    irating: int | None = Field(default=None, ge=0, le=20000)
    licence: Annotated[str, Field(max_length=12)] = Field(default="", description="e.g. 'A 3.41'")
    licence_color: Annotated[str, Field(pattern=r"^#[0-9a-f]{6}$")] | None = None
    class_id: int = Field(default=0, ge=0, le=100000)
    class_name: Text = ""
    class_color: Annotated[str, Field(pattern=r"^#[0-9a-f]{6}$")] | None = None
    car_name: Text = ""
    is_player: bool = False
    is_pace_car: bool = False
    is_spectator: bool = False


class IRacingSession(_Data):
    """From the session info YAML (WeekendInfo, SessionInfo, DriverInfo): sent when
    iRacing updates it (``SessionInfoUpdate``), and every 30 s."""

    track_name: Text = ""
    track_config: Text = ""
    track_length_km: float | None = Field(default=None, ge=0, le=100)
    track_city: Text = ""
    track_country: Text = ""
    session_num: int | None = Field(default=None, ge=0, le=100)
    session_type: Text = Field(default="", description="Practice, Qualify, Race, ...")
    session_name: Text = ""
    event_type: Text = ""
    session_laps: int | None = Field(default=None, ge=0, le=100000, description="None: unlimited")
    session_time_s: float | None = Field(default=None, ge=0, le=1e6, description="None: unlimited")
    series_name: Text = ""
    official: bool = False
    incident_limit: int | None = Field(default=None, ge=0, le=10000, description="None: unlimited")
    player_car_idx: int | None = Field(default=None, ge=0, lt=MAX_CARS)
    car_name: Text = ""
    shift_first_rpm: float | None = Field(default=None, ge=0, le=30000)
    shift_rpm: float | None = Field(default=None, ge=0, le=30000)
    shift_last_rpm: float | None = Field(default=None, ge=0, le=30000)
    shift_blink_rpm: float | None = Field(default=None, ge=0, le=30000)
    redline_rpm: float | None = Field(default=None, ge=0, le=30000)
    fuel_max_l: float | None = Field(default=None, ge=0, le=1000)
    skies: Text = ""
    weather_temp_c: float | None = Field(default=None, ge=-60, le=70)
    track_temp_c: float | None = Field(default=None, ge=-60, le=100)
    wind_kph: float | None = Field(default=None, ge=0, le=300)
    drivers: tuple[IRacingDriver, ...] = Field(default=(), max_length=MAX_CARS)


class IRacingCar(_Data):
    car_idx: int = Field(ge=0, lt=MAX_CARS)
    position: int = Field(default=0, ge=0, le=MAX_CARS, description="0: not classified yet")
    class_position: int = Field(default=0, ge=0, le=MAX_CARS)
    lap: int = Field(default=0, ge=-1, le=100000)
    lap_dist_pct: float = Field(default=0.0, ge=-1, le=1)
    f2_time_s: Seconds | None = Field(
        default=None, description="CarIdxF2Time: behind the leader (race) or best lap otherwise"
    )
    est_time_s: Seconds | None = Field(default=None, description="CarIdxEstTime")
    last_lap_s: Seconds | None = None
    best_lap_s: Seconds | None = None
    on_pit_road: bool = False
    track_surface: int = Field(default=-1, ge=-1, le=10)


class IRacingStandings(_Data):
    cars: tuple[IRacingCar, ...] = Field(default=(), max_length=MAX_CARS)


# -- Microsoft Flight Simulator (SimConnect) -----------------------------------------------


class Autopilot(_Data):
    master: bool = False
    heading: bool = False
    altitude: bool = False
    nav: bool = False
    approach: bool = False
    vertical_speed: bool = False
    airspeed: bool = False
    altitude_set_ft: float | None = Field(default=None, ge=-2000, le=100000)
    heading_set_deg: float | None = Field(default=None, ge=0, le=360)


class Radios(_Data):
    com1_mhz: float | None = Field(default=None, ge=100, le=200)
    com1_standby_mhz: float | None = Field(default=None, ge=100, le=200)
    com2_mhz: float | None = Field(default=None, ge=100, le=200)
    nav1_mhz: float | None = Field(default=None, ge=100, le=200)
    nav2_mhz: float | None = Field(default=None, ge=100, le=200)
    transponder: Annotated[str, Field(pattern=r"^[0-7]{4}$")] | None = None


class Gps(_Data):
    active_plan: bool = False
    next_waypoint: Annotated[str, Field(max_length=16)] | None = None
    previous_waypoint: Annotated[str, Field(max_length=16)] | None = None
    waypoint_distance_nm: float | None = Field(default=None, ge=0, le=20000)
    waypoint_ete_s: float | None = Field(default=None, ge=0, le=1e6)
    destination_ete_s: float | None = Field(default=None, ge=0, le=1e6)
    waypoint_index: int | None = Field(default=None, ge=0, le=10000)
    waypoint_count: int | None = Field(default=None, ge=0, le=10000)
    approach_airport: Annotated[str, Field(max_length=8)] | None = None


class FlightTelemetry(_Data):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    altitude_ft: float = Field(ge=-2000, le=100000, description="MSL")
    indicated_altitude_ft: float | None = Field(default=None, ge=-2000, le=100000)
    agl_ft: float | None = Field(default=None, ge=-1000, le=100000)
    ias_kt: float | None = Field(default=None, ge=0, le=2000)
    tas_kt: float | None = Field(default=None, ge=0, le=2000)
    gs_kt: float | None = Field(default=None, ge=0, le=3000)
    vs_fpm: float | None = Field(default=None, ge=-30000, le=30000)
    heading_mag_deg: float | None = Field(default=None, ge=0, le=360)
    heading_true_deg: float | None = Field(default=None, ge=0, le=360)
    on_ground: bool = False
    parking_brake: bool = False
    engines_running: int | None = Field(default=None, ge=0, le=8)
    gear_down: bool | None = None
    flaps_index: int | None = Field(default=None, ge=0, le=20)
    fuel_gal: float | None = Field(default=None, ge=0, le=1e6)
    fuel_lb: float | None = Field(default=None, ge=0, le=1e7)
    fuel_flow_gph: float | None = Field(default=None, ge=0, le=1e5)
    autopilot: Autopilot = Autopilot()
    radios: Radios = Radios()
    gps: Gps = Gps()
    sim_paused: bool = False


class FlightSession(_Data):
    """The aircraft and its ATC identity: sent on change and every 30 s."""

    title: Annotated[str, Field(max_length=128)] = ""
    atc_id: Text = ""
    atc_model: Text = ""
    atc_type: Text = ""
    atc_airline: Text = ""
    atc_flight_number: Text = ""
    engines: int | None = Field(default=None, ge=0, le=8)


DATA_MODELS: dict[tuple[str, str], type[_Data]] = {
    ("forza", "telemetry"): ForzaTelemetry,
    ("iracing", "telemetry"): IRacingTelemetry,
    ("iracing", "session"): IRacingSession,
    ("iracing", "standings"): IRacingStandings,
    ("msfs", "telemetry"): FlightTelemetry,
    ("msfs", "session"): FlightSession,
    ("xplane", "telemetry"): FlightTelemetry,
    ("xplane", "session"): FlightSession,
}
"""Which model validates ``data`` for a (sim, kind); ``status`` and ``event`` are shared."""


class Envelope(BaseModel):
    """One message. ``data`` is validated by the model for its (sim, kind)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    v: Literal[1]
    sim: Sim
    kind: Kind
    seq: int = Field(ge=0, le=2**53, description="Increases by one per message sent")
    t: float = Field(ge=0, le=1e11, description="Bridge clock, Unix seconds")
    data: dict[str, Any]


class Batch(BaseModel):
    """The HTTP fallback: ``POST /api/bridge/v1/messages``."""

    model_config = ConfigDict(extra="forbid")

    messages: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_BATCH)


Payload = Status | Event | _Data


class Message(BaseModel):
    """A validated message: the envelope with ``data`` parsed into its model."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    sim: Sim
    kind: Kind
    seq: int
    t: float
    data: Any


class MessageError(ValueError):
    """A message that is not valid JSON or not a valid protocol message."""


def model_for(sim: str, kind: str) -> type[_Data] | None:
    if kind == "status":
        return Status
    if kind == "event":
        return Event
    return DATA_MODELS.get((sim, kind))


def parse_message(raw: dict[str, Any]) -> Message:
    try:
        envelope = Envelope.model_validate(raw)
    except ValidationError as exc:
        raise MessageError(_first(exc)) from exc
    model = model_for(envelope.sim, envelope.kind)
    if model is None:
        raise MessageError(f"{envelope.sim} has no {envelope.kind} messages")
    try:
        data = model.model_validate(envelope.data)
    except ValidationError as exc:
        raise MessageError(f"data.{_first(exc)}") from exc
    return Message(sim=envelope.sim, kind=envelope.kind, seq=envelope.seq, t=envelope.t, data=data)


def parse_text(text: str | bytes) -> Message:
    size = len(text if isinstance(text, bytes) else text.encode())
    if size > MAX_MESSAGE_BYTES:
        raise MessageError(f"message larger than {MAX_MESSAGE_BYTES} bytes")
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise MessageError("not valid JSON") from exc
    if not isinstance(raw, dict):
        raise MessageError("a message is a JSON object")
    return parse_message(raw)


def _first(exc: ValidationError) -> str:
    error = exc.errors()[0]
    where = ".".join(str(p) for p in error["loc"]) or "message"
    return f"{where}: {error['msg']}"[:200]


def json_schema() -> dict[str, Any]:
    """The JSON Schema (2020-12) of every message, for ``protocol/sim-bridge/v1``."""
    defs: dict[str, Any] = {}
    variants: list[dict[str, Any]] = []
    pairs: list[tuple[str, str, type[_Data]]] = [
        *((sim, kind, model) for (sim, kind), model in DATA_MODELS.items()),
        *(
            (sim, kind, model)
            for sim in ("iracing", "msfs", "xplane", "forza")
            for kind, model in (("status", Status), ("event", Event))
        ),
    ]
    for sim, kind, model in sorted(pairs, key=lambda p: (p[0], p[1])):
        schema = TypeAdapter(model).json_schema(ref_template="#/$defs/{model}")
        defs.update(schema.pop("$defs", {}))
        defs[model.__name__] = schema
        variants.append(
            {
                "if": {"properties": {"sim": {"const": sim}, "kind": {"const": kind}}},
                "then": {"properties": {"data": {"$ref": f"#/$defs/{model.__name__}"}}},
            }
        )
    envelope = Envelope.model_json_schema()
    envelope["properties"]["data"] = {"type": "object"}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://pixelhub.local/protocol/sim-bridge/v1/messages.schema.json",
        "title": "PixelHub sim telemetry message, protocol v1",
        "description": "Generated from pixelhub.integrations.simbridge.protocol; do not edit.",
        "type": "object",
        "required": envelope["required"],
        "additionalProperties": False,
        "properties": envelope["properties"],
        "allOf": variants,
        "$defs": dict(sorted(defs.items())),
    }
