"""Receive-only reception reports. Wire protocols and usage terms in docs/radio-activity.md."""

from __future__ import annotations

import asyncio
import contextlib
import re
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Self

from pydantic import BaseModel, Field

from pixelhub.providers.aprs import open_public, read_lines
from pixelhub.providers.base import Provider, get_json
from pixelhub.providers.netguard import USER_AGENT, read_limited
from pixelhub.providers.push import PushProvider

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    import httpx

    from pixelhub.providers.push import PushSink

HOUR = timedelta(hours=1)
_LIMIT = 100
# MHz buckets as used by wspr.live. These are display names, not regulatory band edges.
_BANDS = {
    1: "160m",
    3: "80m",
    5: "60m",
    7: "40m",
    10: "30m",
    14: "20m",
    18: "17m",
    21: "15m",
    24: "12m",
    28: "10m",
    50: "6m",
    70: "4m",
    144: "2m",
    432: "70cm",
    1296: "23cm",
}
_CALL = re.compile(r"[A-Z0-9]{3,12}(?:/[A-Z0-9]{1,6})?")
_GRID = re.compile(r"[A-R]{2}[0-9]{2}(?:[A-X]{2})?")


def owner(value: str) -> str:
    """Empty enables offline simulation. A live login must be a single callsign."""
    clean = value.strip().upper()
    if clean and (
        not _CALL.fullmatch(clean)
        or not any(c.isdigit() for c in clean)
        or not any(c.isalpha() for c in clean)
    ):
        raise ValueError("Enter your own amateur callsign")
    return clean


