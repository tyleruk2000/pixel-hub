"""Guarded, read-only calendar subscriptions and a bounded RFC 5545 subset."""

from __future__ import annotations

import asyncio
import hashlib
import heapq
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from pixelhub.providers.base import Provider
from pixelhub.providers.netguard import (
    USER_AGENT,
    GuardedTransport,
    Resolver,
    read_limited,
    system_resolver,
)

_MAX_BYTES = 1 << 20
_MAX_EVENTS = 2048
_MAX_LINE = 16384
_DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_DAY = timedelta(days=1)
_DATE = re.compile(r"[0-9]{8}")
_DATETIME = re.compile(r"[0-9]{8}T[0-9]{6}Z?")
_UNFOLD = re.compile(rb"\r?\n[ \t]")
_ESCAPES = re.compile(r"\\([nN,;\\])")
_Fields = dict[str, list[tuple[dict[str, str], str]]]


@dataclass(frozen=True, slots=True)
class Occurrence:
    key: str
    title: str
    start: datetime
    end: datetime
    all_day: bool


@dataclass(frozen=True, slots=True)
class _Rule:
    frequency: str
    interval: int
    weekdays: tuple[int, ...]
    count: int | None
    until: datetime | None

    def includes(self, origin: date, day: date) -> bool:
        """Test the local date directly, independent of the age of the series."""
        delta = (day - origin).days
        if delta < 0:
            return False
        if self.frequency == "DAILY":
            index, skip = divmod(delta, self.interval)
        else:
            if day.weekday() not in self.weekdays:
                return False
            week, skip = divmod((delta + origin.weekday()) // 7, self.interval)
            index = week * len(self.weekdays) + self.weekdays.index(day.weekday())
            index -= sum(d < origin.weekday() for d in self.weekdays)
        return not skip and (self.count is None or index < self.count)


@dataclass(frozen=True, slots=True)
class _Event:
    token: str
    title: str
    start: datetime
    duration: timedelta
    all_day: bool
    rule: _Rule | None
    excluded: frozenset[datetime]


@dataclass(frozen=True, slots=True)
class CalendarFeed:
    events: tuple[_Event, ...] = ()
    skipped: int = 0
    configured: bool = True


def _stamp(text: str, params: dict[str, str], zone: tzinfo | None) -> datetime:
    """Floating times and dates use the display's local zone, including host local."""
    if not (_DATE.fullmatch(text) or _DATETIME.fullmatch(text)):
        raise ValueError("unsupported calendar date")
    stamp = datetime.fromisoformat(text)
    if stamp.year in {1, 9999}:
        raise ValueError("unsupported calendar year")
    if stamp.tzinfo is not None:
        return stamp
    if "TZID" in params and "T" in text:
        zone = ZoneInfo(params["TZID"])
    return stamp.replace(tzinfo=zone)


def _rule(raw: str, start: datetime) -> _Rule | None:
    if not raw:
        return None
    parts = dict(item.split("=", 1) for item in raw.upper().split(";"))
    freq = parts.pop("FREQ")
    interval = int(parts.pop("INTERVAL", "1"))
    count = int(parts.pop("COUNT")) if "COUNT" in parts else None
    until = (
        _stamp(parts.pop("UNTIL"), {}, start.tzinfo).astimezone(UTC) if "UNTIL" in parts else None
    )
    weekdays: tuple[int, ...] = (start.weekday(),)
    if freq == "WEEKLY":
        days = parts.pop("BYDAY", _DAYS[start.weekday()]).split(",")
        weekdays = tuple(sorted({_DAYS.index(day) for day in days}))
    if (
        parts
        or freq not in {"DAILY", "WEEKLY"}
        or interval <= 0
        or (count is not None and (count <= 0 or until is not None))
        or start.weekday() not in weekdays
    ):
        raise ValueError("unsupported recurrence")
    return _Rule(freq, interval, weekdays, count, until)


def _text(fields: _Fields, name: str) -> str:
    return fields[name][0][1] if name in fields else ""


def _event(fields: _Fields, zone: tzinfo | None) -> _Event:
    params, raw = fields["DTSTART"][0]
    start = _stamp(raw, params, zone)
    all_day = bool(_DATE.fullmatch(raw))
    duration = _DAY if all_day else timedelta()
    if "DTEND" in fields:
        params, raw = fields["DTEND"][0]
        end = _stamp(raw, params, zone)
        duration = end - start
        if duration <= timedelta():
            raise ValueError("invalid end")
    elif "DURATION" in fields:
        raise ValueError("unsupported duration")
    if "RDATE" in fields or len(fields.get("RRULE", ())) > 1:
        raise ValueError("unsupported recurrence")
    rule = _rule(_text(fields, "RRULE"), start)
    if rule and duration > 31 * _DAY:
        raise ValueError("long recurrence")
    excluded = frozenset(
        _stamp(at, args, start.tzinfo).astimezone(UTC)
        for args, dates in fields.get("EXDATE", [])
        for at in dates.split(",")
    )
    title = _ESCAPES.sub(lambda m: " " if m[1].lower() == "n" else m[1], _text(fields, "SUMMARY"))
    title = " ".join(title.split())[:120] or "--"
    if _text(fields, "CLASS").upper() not in ("", "PUBLIC"):
        title = "Busy"
    uid = _text(fields, "UID") or f"{title} {start.isoformat()}"
    token = hashlib.sha256(uid.encode()).hexdigest()[:24]
    return _Event(token, title, start, duration, all_day, rule, excluded)


def _blocks(payload: bytes) -> Iterator[_Fields]:
    text = _UNFOLD.sub(b"", payload).decode("utf-8-sig").strip()
    if not text.upper().startswith("BEGIN:VCALENDAR") or not text.upper().endswith("END:VCALENDAR"):
        raise ValueError("invalid calendar")
    fields: _Fields | None = None
    stack: list[str] = []
    for line in text.splitlines():
        if len(line) > _MAX_LINE:
            raise ValueError("calendar line too large")
        left, _, value = line.partition(":")
        key, *options = left.split(";")
        key = key.upper()
        if key == "BEGIN":
            stack.append(value.upper())
            if stack == ["VCALENDAR", "VEVENT"]:
                fields = {}
        elif key == "END":
            if not stack or stack.pop() != value.upper():
                raise ValueError("invalid calendar structure")
            if fields is not None and stack == ["VCALENDAR"]:
                yield fields
                fields = None
        elif fields is not None and stack == ["VCALENDAR", "VEVENT"]:
            args = {
                item.partition("=")[0].upper(): item.partition("=")[2].strip('"')
                for item in options
            }
            fields.setdefault(key, []).append((args, value))
    if stack:
        raise ValueError("incomplete calendar")


def parse_calendar(payload: bytes, zone: tzinfo | None) -> CalendarFeed:
    if len(payload) > _MAX_BYTES:
        raise ValueError("calendar too large")
    events: list[_Event] = []
    skipped = 0
    overrides: dict[str, set[datetime]] = {}
    for index, fields in enumerate(_blocks(payload)):
        if index >= _MAX_EVENTS:
            raise ValueError("too many calendar events")
        try:
            if "RECURRENCE-ID" in fields:
                args, original = fields["RECURRENCE-ID"][0]
                token = hashlib.sha256(_text(fields, "UID").encode()).hexdigest()[:24]
                overrides.setdefault(token, set()).add(_stamp(original, args, zone).astimezone(UTC))
            if _text(fields, "STATUS").upper() != "CANCELLED":
                events.append(_event(fields, zone))
        except (ValueError, KeyError, OverflowError, ZoneInfoNotFoundError):
            skipped += 1
    if overrides:
        events = [
            replace(e, excluded=e.excluded.union(overrides.get(e.token, ()))) if e.rule else e
            for e in events
        ]
    return CalendarFeed(tuple(events), skipped)


def _dates(event: _Event, now: datetime, limit: datetime) -> Iterator[datetime]:
    if not event.rule:
        yield event.start
        return
    zone = event.start.tzinfo
    first = (now.astimezone(zone) - event.duration).date()
    last = limit.astimezone(zone).date()
    for offset in range((last - first).days + 1):
        day = first + offset * _DAY
        if not event.rule.includes(event.start.date(), day):
            continue
        candidate = datetime.combine(day, event.start.timetz())
        utc = candidate.astimezone(UTC)
        if event.rule.until is not None and utc > event.rule.until:
            break
        # A spring-forward gap has no corresponding local wall time.
        if utc.astimezone(zone).replace(tzinfo=None) == candidate.replace(tzinfo=None):
            yield candidate


def _instances(feed: CalendarFeed, now: datetime, limit: datetime) -> Iterator[Occurrence]:
    for event in feed.events:
        for stamp in _dates(event, now, limit):
            start = stamp.astimezone(UTC)
            end = (stamp + event.duration).astimezone(UTC)
            if start >= limit or start in event.excluded or (end <= now and start < now):
                continue
            key = f"{event.token}-{int(start.timestamp())}"
            yield Occurrence(key, event.title, start, end, event.all_day)


def upcoming(feed: CalendarFeed, now: datetime, *, days: int = 7) -> list[Occurrence]:
    """The next 24 items, including in-progress events. All instants in UTC."""
    now = now.astimezone(UTC).replace(second=0, microsecond=0)
    limit = now + max(1, min(days, 31)) * _DAY
    return heapq.nsmallest(24, _instances(feed, now, limit), key=lambda item: item.start)


class _Sample:
    def sample(self, now: datetime) -> CalendarFeed:
        start = now.astimezone(UTC).replace(second=0, microsecond=0)
        examples = (
            (5, "Design review"),
            (80, "Studio visit"),
            (240, "Lunch outside"),
            (345, "Planning"),
            (1500, "Team check-in"),
        )
        return CalendarFeed(
            tuple(
                _Event(
                    str(offset),
                    title,
                    start + timedelta(minutes=offset),
                    timedelta(minutes=30),
                    all_day=False,
                    rule=None,
                    excluded=frozenset(),
                )
                for offset, title in examples
            )
        )


class CalendarSource(Provider[CalendarFeed]):
    id = "icalendar"
    source = "iCalendar"
    refresh_interval = timedelta(minutes=10)
    stale_after = timedelta(minutes=30)
    backoff_base = timedelta(minutes=10)

    def __init__(
        self,
        url: str | None,
        zone: tzinfo | None,
        *,
        resolver: Resolver = system_resolver,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = url
        self._zone = zone
        self._resolver = resolver
        self._inner = inner

    @property
    def params(self) -> tuple[str, str]:
        token = hashlib.sha256(self._url.encode()).hexdigest()[:24] if self._url else "unset"
        return token, str(self._zone)

    async def fetch(self, client: httpx.AsyncClient) -> CalendarFeed:
        del client
        if not self._url:
            return CalendarFeed(configured=False)
        try:
            body = await self._read(self._url)
            return await asyncio.to_thread(parse_calendar, body, self._zone)
        except Exception:  # noqa: BLE001 - never expose a feed URL, body, host or access token
            raise ValueError("Cannot read calendar. Check the HTTPS subscription link.") from None

    async def _read(self, link: str) -> bytes:
        url = httpx.URL(link)
        if url.scheme != "https" or not url.host or url.userinfo or url.fragment:
            raise ValueError("invalid calendar link")
        # Use the guarded transport directly. AsyncClient logs request URLs at
        # INFO and would expose the secret to anyone with access to those logs.
        request = httpx.Request(
            "GET", url, headers={"Accept": "text/calendar", "User-Agent": USER_AGENT}
        )
        async with GuardedTransport(resolver=self._resolver, inner=self._inner) as transport:
            response = await transport.handle_async_request(request)
            try:
                if response.status_code != httpx.codes.OK:
                    raise ValueError("calendar unavailable")
                return await read_limited(response, _MAX_BYTES)
            finally:
                await response.aclose()

    def simulated(self) -> _Sample:
        return _Sample()
