"""Microsoft Flight Simulator 2020/2024 through SimConnect.

Three data definitions on the user aircraft:

* ``FAST``: on-ground flag, vertical speed, touchdown velocity, g, IAS, every
  second simulation frame. Only the touchdown detector reads it: it is what
  makes a landing rate honest without sending 30 messages a second.
* ``MAIN``: position, speeds, attitude, systems, radios, GPS; every second
  frame and only when something changed. The throttle sends at most
  ``telemetry_hz``.
* ``TEXT``: aircraft title and ATC identity, GPS waypoint names; once a second
  when changed.

SimConnect accepts several clients at once, so this runs alongside Volanta,
Navigraph or anything else that uses it (expected from SimConnect's design;
not tested here, see docs/flight-sim.md).
"""

from __future__ import annotations

import logging
import struct
from collections.abc import Callable
from typing import Any

from pixelhub_bridge.protocol import Sample, clean
from pixelhub_bridge.sources import simconnect as sc
from pixelhub_bridge.sources.base import SourceLostError
from pixelhub_bridge.sources.simconnect import INT32, STRING64, STRING256, Datum

log = logging.getLogger(__name__)

FAST, MAIN, TEXT = 1, 2, 3
EVENT_PAUSE, EVENT_SIM = 10, 11
M_PER_NM = 1852.0
CLIENT_NAME = "PixelHub Sim Bridge"

FAST_DATUMS = (
    Datum("on_ground", "SIM ON GROUND", "bool", INT32),
    Datum("vs_fpm", "VERTICAL SPEED", "feet per minute"),
    Datum("touchdown_fps", "PLANE TOUCHDOWN NORMAL VELOCITY", "feet per second"),
    Datum("g", "G FORCE", "gforce"),
    Datum("ias_kt", "AIRSPEED INDICATED", "knots"),
    Datum("lat", "PLANE LATITUDE", "degrees"),
    Datum("lon", "PLANE LONGITUDE", "degrees"),
)
ENGINES = 4
MAIN_DATUMS = (
    Datum("lat", "PLANE LATITUDE", "degrees"),
    Datum("lon", "PLANE LONGITUDE", "degrees"),
    Datum("altitude_ft", "PLANE ALTITUDE", "feet"),
    Datum("indicated_altitude_ft", "INDICATED ALTITUDE", "feet"),
    Datum("agl_ft", "PLANE ALT ABOVE GROUND", "feet"),
    Datum("ias_kt", "AIRSPEED INDICATED", "knots"),
    Datum("tas_kt", "AIRSPEED TRUE", "knots"),
    Datum("gs_kt", "GROUND VELOCITY", "knots"),
    Datum("vs_fpm", "VERTICAL SPEED", "feet per minute"),
    Datum("heading_mag_deg", "PLANE HEADING DEGREES MAGNETIC", "degrees"),
    Datum("heading_true_deg", "PLANE HEADING DEGREES TRUE", "degrees"),
    Datum("on_ground", "SIM ON GROUND", "bool", INT32),
    Datum("parking_brake", "BRAKE PARKING POSITION", "bool", INT32),
    Datum("gear_down", "GEAR HANDLE POSITION", "bool", INT32),
    Datum("flaps_index", "FLAPS HANDLE INDEX", "number", INT32),
    Datum("fuel_gal", "FUEL TOTAL QUANTITY", "gallons"),
    Datum("fuel_lb", "FUEL TOTAL QUANTITY WEIGHT", "pounds"),
    *(Datum(f"ff{i}", f"ENG FUEL FLOW GPH:{i}", "gallons per hour") for i in range(1, 5)),
    *(Datum(f"eng{i}", f"GENERAL ENG COMBUSTION:{i}", "bool", INT32) for i in range(1, 5)),
    Datum("engines", "NUMBER OF ENGINES", "number", INT32),
    Datum("ap_master", "AUTOPILOT MASTER", "bool", INT32),
    Datum("ap_heading", "AUTOPILOT HEADING LOCK", "bool", INT32),
    Datum("ap_altitude", "AUTOPILOT ALTITUDE LOCK", "bool", INT32),
    Datum("ap_nav", "AUTOPILOT NAV1 LOCK", "bool", INT32),
    Datum("ap_approach", "AUTOPILOT APPROACH HOLD", "bool", INT32),
    Datum("ap_vs", "AUTOPILOT VERTICAL HOLD", "bool", INT32),
    Datum("ap_speed", "AUTOPILOT AIRSPEED HOLD", "bool", INT32),
    Datum("ap_alt_set", "AUTOPILOT ALTITUDE LOCK VAR", "feet"),
    Datum("ap_hdg_set", "AUTOPILOT HEADING LOCK DIR", "degrees"),
    Datum("com1", "COM ACTIVE FREQUENCY:1", "MHz"),
    Datum("com1_sb", "COM STANDBY FREQUENCY:1", "MHz"),
    Datum("com2", "COM ACTIVE FREQUENCY:2", "MHz"),
    Datum("nav1", "NAV ACTIVE FREQUENCY:1", "MHz"),
    Datum("nav2", "NAV ACTIVE FREQUENCY:2", "MHz"),
    Datum("xpdr", "TRANSPONDER CODE:1", "Bco16", INT32),
    Datum("gps_plan", "GPS IS ACTIVE FLIGHT PLAN", "bool", INT32),
    Datum("gps_wp_m", "GPS WP DISTANCE", "meters"),
    Datum("gps_wp_ete", "GPS WP ETE", "seconds"),
    Datum("gps_ete", "GPS ETE", "seconds"),
    Datum("gps_index", "GPS FLIGHT PLAN WP INDEX", "number", INT32),
    Datum("gps_count", "GPS FLIGHT PLAN WP COUNT", "number", INT32),
)
TEXT_DATUMS = (
    Datum("title", "TITLE", "", STRING256),
    Datum("atc_id", "ATC ID", "", STRING64),
    Datum("atc_model", "ATC MODEL", "", STRING64),
    Datum("atc_type", "ATC TYPE", "", STRING64),
    Datum("atc_airline", "ATC AIRLINE", "", STRING64),
    Datum("atc_flight_number", "ATC FLIGHT NUMBER", "", STRING64),
    Datum("next_wp", "GPS WP NEXT ID", "", STRING64),
    Datum("prev_wp", "GPS WP PREV ID", "", STRING64),
    Datum("approach_airport", "GPS APPROACH AIRPORT ID", "", STRING64),
)
DEFINITIONS = {FAST: FAST_DATUMS, MAIN: MAIN_DATUMS, TEXT: TEXT_DATUMS}


