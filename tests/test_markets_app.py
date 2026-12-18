from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import httpx
import pytest
from pydantic import ValidationError

from pixelhub.apps.markets import MarketsApp, MarketsConfig
from pixelhub.providers.markets import AlphaVantage, CoinGecko, ExchangeState, Frankfurter
from pixelhub.sdk import Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester, snapshot
from tests.golden import assert_golden

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 18, 18, 40, tzinfo=UTC)
PREFS = Preferences(timezone=UTC)
KEY = "sample-only"
VIEWS = ("fx", "crypto", "stock", "index", "exchange")


@pytest.mark.asyncio
async def test_ecb_only_and_missing_references() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.frankfurter.dev"
        assert request.url.params["providers"] == "ecb"
        assert request.url.params["quotes"] == "EUR,USD"
        return httpx.Response(
            200,
            json=[
                {"date": "2026-12-18", "base": "GBP", "quote": "EUR", "rate": 1.1955},
                {"date": "2026-12-18", "base": "AUD", "quote": "USD", "rate": 1.2796},
            ],
        )

    provider = Frankfurter("GBP", ("EUR", "USD"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        board = await provider.fetch(client)
    assert board.rows[0].value == 1.1955
    assert board.rows[1].value is None


@pytest.mark.asyncio
async def test_coingecko_header_and_missing_quotes() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.coingecko.com"
        assert request.headers["x-cg-demo-api-key"] == KEY
        assert request.url.params["ids"] == "bitcoin,ethereum"
        assert request.url.params["vs_currencies"] == "gbp"
        assert request.url.params["include_24hr_change"] == "true"
        return httpx.Response(
            200,
            json={
                "bitcoin": {
                    "gbp": 65133.42,
                    "gbp_24h_change": -2.3,
                    "last_updated_at": int(NOW.timestamp()),
                }
            },
        )

    provider = CoinGecko(("bitcoin", "ethereum"), "GBP", KEY)
    assert KEY not in str(provider.key)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        board = await provider.fetch(client)
    assert board.rows[0].change_percent == -2.3
    assert board.rows[1].value is None


@pytest.mark.asyncio
@pytest.mark.parametrize("index", [False, True])
async def test_alpha_demo_shapes_and_no_key_in_logs(
    caplog: pytest.LogCaptureFixture, index: bool
) -> None:
    caplog.set_level(logging.DEBUG)

    def serve(request: httpx.Request) -> httpx.Response:
        assert request.url.params["apikey"] == KEY
        assert request.url.host == "www.alphavantage.co"
        if index:
            assert request.url.params["function"] == "INDEX_DATA"
            assert request.url.params["interval"] == "weekly"
            return httpx.Response(
                200,
                json={
                    "symbol": "DJI",
                    "interval": "weekly",
                    "data": [
                        {"date": "2026-12-17", "close": "48973.79"},
                        {"date": "2026-12-11", "close": "48993.88"},
                    ],
                },
            )
        assert request.url.params["function"] == "GLOBAL_QUOTE"
        return httpx.Response(
            200,
            json={
                "Global Quote": {
                    "01. symbol": "IBM",
                    "05. price": "276.5800",
                    "07. latest trading day": "2026-12-18",
                    "10. change percent": "2.1269%",
                }
            },
        )

    provider = AlphaVantage(
        "DJI" if index else "IBM", KEY, index=index, inner=httpx.MockTransport(serve)
    )
    async with httpx.AsyncClient() as client:
        board = await provider.fetch(client)
    assert board.rows[0].value == (48973.79 if index else 276.58)
    assert board.rows[0].change_percent == pytest.approx(
        (48973.79 / 48993.88 - 1) * 100 if index else 2.1269
    )
    assert KEY not in caplog.text + str(provider.key)


@pytest.mark.asyncio
async def test_exchange_multi_day_countdown_and_no_guessed_session() -> None:
    def serve(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"apikey {KEY}"
        assert request.url.params["code"] == "XNYS"
        return httpx.Response(
            200,
            json=[
                {
                    "code": "XNYS",
                    "is_market_open": False,
                    "time_to_open": "63:49:46",
                    "time_to_close": "00:00:00",
                }
            ],
        )

    provider = ExchangeState("XNYS", KEY)
    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as client:
        board = await provider.fetch(client)
    app = MarketsApp(MarketsConfig(view="exchange"))
    tester = AppTester(app, NOW, PREFS, data={provider.id: board}, secrets={"twelve_data_key": KEY})
    await tester.start()
    assert app.state()["remaining_seconds"] == 63 * 3600 + 49 * 60 + 46
    tester.subscriptions[provider.id].set(snapshot(board, NOW - timedelta(days=3)))
    assert app.state()["remaining_seconds"] is None
    assert app.state()["is_open"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"base_currency": "GB!"},
        {"coins": "coin?key=bad"},
        {"stock_symbol": "https://example.org"},
        {"exchange": "BAD"},
    ],
)
def test_config_rejects_invalid_symbols(bad: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        MarketsConfig.model_validate(bad)


@pytest.mark.asyncio
@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize(
    ("width", "height", "profile"),
    [
        (128, 64, RenderProfile.MATRIX),
        (64, 32, RenderProfile.MATRIX),
        (792, 272, RenderProfile.EINK),
        (272, 792, RenderProfile.EINK),
        (800, 480, RenderProfile.COLOUR),
        (240, 536, RenderProfile.COLOUR),
    ],
)
async def test_goldens(
    view: str, width: int, height: int, profile: RenderProfile, tmp_path: Path
) -> None:
    app = MarketsApp(MarketsConfig.model_validate({"view": view}))
    tester = AppTester(app, NOW, PREFS)
    await tester.start()
    (sub,) = tester.subscriptions.values()
    sub.set(snapshot(sub.provider.simulated().sample(NOW), NOW, simulated=True))
    assert app.state()["simulated"]
    canvas = tester.render(width, height, profile=profile)
    if profile is RenderProfile.EINK:
        assert {c for _, c in canvas.image.getcolors() or []} == {(0, 0, 0), (255, 255, 255)}
    assert_golden(canvas.image, f"markets_{view}_{width}x{height}_{profile.value}", tmp_path)
    await tester.stop()
    assert sub.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("view", ["crypto", "stock", "index", "exchange"])
async def test_missing_key_makes_no_live_request(view: str, tmp_path: Path) -> None:
    app = MarketsApp(MarketsConfig.model_validate({"view": view}))
    tester = AppTester(app, NOW, PREFS)
    await tester.start()
    (sub,) = tester.subscriptions.values()

    def fail(_request: httpx.Request) -> httpx.Response:
        pytest.fail("must not issue a request without a key")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        sub.set(await sub.provider.fetch(client))
    assert app.state()["needs_key"]
    assert not app.state()["quotes"]
    assert_golden(tester.render(128, 64).image, f"markets_{view}_no_key", tmp_path)


@pytest.mark.asyncio
async def test_delayed_prices_and_per_screen_state(tmp_path: Path) -> None:
    fx = MarketsApp(MarketsConfig(base_currency="usd", quotes="usd,eur,CAD,eur"))
    crypto = MarketsApp(MarketsConfig(view="crypto", base_currency="EUR", coins="bitcoin"))
    one = AppTester(fx, NOW, PREFS)
    two = AppTester(crypto, NOW, PREFS, secrets={"coingecko_demo_key": KEY})
    await one.start()
    await two.start()
    (sub,) = one.subscriptions.values()
    (other,) = two.subscriptions.values()
    assert sub.key.params == ("USD", "EUR", "CAD")
    assert other.key != sub.key
    assert KEY not in str(other.key)
    other.set(
        snapshot(other.provider.simulated().sample(NOW - timedelta(hours=2)), NOW, simulated=True)
    )
    assert crypto.state()["stale"]
    assert fx.state()["quotes"] == []
    assert_golden(two.render(128, 64).image, "markets_crypto_stale", tmp_path)
    assert_golden(one.render(128, 64).image, "markets_waiting", tmp_path)
    sub.set(ValueError("Unavailable"))
    assert_golden(one.render(128, 64).image, "markets_error", tmp_path)


@pytest.mark.asyncio
async def test_countdown_expiry_and_next_frame() -> None:
    app = MarketsApp(MarketsConfig(view="exchange"))
    tester = AppTester(app, NOW, PREFS, secrets={"twelve_data_key": KEY})
    await tester.start()
    (sub,) = tester.subscriptions.values()
    source = sub.provider.simulated().sample(NOW)
    sub.set(
        snapshot(source, NOW - timedelta(seconds=source.seconds), stale_after=timedelta(days=1))
    )
    assert app.state()["remaining_seconds"] is None
    assert app.state()["is_open"] is None
    assert app.next_change(
        tester.render_context(64, 32, NOW + timedelta(seconds=18))
    ) == NOW + timedelta(minutes=1)


@pytest.mark.asyncio
async def test_alpha_rejection_does_not_echo_key() -> None:
    def reject(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Information": "Key " + KEY + " is not valid"})

    provider = AlphaVantage("IBM", KEY, index=False, inner=httpx.MockTransport(reject))
    async with httpx.AsyncClient() as client:
        with pytest.raises(ValueError, match="Alpha Vantage") as err:
            await provider.fetch(client)
    assert KEY not in str(err.value)
