"""APRS sources: an APRS-IS client and a KISS-over-TCP TNC, both strictly receive-only.

APRS-IS (aprs-is.net, "Connecting to APRS-IS", verified 2026-11-29): connect to
a Tier 2 server's user-defined filter port (``rotate.aprs2.net:14580``), wait
for the server's ``#`` banner and send one login line::

    user M0ABC-PH pass -1 vers PixelHub 0.1.0 filter r/51.50/-0.12/50 g/M0ABC*

Passcode ``-1`` is the documented receive-only login: the server marks the
connection unverified and never accepts packets from it. PixelHub sends the
login line and nothing else, ever. Lines starting with ``#`` are server
comments and keepalives (aprsc sends one every 20 s); no line exceeds 512 bytes.

The KISS source reads a TNC such as Direwolf (``KISSPORT``, default 8001) on
the local network through the SSRF guard's LAN opt-in, decodes AX.25 UI
frames and never writes to the socket.

Both fold packets into an ``AprsLog`` (bounded) and push its ``AprsState``.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Hashable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from pixelhub import __version__
from pixelhub.providers.aprs_log import EMPTY_STATE, AprsLog, AprsState
from pixelhub.providers.aprs_packet import MAX_LINE, AprsParseError, parse_line
from pixelhub.providers.ax25 import KissDecoder, ui_frame_to_tnc2
from pixelhub.providers.geo import destination
from pixelhub.providers.netguard import resolve_safe
from pixelhub.providers.push import PushProvider

if TYPE_CHECKING:
    from pixelhub.providers.push import PushSink

ATTRIBUTION = "APRS-IS: amateur radio stations via the APRS-IS network (aprs2.net)"
ATTRIBUTION_URL = "https://www.aprs-is.net/"
KISS_ATTRIBUTION = "Your own TNC (KISS over TCP)"
DEFAULT_SERVER = "rotate.aprs2.net"
DEFAULT_PORT = 14580
DEFAULT_KISS_PORT = 8001
SOFTWARE = "PixelHub"
CONNECT_TIMEOUT = 15.0
IDLE_TIMEOUT = 90.0
"""Servers send a ``#`` keepalive about every 20 s: silence this long means the link died."""
PUBLISH_EVERY = 1.0
"""At most one new snapshot a second while packets stream in."""
RESTAMP_EVERY = 60.0
MAX_RANGE_KM = 300
LOGIN_RE = re.compile(r"^[A-Z0-9]{3,6}(?:-[A-Z0-9]{1,2})?$")
"""aprs-is.net login rules: alphanumeric, an optional 1-2 character SSID, at most 9 in all."""
FILTER_RE = re.compile(r"^[A-Za-z0-9/*.\- ]{0,200}$")
_LOGRESP = re.compile(r"^# logresp (\S+) (verified|unverified)(?:, server (\S+))?")

Opener = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def login_line(login: str, server_filter: str) -> str:
    """The receive-only login: passcode -1, no packets will ever follow it."""
    if not LOGIN_RE.match(login):
        raise ValueError(f"not a valid APRS-IS login: {login!r}")
    if not FILTER_RE.match(server_filter):
        raise ValueError("the filter has characters APRS-IS filters do not use")
    line = f"user {login} pass -1 vers {SOFTWARE} {__version__}"
    if server_filter.strip():
        line += f" filter {server_filter.strip()}"
    return line + "\r\n"


def build_filter(
    latitude: float | None,
    longitude: float | None,
    range_km: int,
    *,
    callsign: str,
    watch: tuple[str, ...] = (),
    extra: str = "",
) -> str:
    """A server-side filter: a range around home, messages to the owner (``g/``) and the
    watch list (``b/``). javAPRSFilter is additive: each part adds packets."""
    parts: list[str] = []
    if latitude is not None and longitude is not None:
        km = max(1, min(MAX_RANGE_KM, range_km))
        parts.append(f"r/{latitude:.2f}/{longitude:.2f}/{km}")
    base = callsign.split("-", maxsplit=1)[0]
    parts.append(f"g/{base}*")
    if watch:
        parts.append("b/" + "/".join(watch[:9]))
    if extra.strip():
        parts.append(extra.strip())
    return " ".join(parts)