def transponder(value: Any) -> str | None:  # noqa: ANN401
    """``TRANSPONDER CODE`` in BCO16: each hex digit is one squawk digit (0x1200 = 1200)."""
    if not isinstance(value, int) or value < 0:
        return None
    code = f"{value & 0xFFFF:04x}"
    return code if all(c in "01234567" for c in code) else None


def _mhz(value: Any) -> float | None:  # noqa: ANN401
    return (
        round(float(value), 3) if isinstance(value, (int, float)) and 100 <= value <= 200 else None
    )


def _seconds(value: Any) -> float | None:  # noqa: ANN401
    return float(value) if isinstance(value, (int, float)) and value >= 0 else None


def _deg(value: Any) -> float | None:  # noqa: ANN401
    return float(value) % 360 if isinstance(value, (int, float)) else None


def telemetry(raw: dict[str, Any], text: dict[str, Any], paused: bool) -> dict[str, Any]:
    engines = max(0, min(ENGINES, int(raw.get("engines") or 0)))
    flows = [float(raw.get(f"ff{i}") or 0.0) for i in range(1, engines + 1)]
    plan = bool(raw.get("gps_plan"))
    return {
        "lat": max(-90.0, min(90.0, float(raw.get("lat") or 0.0))),
        "lon": ((float(raw.get("lon") or 0.0) + 180) % 360) - 180,
        "altitude_ft": float(raw.get("altitude_ft") or 0.0),
        "indicated_altitude_ft": raw.get("indicated_altitude_ft"),
        "agl_ft": raw.get("agl_ft"),
        "ias_kt": max(0.0, float(raw.get("ias_kt") or 0.0)),
        "tas_kt": max(0.0, float(raw.get("tas_kt") or 0.0)),
        "gs_kt": max(0.0, float(raw.get("gs_kt") or 0.0)),
        "vs_fpm": raw.get("vs_fpm"),
        "heading_mag_deg": _deg(raw.get("heading_mag_deg")),
        "heading_true_deg": _deg(raw.get("heading_true_deg")),
        "on_ground": bool(raw.get("on_ground")),
        "parking_brake": bool(raw.get("parking_brake")),
        "engines_running": sum(1 for i in range(1, engines + 1) if raw.get(f"eng{i}")),
        "gear_down": bool(raw.get("gear_down")),
        "flaps_index": max(0, min(20, int(raw.get("flaps_index") or 0))),
        "fuel_gal": max(0.0, float(raw.get("fuel_gal") or 0.0)),
        "fuel_lb": max(0.0, float(raw.get("fuel_lb") or 0.0)),
        "fuel_flow_gph": round(sum(flows), 2) if flows else None,
        "autopilot": {
            "master": bool(raw.get("ap_master")),
            "heading": bool(raw.get("ap_heading")),
            "altitude": bool(raw.get("ap_altitude")),
            "nav": bool(raw.get("ap_nav")),
            "approach": bool(raw.get("ap_approach")),
            "vertical_speed": bool(raw.get("ap_vs")),
            "airspeed": bool(raw.get("ap_speed")),
            "altitude_set_ft": raw.get("ap_alt_set"),
            "heading_set_deg": _deg(raw.get("ap_hdg_set")),
        },
        "radios": {
            "com1_mhz": _mhz(raw.get("com1")),
            "com1_standby_mhz": _mhz(raw.get("com1_sb")),
            "com2_mhz": _mhz(raw.get("com2")),
            "nav1_mhz": _mhz(raw.get("nav1")),
            "nav2_mhz": _mhz(raw.get("nav2")),
            "transponder": transponder(raw.get("xpdr")),
        },
        "gps": {
            "active_plan": plan,
            "next_waypoint": (text.get("next_wp") or None) if plan else None,
            "previous_waypoint": (text.get("prev_wp") or None) if plan else None,
            "waypoint_distance_nm": (
                round(float(raw.get("gps_wp_m") or 0) / M_PER_NM, 2) if plan else None
            ),
            "waypoint_ete_s": _seconds(raw.get("gps_wp_ete")) if plan else None,
            "destination_ete_s": _seconds(raw.get("gps_ete")) if plan else None,
            "waypoint_index": raw.get("gps_index") if plan else None,
            "waypoint_count": raw.get("gps_count") if plan else None,
            "approach_airport": text.get("approach_airport") or None,
        },
        "sim_paused": paused,
    }


