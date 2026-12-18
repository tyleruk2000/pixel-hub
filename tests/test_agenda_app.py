from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.agenda import AgendaApp, AgendaConfig
from pixelhub.providers.icalendar import CalendarSource, parse_calendar, upcoming
from pixelhub.sdk import AppEvent, Preferences, RenderProfile, UpdateContext
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

LONDON = ZoneInfo("Europe/London")
NOW = datetime(2026, 3, 27, 8, 55, tzinfo=UTC)
PREFS = Preferences(timezone=LONDON)
URL = "https://calendar.example.org/secret.ics?access=not-public"
ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:hidden@example.org
DTSTART;TZID=Europe/London:20260327T090000
DTEND;TZID=Europe/London:20260327T093000
SUMMARY:Annual me
 eting\\, London
RRULE:FREQ=DAILY;COUNT=5
EXDATE;TZID=Europe/London:20260328T090000,20260330T090000
BEGIN:VALARM
SUMMARY:Not the event title
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART;VALUE=DATE:20260329
DTEND;VALUE=DATE:20260330
CLASS:PRIVATE
SUMMARY:Never reveal
END:VEVENT
END:VCALENDAR
"""


def _single(lines: str) -> bytes:
    return (
        f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:one\r\n{lines}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    ).encode()


def test_folded_text_exceptions_dst_and_private_all_day() -> None:
    feed = parse_calendar(ICS, LONDON)
    items = upcoming(feed, NOW)
    assert [event.start for event in items] == [
        datetime(2026, 3, 27, 9, tzinfo=UTC),
        datetime(2026, 3, 29, tzinfo=UTC),
        datetime(2026, 3, 29, 8, tzinfo=UTC),
        datetime(2026, 3, 31, 8, tzinfo=UTC),
    ]
    assert items[0].title == "Annual meeting, London"
    assert items[1].title == "Busy"
    assert items[1].all_day
    assert items[1].end - items[1].start == timedelta(hours=23)
    assert upcoming(feed, datetime(2026, 3, 27, 9, 30, tzinfo=UTC))[0].all_day
    assert "Never reveal" not in repr(feed)


def test_weekly_count_interval_old_start_floating_and_until() -> None:
    feed = parse_calendar(
        _single("DTSTART:20260323T090000\nRRULE:FREQ=WEEKLY;BYDAY=MO,FR;COUNT=3"), LONDON
    )
    items = upcoming(feed, NOW)
    assert [i.start.day for i in items] == [27, 30]
    assert items[-1].start.hour == 8
    old = parse_calendar(
        _single("DTSTART:19800502T090000Z\nRRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=FR"), LONDON
    )
    assert len(upcoming(old, NOW, days=15)) >= 1
    limited = parse_calendar(
        _single("DTSTART:20260327T090000Z\nRRULE:FREQ=DAILY;UNTIL=20260328T090000Z"), LONDON
    )
    assert [i.start.day for i in upcoming(limited, NOW)] == [27, 28]


def test_partial_or_malformed_and_cancelled_calendars() -> None:
    with pytest.raises(ValueError, match="calendar"):
        parse_calendar(b"<html>login</html>", LONDON)
    with pytest.raises(ValueError, match="calendar"):
        parse_calendar(ICS[:-20], LONDON)
    partial = parse_calendar(_single("DTSTART:20260327T090000Z\nRRULE:FREQ=HOURLY"), LONDON)
    assert partial.skipped == 1
    assert not upcoming(partial, NOW)
    assert not upcoming(
        parse_calendar(_single("DTSTART:20260327T090000Z\nSTATUS:CANCELLED"), LONDON), NOW
    )


@pytest.mark.asyncio
async def test_guarded_transport_and_secret_handling(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    requests: list[httpx.Request] = []

    async def resolver(host: str, port: int) -> list[str]:
        assert host == "calendar.example.org"
        assert port == 443
        return ["93.184.216.34"]

    def serve(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200, content=ICS, headers={"Content-Type": "text/calendar; charset=utf-8"}
        )

    provider = CalendarSource(URL, LONDON, resolver=resolver, inner=httpx.MockTransport(serve))
    assert CalendarSource(URL + "other", LONDON).key != provider.key
    assert provider.refresh_interval >= timedelta(minutes=5)
    async with httpx.AsyncClient() as client:
        value = await provider.fetch(client)
    assert len(upcoming(value, NOW)) == 4
    assert len(requests) == 1
    assert requests[0].url.host == "93.184.216.34"
    assert requests[0].headers["Host"] == "calendar.example.org"
    assert "not-public" not in caplog.text + str(provider.key) + repr(provider)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://calendar.example.org/not-public",
        "https://127.0.0.1/not-public",
        "https://user:not-public@example.org/",
    ],
)
async def test_disallowed_url_does_not_leak(url: str) -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="calendar") as err:
            await CalendarSource(url, LONDON).fetch(client)
    assert "not-public" not in str(err.value)
    with pytest.raises(ValidationError):
        AgendaConfig(credential=url)


@pytest.mark.asyncio
@pytest.mark.parametrize("privacy", [True, False])
async def test_privacy_state_and_events(privacy: bool) -> None:
    app = AgendaApp(AgendaConfig(privacy=privacy, notify_minutes=10))
    tester = AppTester(
        app,
        NOW,
        PREFS,
        data={CalendarSource.id: parse_calendar(ICS, LONDON)},
        secrets={"agenda_url": URL},
    )
    events: list[AppEvent] = []
    await app.start(replace(tester.context(), _emit_event=events.append, app_id="agenda"))
    ctx = UpdateContext(NOW, lambda: None, PREFS)
    await app.update(ctx)
    await app.update(ctx)
    assert len(events) == 1
    assert events[0].kind == "agenda.starting_soon"
    output = str(app.state()) + str(events)
    assert ("Annual meeting" in output) == (not privacy)
    assert all(text not in output for text in ["Never reveal", "not-public", "hidden@example"])
    tester.subscriptions[CalendarSource.id].set(
        snapshot(parse_calendar(ICS, LONDON), NOW, simulated=True)
    )
    await app.update(ctx)
    assert len(events) == 1
    assert app.next_change(tester.render_context(128, 64)) == NOW + timedelta(minutes=1)
    await tester.stop()
    assert tester.subscriptions[CalendarSource.id].closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (64, 64, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_golden(width: int, height: int, profile: RenderProfile, tmp_path: Path) -> None:
    app = AgendaApp(AgendaConfig(privacy=False))
    feed = CalendarSource(None, LONDON).simulated().sample(NOW)
    tester = AppTester(
        app, NOW, PREFS, data={CalendarSource.id: snapshot(feed, NOW, simulated=True)}
    )
    await tester.start()
    assert app.state()["simulated"]
    canvas = tester.render(width, height, profile=profile)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"agenda_{width}x{height}_{profile.value}", tmp_path)


def test_cancelled_and_rescheduled_exceptions() -> None:
    payload = b"""BEGIN:VCALENDAR
