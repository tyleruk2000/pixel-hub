"""IATA flight numbers (``BA117``) to the ADS-B callsigns airlines usually fly them as
(``BAW117``), for "tell me when BA117 is on final".

Two-letter IATA airline designators mapped to ICAO three-letter designators,
hand-curated by PixelHub from public knowledge (designators are facts); only
well-known, unambiguous pairs. Many airlines fly some services under alphanumeric
callsigns that differ from the flight number (``BAW12AB``), so a watch can also
list the callsign itself.
"""

from __future__ import annotations

import re

IATA_TO_ICAO: dict[str, tuple[str, ...]] = {
    # Europe
    "A3": ("AEE",),
    "AF": ("AFR",),
    "AY": ("FIN",),
    "AZ": ("ITY",),
    "BA": ("BAW", "CFE", "EFW"),
    "BT": ("BTI",),
    "EI": ("EIN",),
    "EW": ("EWG",),
    "FI": ("ICE",),
    "FR": ("RYR", "RUK"),
    "IB": ("IBE",),
    "KL": ("KLM",),
    "LH": ("DLH",),
    "LM": ("LOG",),
    "LO": ("LOT",),
    "LS": ("EXS",),
    "LX": ("SWR",),
    "OS": ("AUA",),
    "SK": ("SAS",),
    "SN": ("BEL",),
    "TK": ("THY",),
    "TP": ("TAP",),
    "U2": ("EZY", "EJU", "EZS"),
    "VS": ("VIR",),
    "VY": ("VLG",),
    "W6": ("WZZ",),
    # Americas
    "AA": ("AAL",),
    "AC": ("ACA",),
    "AM": ("AMX",),
    "AS": ("ASA",),
    "AV": ("AVA",),
    "B6": ("JBU",),
    "CM": ("CMP",),
    "DL": ("DAL",),
    "F9": ("FFT",),
    "LA": ("LAN",),
    "NK": ("NKS",),
    "UA": ("UAL",),
    "WN": ("SWA",),
    "WS": ("WJA",),
    # Middle East, Africa, Asia-Pacific
    "AI": ("AIC",),
    "AT": ("RAM",),
    "CX": ("CPA",),
    "EK": ("UAE",),
    "ET": ("ETH",),
    "EY": ("ETD",),
    "JL": ("JAL",),
    "KE": ("KAL",),
    "LY": ("ELY",),
    "MS": ("MSR",),
    "NH": ("ANA",),
    "NZ": ("ANZ",),
    "QF": ("QFA",),
    "QR": ("QTR",),
    "SA": ("SAA",),
    "SQ": ("SIA",),
    "SV": ("SVA",),
}

_FLIGHT = re.compile(r"^([A-Z0-9]{2})\s*0*([0-9]{1,4}[A-Z]?)$")


def callsigns_for(flight: str) -> tuple[str, ...]:
    """Callsigns a watched flight may appear as: itself, plus ICAO forms of an IATA number.

    ``"BA 0117"`` -> ``("BA117", "BAW117", "CFE117", "EFW117")``; ``"BAW117"`` -> itself.
    """
    text = "".join(flight.upper().split())
    match = _FLIGHT.fullmatch(text)
    if match is None:
        return (text,) if text else ()
    airline, number = match.groups()
    return (f"{airline}{number}", *(f"{icao}{number}" for icao in IATA_TO_ICAO.get(airline, ())))