def session(text: dict[str, Any], engines: int | None) -> dict[str, Any]:
    return {
        "title": str(text.get("title") or "")[:128],
        "atc_id": str(text.get("atc_id") or "")[:64],
        "atc_model": str(text.get("atc_model") or "")[:64],
        "atc_type": str(text.get("atc_type") or "")[:64],
        "atc_airline": str(text.get("atc_airline") or "")[:64],
        "atc_flight_number": str(text.get("atc_flight_number") or "")[:64],
        "engines": engines,
    }


class TouchdownDetector:
    """Air to ground on the fast definition: the landing rate is the sim's touchdown
    normal velocity when it reports one, else the vertical speed sampled just before
    contact. Bounces within ``bounce_s`` of the first contact are ignored; takeoff is
    ground to air above ``takeoff_kt``."""

    def __init__(self, bounce_s: float = 5.0, takeoff_kt: float = 40.0) -> None:
        self.bounce_s = bounce_s
        self.takeoff_kt = takeoff_kt
        self._on_ground: bool | None = None
        self._last_vs: float | None = None
        self._peak_g = 1.0
        self._touchdown_at = -1e9

    def feed(self, fast: dict[str, Any], now: float) -> dict[str, Any] | None:
        on_ground = bool(fast.get("on_ground"))
        vs = fast.get("vs_fpm")
        g = fast.get("g")
        event: dict[str, Any] | None = None
        if self._on_ground is False and on_ground and now - self._touchdown_at > self.bounce_s:
            self._touchdown_at = now
            fps = fast.get("touchdown_fps")
            fpm: float | None = None
            if isinstance(fps, (int, float)) and fps != 0:
                fpm = -abs(fps) * 60.0
            else:
                fpm = self._last_vs if self._last_vs is not None else None
            event = {
                "type": "touchdown",
                "fpm": round(fpm) if fpm is not None else None,
                "g": round(max(self._peak_g, float(g or 1.0)), 2),
                "ias_kt": round(float(fast.get("ias_kt") or 0.0), 1),
                "lat": fast.get("lat"),
                "lon": fast.get("lon"),
            }
        elif (
            self._on_ground is True
            and not on_ground
            and now - self._touchdown_at > self.bounce_s
            and float(fast.get("ias_kt") or 0.0) >= self.takeoff_kt
        ):
            event = {
                "type": "takeoff",
                "ias_kt": round(float(fast.get("ias_kt") or 0.0), 1),
                "lat": fast.get("lat"),
                "lon": fast.get("lon"),
            }
        if not on_ground and isinstance(vs, (int, float)):
            self._last_vs = float(vs)
            self._peak_g = 1.0
        elif isinstance(g, (int, float)):
            self._peak_g = max(self._peak_g, float(g))
        self._on_ground = on_ground
        return event