BEGIN:VEVENT
UID:recurring
DTSTART:20260327T100000Z
SUMMARY:Clock
RRULE:FREQ=DAILY;COUNT=3
END:VEVENT
BEGIN:VEVENT
UID:recurring
RECURRENCE-ID:20260328T100000Z
STATUS:CANCELLED
END:VEVENT
BEGIN:VEVENT
UID:recurring
RECURRENCE-ID:20260329T100000Z
DTSTART:20260329T140000Z
SUMMARY:New time
END:VEVENT
END:VCALENDAR"""
    events = upcoming(parse_calendar(payload, LONDON), NOW)
    assert [e.title for e in events] == ["Clock", "New time"]
    assert [e.start.hour for e in events] == [10, 14]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(302, headers={"location": "https://calendar.example.org/not-public"}),
        httpx.Response(200, content=b"x" * (1024 * 1024 + 1)),
        httpx.Response(200, content=b"<html>not-public</html>"),
    ],
)
async def test_calendar_redirect_body_size_and_invalid_data(response: httpx.Response) -> None:
    async def resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    requests = []

    def serve(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return response

    source = CalendarSource(URL, LONDON, resolver=resolver, inner=httpx.MockTransport(serve))
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="calendar") as err:
            await source.fetch(client)
    assert len(requests) == 1
    assert "not-public" not in str(err.value)


@pytest.mark.asyncio
async def test_private_titles_never_render(tmp_path: Path) -> None:
    tester = AppTester(
        AgendaApp(AgendaConfig()),
        NOW,
        PREFS,
        data={CalendarSource.id: parse_calendar(ICS, LONDON)},
        secrets={"agenda_url": URL},
    )
    await tester.start()
    private = tester.render(128, 64).image
    assert_golden(private, "agenda_private", tmp_path)
    sub = tester.subscriptions[CalendarSource.id]
    sub.set(parse_calendar(ICS.replace(b"Annual", b"Other"), LONDON))
    assert tester.render(128, 64).image.tobytes() == private.tobytes()
    sub.set(parse_calendar(b"BEGIN:VCALENDAR\nEND:VCALENDAR", LONDON))
    assert_golden(tester.render(128, 64).image, "agenda_empty", tmp_path)
    sub.set(parse_calendar(_single("DTSTART:20210601T000000Z\nRRULE:FREQ=MONTHLY"), LONDON))
    assert_golden(tester.render(128, 64).image, "agenda_partial", tmp_path)
    sub.set(ValueError("Calendar unavailable"))
    assert_golden(tester.render(128, 64).image, "agenda_failed", tmp_path)
    sub.set(None)
    assert_golden(tester.render(128, 64).image, "agenda_waiting", tmp_path)
    await tester.stop()
    assert_golden(tester.render(128, 64).image, "agenda_unconfigured", tmp_path)
