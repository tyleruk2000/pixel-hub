"""A small APRS packet parser for the formats a display needs (APRS 1.0.1).

Written from the APRS Protocol Reference 1.0.1 (APRS Working Group, 1999-2000):
uncompressed and compressed positions (chapters 8-9), Mic-E (chapter 10),
objects and items (11), weather reports (12), telemetry (13), messages,
bulletins and announcements (14) and status reports (16), in the TNC2 text
form used by APRS-IS and by ``pixelhub.providers.ax25`` for KISS frames.

Anything not understood is kept as ``kind="other"`` with the raw text; nothing
is guessed. Units are converted to metric once here (km/h, metres, Celsius,
hPa, mm, m/s) so apps convert for display only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pixelhub.providers.aprs_weather import Weather, parse_weather

PacketKind = Literal[
    "position", "mic-e", "object", "item", "message", "status", "weather", "telemetry", "other"
]
MessageKind = Literal["message", "ack", "rej", "bulletin", "announcement"]

KNOT_KMH = 1.852
FOOT_M = 0.3048
MAX_LINE = 512
"""APRS-IS: no line may exceed 512 bytes including CR/LF."""
MAX_COMMENT = 80

CALL_RE = re.compile(r"^[A-Za-z0-9]{1,9}(?:-[A-Za-z0-9]{1,2})?\*?$")
_ALTITUDE = re.compile(r"/A=(-?\d{6})")
_CSE_SPD = re.compile(r"^(\d{3})/(\d{3})")
_TELEMETRY = re.compile(r"^T#(\w{1,3}),?(.*)$")
_TIMESTAMP = re.compile(r"^(\d{6})([zh/])|^(\d{8})")
_MSGNO = re.compile(r"\{([A-Za-z0-9]{1,5})(?:\}.*)?$")
_TELEMETRY_META = ("PARM.", "UNIT.", "EQNS.", "BITS.")
MICE_MESSAGES = (
    "Off duty",
    "En route",
    "In service",
    "Returning",
    "Committed",
    "Special",
    "Priority",
    "Emergency",
)
"""Standard Mic-E message types M0..M7 (index = 7 - ABC bits); M7/C7 are Emergency."""


class AprsParseError(ValueError):
    """A line that is not a TNC2 packet at all (no ``SRC>DST:`` header)."""


@dataclass(frozen=True, slots=True)
class Position:
    latitude: float
    longitude: float
    symbol_table: str
    """``/`` primary, ``\\`` alternate, or an overlay character on the alternate table."""
    symbol: str
    course: int | None = None
    """Degrees true; None when unknown (APRS sends 000 for unknown)."""
    speed_kmh: float | None = None
    altitude_m: float | None = None
    ambiguity: int = 0
    """Digits blanked for position ambiguity (0-4)."""
    compressed: bool = False


@dataclass(frozen=True, slots=True)
class Message:
    addressee: str
    text: str
    number: str | None
    kind: MessageKind


@dataclass(frozen=True, slots=True)
class Packet:
    source: str
    destination: str
    path: tuple[str, ...]
    kind: PacketKind
    raw: str
    position: Position | None = None
    weather: Weather | None = None
    message: Message | None = None
    status: str | None = None
    comment: str = ""
    name: str | None = None
    """Object or item name (the station that sent it is ``source``)."""
    killed: bool = False
    """A killed object or item."""
    telemetry: tuple[float | None, ...] | None = None
    mice_message: str | None = None

    @property
    def subject(self) -> str:
        """What the packet is about: the object/item name, else the sender."""
        return self.name or self.source


# -- TNC2 header --------------------------------------------------------------------------


def parse_line(line: str) -> Packet:
    """Parse one TNC2 line ``SRC>DST,PATH*,qAR,IGATE:info``. Raises ``AprsParseError``."""
    line = line.rstrip("\r\n")
    if len(line.encode("utf-8", "replace")) > MAX_LINE:
        raise AprsParseError("line longer than 512 bytes")
    header, sep, info = line.partition(":")
    if not sep or ">" not in header:
        raise AprsParseError("not a TNC2 packet")
    source, _, rest = header.partition(">")
    parts = rest.split(",")
    destination, path = parts[0], tuple(p for p in parts[1:] if p)
    if not CALL_RE.match(source) or not CALL_RE.match(destination):
        raise AprsParseError("bad source or destination callsign")
    if not info:
        raise AprsParseError("empty information field")
    if info[0] == "}":  # third-party traffic: the inner packet is what matters
        inner = parse_line(info[1:])
        return Packet(
            inner.source,
            inner.destination,
            path,
            inner.kind,
            line,
            inner.position,
            inner.weather,
            inner.message,
            inner.status,
            inner.comment,
            inner.name,
            inner.killed,
            inner.telemetry,
            inner.mice_message,
        )
    return _parse_info(source, destination.upper(), path, info, line)


def path_summary(path: tuple[str, ...]) -> tuple[tuple[str, ...], str | None, str | None]:
    """(digipeaters that relayed it, the receiving iGate, the q construct) from a path."""
    digis: list[str] = []
    igate: str | None = None
    q: str | None = None
    for i, hop in enumerate(path):
        if hop.startswith("qA") and len(hop) == 3:  # noqa: PLR2004
            q = hop
            if i + 1 < len(path):
                igate = path[i + 1]
            break
        if hop.endswith("*"):
            name = hop[:-1]
            if not _generic_alias(name):
                digis.append(name)
            elif not digis:
                pass  # WIDE2* without a callsign: relayed by an unnamed digi
    return tuple(digis), igate, q


def _generic_alias(name: str) -> bool:
    base = name.split("-")[0].upper()
    return base.rstrip("0123456789") in ("WIDE", "TRACE", "RELAY", "TCPIP", "TCPXX", "RFONLY")


# -- information field --------------------------------------------------------------------


def _parse_info(
    source: str, destination: str, path: tuple[str, ...], info: str, raw: str
) -> Packet:
    kind = info[0]
    body = info[1:]
    base = {"source": source, "destination": destination, "path": path, "raw": raw}
    try:
        if kind in "!=":
            if body.startswith("!"):  # Ultimeter 2000 "!!" raw weather: not parsed
                return Packet(kind="other", **base)  # type: ignore[arg-type]
            return _position_packet(body, base)
        if kind in "/@":
            return _position_packet(body[7:], base)
        if kind in "`'\x1c\x1d":
            return _mice(destination, info, base)
        if kind == ";":
            return _object(body, base)
        if kind == ")":
            return _item(body, base)
        if kind == ":":
            return _message(body, base)
        if kind == ">":
            text = body[7:] if _TIMESTAMP.match(body) and body[6:7] == "z" else body
            return Packet(kind="status", status=_clean(text), **base)  # type: ignore[arg-type]
        if kind == "_":
            weather, _ = parse_weather(body[8:], positionless=True)
            return Packet(kind="weather", weather=weather, **base)  # type: ignore[arg-type]
        if kind == "T":
            return _telemetry(info, base)
    except (ValueError, IndexError):
        pass
    return Packet(kind="other", **base)  # type: ignore[arg-type]


def _clean(text: str) -> str:
    printable = "".join(c if c.isprintable() else " " for c in text).strip()
    return printable[:MAX_COMMENT]


def _position_packet(body: str, base: dict[str, object]) -> Packet:
    position, rest = parse_position(body)
    if position.symbol == "_":
        weather, rest = parse_weather(rest, positionless=False, compressed=position.compressed)
        if position.compressed and position.course is not None:
            weather = weather.with_wind(position.course, position.speed_kmh)
            position = Position(
                position.latitude, position.longitude, position.symbol_table, "_", compressed=True
            )
        return Packet(
            kind="weather",
            position=position,
            weather=weather,
            comment=_clean(rest),
            **base,  # type: ignore[arg-type]
        )
    position, comment = _extensions(position, rest)
    return Packet(kind="position", position=position, comment=comment, **base)  # type: ignore[arg-type]


def parse_position(body: str) -> tuple[Position, str]:
    """A position at the start of ``body`` (uncompressed or compressed); and the rest."""
    if body[:1].isdigit() or body[:1] == " ":
        return _uncompressed(body)
    return _compressed(body)


def _uncompressed(body: str) -> tuple[Position, str]:
    if len(body) < 19:  # noqa: PLR2004
        raise ValueError("short position")
    lat_text, table, lon_text, symbol = body[0:8], body[8], body[9:18], body[18]
    ambiguity = lat_text[:7].count(" ")
    lat = _degrees(lat_text[:7], 2, lat_text[7], "NS")
    lon = _degrees(lon_text[:8], 3, lon_text[8], "EW")
    return Position(lat, lon, table, symbol, ambiguity=ambiguity), body[19:]


def _degrees(text: str, degree_digits: int, hemisphere: str, letters: str) -> float:
    if hemisphere.upper() not in letters:
        raise ValueError("bad hemisphere")
    # Position ambiguity: blanked digits count as the middle of the range they hide.
    filled = text.replace(" ", "0")
    whole = float(filled[:degree_digits])
    minutes = float(filled[degree_digits:])
    if minutes >= 60 or (degree_digits == 2 and whole > 90) or whole > 180:  # noqa: PLR2004
        raise ValueError("position out of range")
    value = whole + minutes / 60.0
    return -value if hemisphere.upper() in "SW" else value


def _b91(chars: str) -> int:
    value = 0
    for c in chars:
        n = ord(c) - 33
        if not 0 <= n <= 90:  # noqa: PLR2004
            raise ValueError("not base-91")
        value = value * 91 + n
    return value


def _compressed(body: str) -> tuple[Position, str]:
    if len(body) < 13:  # noqa: PLR2004
        raise ValueError("short compressed position")
    table = body[0]
    if not (table in "/\\" or table.isupper() or "a" <= table <= "j"):
        raise ValueError("bad symbol table")
    if "a" <= table <= "j":
        table = str(ord(table) - ord("a"))  # overlay digits are sent as a-j
    lat = 90.0 - _b91(body[1:5]) / 380926.0
    lon = -180.0 + _b91(body[5:9]) / 190463.0
    symbol = body[9]
    c, s, t = body[10], body[11], body[12]
    course: int | None = None
    speed: float | None = None
    altitude: float | None = None
    if c != " ":
        cv, sv, tv = ord(c) - 33, ord(s) - 33, ord(t) - 33
        if (tv >> 3) & 0b11 == 0b10:  # GGA source: cs is altitude
            altitude = 1.002 ** _b91(c + s) * FOOT_M
        elif 0 <= cv <= 89:  # noqa: PLR2004
            course = cv * 4 or None
            speed = (1.08**sv - 1.0) * KNOT_KMH
    position = Position(lat, lon, table, symbol, course, speed, altitude, compressed=True)
    return position, body[13:]


def _extensions(position: Position, rest: str) -> tuple[Position, str]:
    course, speed, altitude = position.course, position.speed_kmh, position.altitude_m
    if not position.compressed and (m := _CSE_SPD.match(rest)):
        c, s = int(m.group(1)), int(m.group(2))
        course = c if 0 < c <= 360 else None  # noqa: PLR2004
        speed = s * KNOT_KMH
        rest = rest[7:]
    if m := _ALTITUDE.search(rest):
        altitude = int(m.group(1)) * FOOT_M
        rest = rest[: m.start()] + rest[m.end() :]
    updated = Position(
        position.latitude,
        position.longitude,
        position.symbol_table,
        position.symbol,
        course,
        speed,
        altitude,
        position.ambiguity,
        position.compressed,
    )
    return updated, _clean(rest)


# -- objects, items, messages, telemetry --------------------------------------------------


def _object(body: str, base: dict[str, object]) -> Packet:
    name, state = body[:9].rstrip(), body[9]
    if state not in "*_":
        raise ValueError("bad object")
    packet = _position_packet(body[17:], base)
    return _named(packet, name, killed=state == "_", kind="object")


def _item(body: str, base: dict[str, object]) -> Packet:
    cut = min((i for i in (body.find("!", 3), body.find("_", 3)) if i >= 0), default=-1)
    if not 3 <= cut <= 9:  # noqa: PLR2004
        raise ValueError("bad item")
    packet = _position_packet(body[cut + 1 :], base)
    return _named(packet, body[:cut].rstrip(), killed=body[cut] == "_", kind="item")


def _named(packet: Packet, name: str, *, killed: bool, kind: PacketKind) -> Packet:
    return Packet(
        packet.source,
        packet.destination,
        packet.path,
        "weather" if packet.kind == "weather" else kind,
        packet.raw,
        packet.position,
        packet.weather,
        comment=packet.comment,
        name=name,
        killed=killed,
    )


def _message(body: str, base: dict[str, object]) -> Packet:
    if len(body) < 10 or body[9] != ":":  # noqa: PLR2004
        raise ValueError("bad message")
    addressee = body[:9].strip().upper()
    text = body[10:]
    if text.startswith(_TELEMETRY_META):
        return Packet(kind="other", **base)  # type: ignore[arg-type]
    number: str | None = None
    lowered = text.lower()
    kind: MessageKind = "message"
    if lowered.startswith(("ack", "rej")) and len(text) <= 8 and " " not in text:  # noqa: PLR2004
        kind = "ack" if lowered.startswith("ack") else "rej"
        number = text[3:].split("}")[0] or None
        text = ""
    elif m := _MSGNO.search(text):
        number = m.group(1)
        text = text[: m.start()]
    if addressee.startswith("BLN") and kind == "message":
        rest = addressee[3:]
        kind = "bulletin" if rest[:1].isdigit() or not rest[:1].isalpha() else "announcement"
    message = Message(addressee, _clean(text), number, kind)
    return Packet(kind="message", message=message, **base)  # type: ignore[arg-type]


def _telemetry(info: str, base: dict[str, object]) -> Packet:
    m = _TELEMETRY.match(info)
    if not m:
        raise ValueError("bad telemetry")
    fields = m.group(2).split(",")
    values: list[float | None] = []
    for text in fields[:5]:
        try:
            values.append(float(text))
        except ValueError:
            values.append(None)
    return Packet(kind="telemetry", telemetry=tuple(values), **base)  # type: ignore[arg-type]


# -- Mic-E --------------------------------------------------------------------------------


def _mice_digit(c: str) -> tuple[int | None, int, bool]:
    """(latitude digit or None for ambiguity, message bit, custom?) of a destination char."""
    if c.isdigit():
        return int(c), 0, False
    if "A" <= c <= "J":
        return ord(c) - ord("A"), 1, True
    if c == "K":
        return None, 1, True
    if c == "L":
        return None, 0, False
    if "P" <= c <= "Y":
        return ord(c) - ord("P"), 1, False
    if c == "Z":
        return None, 1, False
    raise ValueError("bad Mic-E destination")


def _mice(destination: str, info: str, base: dict[str, object]) -> Packet:
    dest = destination.split("-")[0]
    if len(dest) != 6 or len(info) < 9:  # noqa: PLR2004
        raise ValueError("short Mic-E")
    decoded = [_mice_digit(c) for c in dest]
    digits = ["0" if d is None else str(d) for d, _, _ in decoded]
    ambiguity = sum(1 for d, _, _ in decoded if d is None)
    north = dest[3] >= "P"
    offset = dest[4] >= "P"
    west = dest[5] >= "P"
    lat = int(digits[0] + digits[1]) + float(f"{digits[2]}{digits[3]}.{digits[4]}{digits[5]}") / 60
    if lat > 90:  # noqa: PLR2004
        raise ValueError("Mic-E latitude out of range")
    d = ord(info[1]) - 28 + (100 if offset else 0)
    if 180 <= d <= 189:  # noqa: PLR2004
        d -= 80
    elif 190 <= d <= 199:  # noqa: PLR2004
        d -= 190
    m = ord(info[2]) - 28
    if m >= 60:  # noqa: PLR2004
        m -= 60
    h = ord(info[3]) - 28
    lon = d + (m + h / 100.0) / 60.0
    if lon > 180 or not 0 <= h < 100:  # noqa: PLR2004
        raise ValueError("Mic-E longitude out of range")
    sp, dc, se = ord(info[4]) - 28, ord(info[5]) - 28, ord(info[6]) - 28
    speed = sp * 10 + dc // 10
    course = (dc % 10) * 100 + se
    if speed >= 800:  # noqa: PLR2004
        speed -= 800
    if course >= 400:  # noqa: PLR2004
        course -= 400
    symbol, table = info[7], info[8]
    rest = info[9:]
    altitude: float | None = None
    if len(rest) >= 4 and rest[3] == "}":  # noqa: PLR2004
        altitude = _b91(rest[:3]) - 10000.0
        rest = rest[4:]
    elif rest[:1] in (">", "]") and len(rest) >= 5 and rest[4] == "}":  # noqa: PLR2004
        altitude = _b91(rest[1:4]) - 10000.0
        rest = rest[5:]
    elif rest[:1] in ("`", "'", "\x1d"):
        rest = ""  # Mic-E telemetry: not shown
    bits = [b for _, b, _ in decoded[:3]]
    custom = any(c for _, b, c in decoded[:3] if b)
    value = bits[0] * 4 + bits[1] * 2 + bits[2]
    message = "Emergency" if value == 0 else (f"Custom-{7 - value}" if custom else None)
    message = message or MICE_MESSAGES[7 - value]
    position = Position(
        -lat if not north else lat,
        -lon if west else lon,
        table,
        symbol,
        course if 0 < course <= 360 else None,  # noqa: PLR2004
        speed * KNOT_KMH,
        altitude,
        ambiguity,
    )
    return Packet(
        kind="mic-e",
        position=position,
        comment=_clean(rest),
        mice_message=message,
        **base,  # type: ignore[arg-type]
    )