def real_api(dll: str | None = None) -> sc.SimConnectApi:
    path = sc.find_dll(dll)
    if path is None:
        raise OSError("SimConnect.dll not found: install the MSFS SDK or set its path")
    return sc.CtypesSimConnect(path)


class MsfsSource:
    sim = "msfs"
    poll_interval = 0.05

    def __init__(
        self, factory: Callable[[], sc.SimConnectApi] | None = None, dll: str | None = None
    ) -> None:
        self._dll = dll
        self._factory = factory or (lambda: real_api(self._dll))
        self._test = factory is not None
        self._api: sc.SimConnectApi | None = None
        self._main: dict[str, Any] | None = None
        self._text: dict[str, Any] = {}
        self._paused = False
        self._detector = TouchdownDetector()
        self._version: str | None = None

    def available(self) -> tuple[bool, str]:
        if self._test:
            return True, "test SimConnect"
        import os  # noqa: PLC0415

        if os.name != "nt":
            return False, "SimConnect runs on Windows only"
        path = sc.find_dll(self._dll)
        if path is None:
            return False, "SimConnect.dll not found (MSFS SDK not installed?)"
        return True, str(path)

    def open(self) -> bool:
        try:
            api = self._factory()
            api.open(CLIENT_NAME)
        except OSError:
            return False
        for define_id, datums in DEFINITIONS.items():
            for datum in datums:
                api.add_to_data_definition(define_id, datum.name, datum.units, datum.datatype)
        api.request_data_on_sim_object(FAST, FAST, sc.PERIOD_SIM_FRAME, 0, 1)
        api.request_data_on_sim_object(MAIN, MAIN, sc.PERIOD_SIM_FRAME, sc.FLAG_CHANGED, 1)
        api.request_data_on_sim_object(TEXT, TEXT, sc.PERIOD_SECOND, sc.FLAG_CHANGED, 0)
        api.subscribe_to_system_event(EVENT_PAUSE, "Pause")
        api.subscribe_to_system_event(EVENT_SIM, "Sim")
        self._api = api
        self._main = None
        self._text = {}
        self._detector = TouchdownDetector()
        log.info("SimConnect connected")
        return True

    def close(self) -> None:
        if self._api is not None:
            self._api.close()
        self._api = None

    def version(self) -> str | None:
        return self._version

    def read(self, now: float) -> list[Sample]:  # noqa: PLR0912 - one branch per record
        api = self._api
        if api is None:
            raise SourceLostError("not connected")
        events: list[Sample] = []
        for _ in range(256):  # drain, bounded
            received = api.get_next_dispatch()
            if received is None:
                break
            kind, raw = received
            if kind == sc.RECV_QUIT:
                raise SourceLostError("the simulator closed")
            if kind == sc.RECV_OPEN and len(raw) >= 284:
                major, minor = struct.unpack_from("<II", raw, 268)
                self._version = f"{major}.{minor}"
            elif kind == sc.RECV_EVENT and len(raw) >= 24:
                _group, event_id, value = struct.unpack_from("<III", raw, 12)
                if event_id == EVENT_PAUSE:
                    self._paused = bool(value)
            elif kind == sc.RECV_EXCEPTION and len(raw) >= 24:
                code, send_id, index = struct.unpack_from("<III", raw, 12)
                log.warning("SimConnect exception %d (send %d, parameter %d)", code, send_id, index)
            elif kind == sc.RECV_SIMOBJECT_DATA and len(raw) >= sc.DATA_OFFSET:
                define_id = sc.SIMOBJECT_HEADER.unpack_from(raw, sc.RECV_HEADER.size)[2]
                datums = DEFINITIONS.get(define_id)
                if datums is None:
                    continue
                values = sc.decode(raw, sc.DATA_OFFSET, datums)
                if define_id == FAST:
                    if (event := self._detector.feed(values, now)) is not None:
                        events.append(Sample(self.sim, "event", clean(event), now))
                elif define_id == MAIN:
                    self._main = values
                else:
                    self._text = values
        samples: list[Sample] = []
        if self._text:
            engines = int(self._main.get("engines") or 0) if self._main else None
            samples.append(Sample(self.sim, "session", clean(session(self._text, engines)), now))
        if self._main is not None:
            data = clean(telemetry(self._main, self._text, self._paused))
            samples.append(Sample(self.sim, "telemetry", data, now))
        return samples + events