@dataclass(frozen=True, slots=True)
class Spot:
    sender: str
    receiver: str
    frequency_hz: int
    at: datetime
    mode: str | None
    snr: int | None = None
    locator: str | None = None
    skimmer: bool = False

    @property
    def band(self) -> str | None:
        return _BANDS.get(self.frequency_hz // 1_000_000)


@dataclass(frozen=True, slots=True)
class Activity:
    spots: tuple[Spot, ...] = ()
    needs_call: bool = False


def _reports(spots: Iterable[Spot]) -> Activity:
    return Activity(
        tuple(
            sorted(
                set(spots), key=lambda s: (s.at, s.sender, s.receiver, s.frequency_hz), reverse=True
            )[:_LIMIT]
        )
    )


def _sample(now: datetime, call: str, mode: str, *, skimmer: bool = False) -> tuple[Spot, ...]:
    # Distinct, clearly marked simulation examples. No sample identity is sent upstream.
    data = (
        ("K1SIM", "FN42", 14074000, -12),
        ("F4SIM", "JN18", 7074000, 3),
        ("G8SIM", "IO91", 14074000, -6),
        ("VE3SIM", "FN03", 21074000, -14),
        ("EA7SIM", "IM76", 7074000, -3),
        ("JA1SIM", "PM95", 14074000, -18),
    )
    offsets = {"CW": -53000, "WSPR": 23000, "FT8": 0}
    return tuple(
        Spot(
            call or "M0SIM",
            rx,
            (7040100 if mode == "WSPR" and hz == 7074000 else hz + offsets[mode]),  # noqa: PLR2004
            now - timedelta(minutes=i * 6 + 1),
            mode,
            abs(snr) if skimmer else snr,
            None if skimmer else grid,
            skimmer,
        )
        for i, (rx, grid, hz, snr) in enumerate(data)
    )


def _report(
    sender: str, receiver: str, hz: int, ts: int, mode: str, *, snr: int | None, grid: str | None
) -> Spot | None:
    rx = receiver.upper()
    if not _CALL.fullmatch(rx) or hz <= 0 or ts <= 0:
        return None
    loc = (grid or "").upper()
    try:
        at = datetime.fromtimestamp(ts, UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return Spot(sender, rx, hz, at, mode, snr, loc if _GRID.fullmatch(loc) else None)


def parse_psk(payload: bytes, call: str) -> Activity:
    """Read only flat reception rows from bounded UTF-8 XML without a DTD."""
    text = payload.decode("utf-8-sig")
    if "<!" in text or "\0" in text:
        raise ValueError("Unexpected PSK Reporter XML declaration")
    try:
        root = ET.fromstring(text)  # noqa: S314 - bounded UTF-8, no declarations or entities
    except ET.ParseError as exc:
        raise ValueError("Invalid PSK Reporter response") from exc
    if root.tag != "receptionReports" or root.find(".//error") is not None:
        raise ValueError("PSK Reporter query failed")
    rows = []
    for row in root.iter("receptionReport"):
        if row.get("senderCallsign", "").upper() != call or row.get("mode", "FT8").upper() != "FT8":
            continue
        try:
            snr = row.get("sNR")
            value = _report(
                call,
                row.get("receiverCallsign", ""),
                int(row.get("frequency", "")),
                int(row.get("flowStartSeconds", "")),
                "FT8",
                snr=int(snr) if snr else None,
                grid=row.get("receiverLocator"),
            )
        except ValueError:
            continue
        if value:
            rows.append(value)
    return _reports(rows)


class _PolledReports(Provider[Activity]):
    refresh_interval = timedelta(minutes=10)
    stale_after = timedelta(minutes=25)
    backoff_base = timedelta(minutes=5)
    min_request_interval = timedelta(minutes=5)
    mode: str

    def __init__(self, call: str) -> None:
        self.call = owner(call)

    @property
    def params(self) -> tuple[str]:
        return (self.call,)

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Activity:
        return Activity(_sample(now, self.call, self.mode))


class PskReporter(_PolledReports):
    id = "psk-reporter"
    source = "PSK Reporter"
    mode = "FT8"

    async def fetch(self, client: httpx.AsyncClient) -> Activity:
        if not self.call:
            return Activity(needs_call=True)
        params = {
            "senderCallsign": self.call,
            "mode": "FT8",
            "flowStartSeconds": "-3600",
            "rptlimit": "100",
            "rronly": "1",
        }
        async with client.stream(
            "GET",
            "https://retrieve.pskreporter.info/query",
            params=params,
            headers={"User-Agent": USER_AGENT, "Accept": "application/xml"},
        ) as response:
            response.raise_for_status()
            payload = await read_limited(response, 256_000)
        return parse_psk(payload, self.call)


class _WsprRow(BaseModel):
    ts: int
    tx_sign: str
    rx_sign: str
    rx_loc: str | None = None
    frequency: int
    snr: int | None = None


class _WsprData(BaseModel):
    data: list[_WsprRow] = Field(max_length=_LIMIT)


class WsprLive(_PolledReports):
    id = "wspr-live"
    source = "WSPR Live"
    mode = "WSPR"

    async def fetch(self, client: httpx.AsyncClient) -> Activity:
        call = owner(self.call)
        if not call:
            return Activity(needs_call=True)
        bands = ",".join(str(k) for k in _BANDS)
        query = (
            # Fixed columns and integer bands. owner() permits ASCII letters, digits and /.
            "SELECT toUnixTimestamp(time) AS ts, tx_sign, rx_sign, rx_loc, frequency, snr "  # noqa: S608
            "FROM wspr.rx WHERE time >= now() - INTERVAL 1 HOUR "
            f"AND band IN ({bands}) AND tx_sign = '{call}' "
            "ORDER BY time DESC LIMIT 100 FORMAT JSON"
        )
        body = await get_json(
            client, "https://db1.wspr.live/", _WsprData, params={"query": query}, max_bytes=256_000
        )
        rows = []
        for r in body.data:
            if r.tx_sign.upper() == call:
                spot = _report(call, r.rx_sign, r.frequency, r.ts, "WSPR", snr=r.snr, grid=r.rx_loc)
                if spot:
                    rows.append(spot)
        return _reports(rows)


_SPOT = re.compile(
    r"^DX\s+de\s+([A-Z0-9/-]{2,20}?)(-#)?\s*:?\s+(\d{1,9}(?:\.\d{1,3})?)\s+([A-Z0-9/-]{2,20})\s+(.*?)\b([0-2]\d)([0-5]\d)Z\b",
    re.IGNORECASE,
)
_MODE = re.compile(r"\b(CW|FT8|FT4|RTTY|SSB|USB|LSB|FM|AM|PSK31|JT65|WSPR)\b")
_DB = re.compile(r"([+-]?\d{1,3})\s*DB\b")


def parse_spot(line: bytes, now: datetime) -> Spot | None:
    """DXSpider has time of day in UTC, so allow a report just before midnight."""
    match = _SPOT.match(line.decode("ascii", "replace").strip())
    if not match:
        return None
    receiver, mark, khz, sender, note, hour, minute = match.groups()
    if int(hour) >= 24 or float(khz) <= 0:  # noqa: PLR2004
        return None
    at = now.astimezone(UTC).replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
    if at > now:
        at -= timedelta(days=1)
    if now - at > HOUR:
        return None
    mode = _MODE.search(note.upper())
    strength = _DB.search(note.upper())
    return Spot(
        sender.upper(),
        receiver.upper(),
        round(float(khz) * 1000),
        at,
        mode[1] if mode else None,
        int(strength[1]) if strength else None,
        skimmer=bool(mark),
    )


def _utc() -> datetime:
    return datetime.now(UTC)


async def _login(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, call: str) -> None:
    """No arbitrary commands, passwords, spot posts or private messages."""
    async with asyncio.timeout(15):
        for _ in range(8):
            prompt = await reader.readuntil(b":")
            if re.search(rb"\b(login|call(?:sign)?)\s*:$", prompt, re.IGNORECASE):
                writer.write((owner(call) + "\r\n").encode("ascii"))
                await writer.drain()
                return
        raise ConnectionError("No callsign prompt from DXSpider")


class DXSpider(PushProvider[Activity]):
    """One shared end-user DXSpider session per callsign. Never connect to RBN relays."""

    id = "dx-spider"
    source = "DXSpider · G1FEF"
    refresh_interval = timedelta(minutes=1)
    stale_after = timedelta(minutes=5)
    backoff_base = timedelta(minutes=1)
    backoff_max = timedelta(minutes=15)

    def __init__(self, call: str, *, now: Callable[[], datetime] = _utc) -> None:
        self.call = owner(call)
        self._now = now

    @property
    def params(self) -> tuple[str]:
        return (self.call,)

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Activity:
        human = tuple(
            Spot(f"DX{i}SIM", s.receiver, s.frequency_hz, s.at, s.mode)
            for i, s in enumerate(_sample(now, self.call, "FT8"), 1)
        )
        return Activity(human + _sample(now, self.call, "CW", skimmer=True))

    async def listen(self, sink: PushSink[Activity]) -> None:
        if not self.call:
            sink.value(Activity(needs_call=True))
            await asyncio.Event().wait()
            return
        reader, writer = await open_public("dxc.hamserve.uk", 7300)
        try:
            await _login(reader, writer, self.call)
            await self._receive(reader, writer, sink)
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def _receive(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, sink: PushSink[Activity]
    ) -> None:
        enabled = False
        login_at = self._now()
        human: deque[Spot] = deque(maxlen=_LIMIT)
        measured: deque[Spot] = deque(maxlen=_LIMIT)
        last = None
        async for line in read_lines(reader, idle_timeout=180):
            now = self._now()
            if not enabled and (
                now - login_at > timedelta(seconds=30)
                or (
                    line
                    and re.search(
                        rb"password:|invalid call|denied|login failed", line, re.IGNORECASE
                    )
                )
            ):
                raise ConnectionError("DXSpider login not accepted")
            if line and not enabled:
                if not re.search(rb"welcome|hello |^DX de | de .*>", line, re.IGNORECASE):
                    continue
                writer.write(b"set/skimmer\r\n")
                await writer.drain()
                enabled = True
                sink.ok()
            spot = parse_spot(line, now) if line else None
            if spot and (not spot.skimmer or spot.sender == self.call):
                (measured if spot.skimmer else human).appendleft(spot)
            due = last is None and spot is not None
            if enabled and (due or (last and now - last >= timedelta(seconds=10))):
                sink.value(Activity(tuple(human) + tuple(measured)), now)
                last = now