async def open_public(host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connect to a public host: resolved once, every address checked by the SSRF guard."""
    return await _open_checked(host, port, allow_private=False)


async def _open_checked(
    host: str, port: int, *, allow_private: bool
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    addresses = await resolve_safe(f"http://{host}:{port}/", allow_private=allow_private)
    last: OSError | None = None
    for address in addresses:
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                return await asyncio.open_connection(str(address), port)
        except OSError as exc:
            last = exc
    raise last or OSError(f"cannot connect to {host}:{port}")


def lan_opener(*, allow_private: bool) -> Opener:
    async def opener(host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await _open_checked(host, port, allow_private=allow_private)

    return opener


async def read_lines(
    reader: asyncio.StreamReader, *, idle_timeout: float, tick: float = PUBLISH_EVERY
) -> AsyncIterator[bytes | None]:
    """Lines (without CR/LF) as they arrive, and ``None`` every ``tick`` seconds of quiet.
    Lines longer than 512 bytes are dropped. Raises ``ConnectionError`` at EOF or after
    ``idle_timeout`` seconds without a byte."""
    buffer = bytearray()
    quiet = 0.0
    while True:
        try:
            async with asyncio.timeout(tick):
                chunk = await reader.read(4096)
        except TimeoutError:
            quiet += tick
            if quiet >= idle_timeout:
                raise ConnectionError(f"no data from the server for {idle_timeout:.0f}s") from None
            yield None
            continue
        if not chunk:
            raise ConnectionError("the server closed the connection")
        quiet = 0.0
        buffer += chunk
        while (end := buffer.find(b"\n")) >= 0:
            line = bytes(buffer[:end]).rstrip(b"\r")
            del buffer[: end + 1]
            if len(line) <= MAX_LINE:
                yield line
        if len(buffer) > MAX_LINE:
            buffer.clear()  # an over-long line: drop it up to its end
        yield None


@dataclass
class _Publisher:
    sink: PushSink[AprsState]
    log: AprsLog
    now: Callable[[], datetime]
    dirty: bool = False
    last: datetime | None = None

    def changed(self) -> None:
        self.dirty = True

    def tick(self, *, restamp: bool = False) -> None:
        now = self.now()
        due = self.last is None or (now - self.last).total_seconds() >= PUBLISH_EVERY
        stamp_due = (
            self.last is None or (now - self.last).total_seconds() >= RESTAMP_EVERY or restamp
        )
        if (self.dirty and due) or stamp_due:
            self.sink.value(self.log.state(now), now)
            self.dirty = False
            self.last = now


class _AprsSource(PushProvider[AprsState]):
    refresh_interval = timedelta(seconds=10)
    """Only the simulated sampling period."""

    def __init__(
        self,
        latitude: float | None,
        longitude: float | None,
        owner: str,
        *,
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        self.latitude = latitude
        self.longitude = longitude
        self.owner = owner
        self._now = now
        self.log = AprsLog()
        """Kept across reconnects so a dropped link does not empty the picture."""

    def _ingest(self, text: str, publisher: _Publisher) -> None:
        try:
            packet = parse_line(text)
        except AprsParseError:
            return
        self.log.add(packet, self._now())
        publisher.changed()

    def simulated(self) -> SimulatedAprs:
        return SimulatedAprs(self.latitude, self.longitude, self.owner)


class AprsIsFeed(_AprsSource):
    """APRS-IS over TCP, receive-only (passcode -1). See the module docstring."""

    id = "aprs-is"
    source = "aprs-is"
    stale_after = timedelta(minutes=5)
    backoff_base = timedelta(seconds=30)
    backoff_max = timedelta(minutes=10)
    """Reconnect etiquette: never hammer a volunteer-run server."""

    def __init__(
        self,
        login: str,
        server_filter: str,
        *,
        latitude: float | None,
        longitude: float | None,
        server: str = DEFAULT_SERVER,
        port: int = DEFAULT_PORT,
        now: Callable[[], datetime] = _utcnow,
        opener: Opener = open_public,
    ) -> None:
        super().__init__(latitude, longitude, login, now=now)
        self.login = login
        self.server_filter = server_filter
        self.server = server
        self.port = port
        self._opener = opener
        self._line = login_line(login, server_filter)

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.login, self.server, self.port, self.server_filter)

    async def listen(self, sink: PushSink[AprsState]) -> None:
        reader, writer = await self._opener(self.server, self.port)
        publisher = _Publisher(sink, self.log, self._now)
        try:
            logged_in = False
            async for raw in read_lines(reader, idle_timeout=IDLE_TIMEOUT):
                if raw is None:
                    publisher.tick()
                    continue
                text = raw.decode("utf-8", errors="replace")
                if text.startswith("#"):
                    if not logged_in:  # the banner: now (and only now) send the login
                        writer.write(self._line.encode("ascii"))
                        await writer.drain()
                        logged_in = True
                    elif m := _LOGRESP.match(text):
                        self.log.verified = m.group(2) == "verified"
                        self.log.server = m.group(3)
                    publisher.tick(restamp=True)
                    continue
                if logged_in:
                    self._ingest(text, publisher)
                    publisher.tick()
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()


class KissTncFeed(_AprsSource):
    """A KISS TNC over TCP (Direwolf, a hardware TNC behind a serial-to-TCP bridge)."""

    id = "aprs-kiss"
    source = "kiss-tnc"
    stale_after = timedelta(hours=1)
    """RF can be quiet for a long time; the link itself is checked by TCP."""
    backoff_base = timedelta(seconds=5)
    backoff_max = timedelta(minutes=2)

    def __init__(
        self,
        host: str,
        port: int,
        *,
        local_network: bool,
        owner: str,
        latitude: float | None,
        longitude: float | None,
        now: Callable[[], datetime] = _utcnow,
        opener: Opener | None = None,
    ) -> None:
        super().__init__(latitude, longitude, owner, now=now)
        self.host = host
        self.port = port
        self.local_network = local_network
        self._opener = opener or lan_opener(allow_private=local_network)

    @property
    def params(self) -> tuple[Hashable, ...]:
        return (self.host, self.port, self.local_network)

    async def listen(self, sink: PushSink[AprsState]) -> None:
        reader, writer = await self._opener(self.host, self.port)
        self.log.server = f"{self.host}:{self.port}"
        publisher = _Publisher(sink, self.log, self._now)
        decoder = KissDecoder()
        publisher.tick(restamp=True)
        try:
            while True:
                try:
                    async with asyncio.timeout(PUBLISH_EVERY):
                        chunk = await reader.read(4096)
                except TimeoutError:
                    publisher.tick()
                    continue
                if not chunk:
                    raise ConnectionError("the TNC closed the connection")
                for frame in decoder.feed(chunk):
                    with contextlib.suppress(ValueError):
                        self._ingest(ui_frame_to_tnc2(frame), publisher)
                publisher.tick()
        finally:
            writer.close()  # nothing was ever written
            with contextlib.suppress(Exception):
                await writer.wait_closed()


# -- simulation ---------------------------------------------------------------------------

_SIM_STATIONS: tuple[tuple[str, float, float, str, str, int, str], ...] = (
    # callsign, bearing, km, table, symbol, period s, extra info after the symbol
    ("SIM1-9", 40.0, 6.0, "/", ">", 60, "087/030Commuting"),
    ("SIM2", 200.0, 12.5, "/", "-", 600, "Home station"),
    ("SIM3-10", 310.0, 21.0, "I", "&", 300, "RX-only iGate"),
    ("SIM4-1", 95.0, 33.0, "/", "#", 900, "Hilltop digi"),
    ("SIMWX", 150.0, 8.0, "/", "_", 300, "180/007g012t050r000p004P002h87b10132"),
    ("SIM5-7", 260.0, 3.0, "/", "[", 120, "Walking the dog"),
    ("SIM6-5", 15.0, 48.0, "/", "k", 180, "060/045"),
    ("SIM7", 120.0, 64.0, "/", "y", 1200, "Club station"),
    ("SIMWX2", 330.0, 41.0, "/", "_", 600, "270/015g024t043r002p010P006h92b10098"),
    ("SIM8-14", 75.0, 18.0, "/", "u", 240, "110/050"),
)


def _sim_line(call: str, lat: float, lon: float, *, symbol: tuple[str, str], extra: str) -> str:
    def dm(value: float, width: int, letters: str) -> str:
        hemisphere = letters[0] if value >= 0 else letters[1]
        value = abs(value)
        degrees = int(value)
        minutes = (value - degrees) * 60
        return f"{degrees:0{width}d}{minutes:05.2f}{hemisphere}"

    position = f"{dm(lat, 2, 'NS')}{symbol[0]}{dm(lon, 3, 'EW')}{symbol[1]}"
    return f"{call}>APRS,WIDE2-1,qAR,SIM3-10:!{position}{extra}"


class SimulatedAprs:
    """Deterministic stations around home (or a default spot), messages to the owner."""

    def __init__(self, latitude: float | None, longitude: float | None, owner: str) -> None:
        self.latitude = 51.5 if latitude is None else latitude
        self.longitude = -0.12 if longitude is None else longitude
        self.owner = owner.split("-", maxsplit=1)[0] or "N0CALL"

    def sample(self, now: datetime) -> AprsState:
        log = AprsLog()
        log.server = "SIMULATED"
        events: list[tuple[datetime, str]] = []
        t = now.timestamp()
        for i, (call, bearing, km, table, symbol, period, extra) in enumerate(_SIM_STATIONS):
            for back in (2, 1, 0):  # three reports each, so counts and tracks exist
                heard = t - ((t + i * 37) % period) - back * period
                moving = symbol != "_" and extra[:3].isdigit() and extra[3:4] == "/"
                drift = (heard / 60.0) % 360 if moving else 0.0
                lat, lon = destination(
                    self.latitude, self.longitude, (bearing + drift * 0.1) % 360, km
                )
                stamp = datetime.fromtimestamp(heard, UTC)
                events.append(
                    (stamp, _sim_line(call, lat, lon, symbol=(table, symbol), extra=extra))
                )
        bucket = math.floor(t / 600) * 600
        events.append(
            (
                datetime.fromtimestamp(bucket - 240, UTC),
                f"SIM2>APRS,WIDE2-1,qAR,SIM3-10::{self.owner:<9}:Net tonight 8pm on 2m?{{12",
            )
        )
        events.append(
            (
                datetime.fromtimestamp(bucket - 60, UTC),
                "SIM4-1>APRS,qAR,SIM3-10::BLN1     :Repeater maintenance Sat 10:00",
            )
        )
        events.append(
            (
                datetime.fromtimestamp(bucket - 500, UTC),
                f"SIM5-7>APRS,qAR,SIM3-10::{self.owner:<9}:Heard you on the hill, 59{{7",
            )
        )
        for at, line in sorted(events):
            if at <= now:
                log.add(parse_line(line), at)
        return log.state(now)


__all__ = [
    "ATTRIBUTION",
    "ATTRIBUTION_URL",
    "DEFAULT_KISS_PORT",
    "DEFAULT_PORT",
    "DEFAULT_SERVER",
    "EMPTY_STATE",
    "KISS_ATTRIBUTION",
    "AprsIsFeed",
    "KissTncFeed",
    "SimulatedAprs",
    "build_filter",
    "login_line",
    "read_lines",
]
