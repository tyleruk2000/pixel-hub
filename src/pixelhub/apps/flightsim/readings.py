"""Text for the same instrument readings on every display profile."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pixelhub.apps.flightsim.model import number

if TYPE_CHECKING:
    from pixelhub.apps.flightsim.model import View

Reading = tuple[str, str, str]


def _mhz(value: float | None) -> str:
    return f"{value:.3f}" if value is not None else "--"


def systems(view: View) -> tuple[Reading, ...]:
    t = view.telemetry
    if t is None:
        return (
            ("AUTOPILOT", "--", ""),
            ("FUEL", "--", "GAL"),
            ("FLOW", "--", "GPH"),
            ("GEAR", "--", ""),
            ("FLAPS", "--", ""),
            ("ENGINES", "--", ""),
        )
    ap = t.autopilot
    modes = " ".join(
        label
        for label, enabled in (
            ("HDG", ap.heading),
            ("NAV", ap.nav),
            ("ALT", ap.altitude),
            ("APR", ap.approach),
            ("VS", ap.vertical_speed),
            ("SPD", ap.airspeed),
        )
        if enabled
    )
    gear = "--" if t.gear_down is None else "DOWN" if t.gear_down else "UP"
    engine_count = view.session.engines if view.session else None
    engines = number(t.engines_running)
    if engine_count is not None and t.engines_running is not None:
        engines = f"{engines}/{engine_count}"
    return (
        ("AUTOPILOT", (modes or "ON") if ap.master else "OFF", ""),
        ("FUEL", number(t.fuel_gal), "GAL"),
        ("FLOW", f"{t.fuel_flow_gph:.1f}" if t.fuel_flow_gph is not None else "--", "GPH"),
        ("GEAR", gear, ""),
        ("FLAPS", number(t.flaps_index), ""),
        ("ENGINES", engines, ""),
        ("AP ALT", number(ap.altitude_set_ft), "FT"),
        ("AP HDG", number(ap.heading_set_deg), "DEG"),
        ("PARK BRAKE", "SET" if t.parking_brake else "OFF", ""),
    )


def radios(view: View) -> tuple[Reading, ...]:
    t = view.telemetry
    r = t.radios if t else None
    return (
        ("COM1", _mhz(r.com1_mhz if r else None), "MHZ"),
        ("COM1 STBY", _mhz(r.com1_standby_mhz if r else None), "MHZ"),
        ("COM2", _mhz(r.com2_mhz if r else None), "MHZ"),
        ("NAV1", _mhz(r.nav1_mhz if r else None), "MHZ"),
        ("NAV2", _mhz(r.nav2_mhz if r else None), "MHZ"),
        ("XPDR", (r.transponder or "--") if r else "--", ""),
    )
