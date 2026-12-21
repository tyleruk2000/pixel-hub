"""Receiver observations, read-only DXSpider wire traffic and all display profiles."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.radio_activity import RadioActivityApp, RadioActivityConfig
from pixelhub.providers.radio_activity import DXSpider, PskReporter, WsprLive, parse_psk, parse_spot
from pixelhub.sdk import Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 18, 0, 1, tzinfo=UTC)
PREFS = Preferences(timezone=UTC)
CALL = "M0ABC"


def psk_row(call: str, receiver: str, mode: str = "FT8") -> str:
    return (
        f'<receptionReport senderCallsign="{call}" receiverCallsign="{receiver}" '
        f'frequency="14074000" mode="{mode}" flowStartSeconds="{int(NOW.timestamp())}" '
        'sNR="-11" receiverLocator="FN42hn" />'
    )


async def test_psk_has_one_hour_query_dedup_and_bounded_polling() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "retrieve.pskreporter.info"
        assert request.url.params["senderCallsign"] == CALL
        assert request.url.params["mode"] == "FT8"
        assert request.url.params["flowStartSeconds"] == "-3600"
        body = (
            2 * psk_row(CALL, "K1SIM") + psk_row("M0XYZ", "K2SIM") + psk_row(CALL, "K3SIM", "RTTY")
        )
        return httpx.Response(200, text="<receptionReports>" + body + "</receptionReports>")

    source = PskReporter(CALL)
    assert source.min_request_interval is not None
    assert source.min_request_interval >= timedelta(minutes=5)
    assert source.backoff_base >= timedelta(minutes=5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        data = await source.fetch(client)
    (spot,) = data.spots
    assert (spot.band, spot.snr, spot.receiver, spot.at) == ("20m", -11, "K1SIM", NOW)
    app = RadioActivityApp(RadioActivityConfig(callsign=CALL))
    tester = AppTester(app, NOW, PREFS, data={source.id: data})
    await tester.start()
    assert app.state()["bands"] == {"20m": 1}
    assert app.state()["spots"][0]["locator"] == "FN42HN"
    assert app.state()["measured"] is True


@pytest.mark.parametrize(
    "body",
    [
        b'<!DOCTYPE on [<!ENTITY x "text">]><receptionReports/>',
        b"<error/>",
        b"<receptionReports><error>wait</error></receptionReports>",
        b"x",
    ],
)
def test_error_or_unsafe_xml_is_never_a_quiet_band(body: bytes) -> None:
    with pytest.raises(ValueError, match="PSK Reporter"):
        parse_psk(body, CALL)


async def test_wspr_fixed_query_and_missing_strength() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        q = request.url.params["query"]
        assert request.method == "GET"
        assert request.url.host == "db1.wspr.live"
        assert "time >= now() - INTERVAL 1 HOUR" in q
        assert "band IN" in q
        assert "tx_sign = 'M0ABC'" in q
        assert "LIMIT 100 FORMAT JSON" in q
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "ts": int(NOW.timestamp()),
                        "tx_sign": CALL,
                        "rx_sign": "F1SIM",
                        "rx_loc": "JN18",
                        "frequency": "7040090",
                        "snr": None,
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        data = await WsprLive(CALL).fetch(client)
    (row,) = data.spots
    assert row.band == "40m"
    assert row.snr is None
    assert row.at == NOW


@pytest.mark.parametrize(
    "value", ["M0ABC' OR 1=1", "M0ABC\r\nDX A", "A", "123456", "USER", "M0ABC:123"]
)
def test_callsign_cannot_be_a_command(value: str) -> None:
    with pytest.raises(ValidationError):
        RadioActivityConfig(callsign=value)
    for source in (WsprLive, PskReporter, DXSpider):
        with pytest.raises(ValueError, match="callsign"):
            source(value)


@pytest.mark.parametrize("source", [PskReporter, WsprLive])
async def test_missing_owner_never_sends_http(source: Any) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("unexpected request"))
    ) as client:
        assert (await source("").fetch(client)).needs_call


def test_dx_spot_and_midnight_rollover() -> None:
    spot = parse_spot(b"DX de K1SIM-#: 14007.2 M0ABC CW 17 dB 26 WPM CQ 2359Z", NOW)
    assert spot
    assert spot.at == NOW - timedelta(minutes=2)
    assert (spot.frequency_hz, spot.band, spot.mode, spot.snr, spot.receiver, spot.skimmer) == (
        14007200,
        "20m",
        "CW",
        17,
        "K1SIM",
        True,
    )
    human = parse_spot(b"DX de G9SIM: 7074.0 EA1SIM Hello 0000Z JO01", NOW)
    assert human
    assert not human.skimmer
    assert human.mode is None
    assert human.snr is None
    for bad in [
        b"DX de XX: BAD",
        b"DX de K1ABC: 14300.0 W1ABC CW 2590Z",
        b"To ALL de K1ABC: 14077.0 W1ABC 0000Z",
    ]:
        assert parse_spot(bad, NOW) is None


async def test_cluster_single_login_subscription_and_teardown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(b"DXSpider\r\nlogin: ")
    reader.feed_data(b"Welcome\r\nDX de K1SIM-#: 14007.2 M0ABC CW 17 dB 26 WPM CQ 2359Z\r\n")
    reader.feed_eof()
    writer = MagicMock()
    writer.drain = AsyncMock()
    writer.wait_closed = AsyncMock()
    opener = AsyncMock(return_value=(reader, writer))
    monkeypatch.setattr("pixelhub.providers.radio_activity.open_public", opener)
    source = DXSpider(CALL, now=lambda: NOW)
    sink = MagicMock()
    with pytest.raises(ConnectionError):
        await source.listen(sink)
    opener.assert_awaited_once_with("dxc.hamserve.uk", 7300)
    assert b"".join(c.args[0] for c in writer.write.call_args_list) == b"M0ABC\r\nset/skimmer\r\n"
    assert any(c.args[0].spots for c in sink.value.call_args_list)
    writer.close.assert_called_once()
    writer.wait_closed.assert_awaited_once()


async def test_shared_cluster_has_independent_dx_and_rbn_filters() -> None:
    keys = []
    for source in ("dx", "rbn"):
        app = RadioActivityApp(
            RadioActivityConfig.model_validate({"source": source, "callsign": " m0abc "})
        )
        tester = AppTester(app, NOW, PREFS)
        await tester.start()
        (sub,) = tester.subscriptions.values()
        keys.append(sub.provider.key)
        sub.set(snapshot(sub.provider.simulated().sample(NOW), NOW, simulated=True))
        rows = app.state()["spots"]
        assert rows
        assert all(r["skimmer"] == (source == "rbn") for r in rows)
        if source == "rbn":
            assert all(r["sender"] == CALL for r in rows)
    assert keys[0] == keys[1]


@pytest.mark.parametrize("source", ["ft8", "wspr", "dx", "rbn"])
@pytest.mark.parametrize(
    ("w", "h", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_radio_views(
    source: str, w: int, h: int, profile: RenderProfile, tmp_path: Path
) -> None:
    app = RadioActivityApp(RadioActivityConfig.model_validate({"source": source, "callsign": CALL}))
    tester = AppTester(app, NOW, PREFS)
    await tester.start()
    (sub,) = tester.subscriptions.values()
    tester.render(w, h, profile=profile)
    sub.set(snapshot(sub.provider.simulated().sample(NOW), NOW, simulated=True))
    state = app.state()
    assert state["simulated"]
    assert state["bands"]
    json.dumps(state, allow_nan=False)
    image = tester.render(w, h, profile=profile).image
    if profile is RenderProfile.EINK:
        assert {c for _, c in image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
        assert app.next_change(tester.render_context(w, h, profile=profile)) == NOW + timedelta(
            minutes=1
        )
    assert_golden(image, f"radio_activity_{source}_{w}x{h}_{profile.value}", tmp_path)
    await tester.stop()
    assert sub.closed


async def test_missing_cluster_callsign_stays_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    opener = AsyncMock()
    monkeypatch.setattr("pixelhub.providers.radio_activity.open_public", opener)
    source = DXSpider("")
    sink = MagicMock()
    task = asyncio.create_task(source.listen(sink))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sink.value.call_args.args[0].needs_call
    opener.assert_not_called()


async def test_spots_expire_and_signal_cannot_be_reused_after_failed_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = RadioActivityApp(RadioActivityConfig(callsign=CALL))
    provider = PskReporter(CALL)
    tester = AppTester(
        app, NOW, PREFS, data={provider.id: provider.sample(NOW - timedelta(hours=2))}
    )
    await tester.start()
    assert app.state()["spots"] == []
    reader = asyncio.StreamReader()
    reader.feed_data(b"login: \r\nPassword: \r\n")
    reader.feed_eof()
    writer = MagicMock()
    writer.drain = AsyncMock()
    writer.wait_closed = AsyncMock()
    monkeypatch.setattr(
        "pixelhub.providers.radio_activity.open_public", AsyncMock(return_value=(reader, writer))
    )
    sink = MagicMock()
    with pytest.raises(ConnectionError, match="login"):
        await DXSpider(CALL).listen(sink)
    sink.value.assert_not_called()
    writer.write.assert_called_once_with(b"M0ABC\r\n")
    writer.close.assert_called_once()
