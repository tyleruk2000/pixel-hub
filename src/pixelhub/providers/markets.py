"""Independent, quota-aware feeds for the Markets app. See docs/markets.md."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Self

import httpx
from pydantic import BaseModel, Field, FiniteFloat, RootModel, StrictBool

from pixelhub.providers.base import Provider, get_json
from pixelhub.providers.netguard import USER_AGENT, read_limited


@dataclass(frozen=True, slots=True)
class Quote:
    symbol: str
    value: float | None = None
    as_of: date | datetime | None = None
    change_percent: float | None = None


@dataclass(frozen=True, slots=True)
class Board:
    rows: tuple[Quote, ...] = ()
    is_open: bool | None = None
    seconds: int | None = None
    needs_key: bool = False


def _fingerprint(key: str | None) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:20] if key else "unset"


class _Rate(BaseModel):
    base: str
    quote: str
    date: date
    rate: FiniteFloat | None


class _Rates(RootModel[list[_Rate]]):
    pass


class Frankfurter(Provider[Board]):
    id = "frankfurter"
    source = "ECB via Frankfurter"
    refresh_interval = timedelta(hours=6)
    stale_after = timedelta(hours=12)
    backoff_base = timedelta(minutes=5)
    min_request_interval = timedelta(seconds=2)

    def __init__(self, base: str, quotes: tuple[str, ...]) -> None:
        self.base = base
        self.quotes = quotes

    @property
    def params(self) -> tuple[str, ...]:
        return self.base, *self.quotes

    async def fetch(self, client: httpx.AsyncClient) -> Board:
        payload = await get_json(
            client,
            "https://api.frankfurter.dev/v2/rates",
            _Rates,
            params={
                "providers": "ecb",
                "base": self.base,
                "quotes": ",".join(self.quotes),
            },
        )
        rates = {
            r.quote: Quote(r.quote, r.rate, r.date) for r in payload.root if r.base == self.base
        }
        return Board(tuple(rates.get(q, Quote(q)) for q in self.quotes))

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Board:
        return Board(
            tuple(
                Quote(q, 1.19 + i * 0.09, now.astimezone(UTC).date())
                for i, q in enumerate(self.quotes)
            )
        )


class _Prices(RootModel[dict[str, dict[str, FiniteFloat | None]]]):
    pass


class CoinGecko(Provider[Board]):
    id = "coingecko"
    source = "Powered by CoinGecko"
    refresh_interval = timedelta(minutes=10)
    stale_after = timedelta(minutes=30)
    min_request_interval = timedelta(seconds=2)
    backoff_base = timedelta(minutes=10)

    def __init__(self, coins: tuple[str, ...], currency: str, key: str | None) -> None:
        self.coins = coins
        self.currency = currency.lower()
        self._key = key

    @property
    def params(self) -> tuple[str, ...]:
        return _fingerprint(self._key), self.currency, *self.coins

    async def fetch(self, client: httpx.AsyncClient) -> Board:
        if not self._key:
            return Board(needs_key=True)
        data = await get_json(
            client,
            "https://api.coingecko.com/api/v3/simple/price",
            _Prices,
            params={
                "ids": ",".join(self.coins),
                "vs_currencies": self.currency,
                "include_24hr_change": "true",
                "include_last_updated_at": "true",
            },
            headers={"x-cg-demo-api-key": self._key},
        )
        rows = []
        for coin in self.coins:
            values = data.root.get(coin, {})
            stamp = values.get("last_updated_at")
            at = datetime.fromtimestamp(stamp, UTC) if stamp else None
            rows.append(
                Quote(
                    coin, values.get(self.currency), at, values.get(self.currency + "_24h_change")
                )
            )
        return Board(tuple(rows))

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Board:
        return Board(
            tuple(
                Quote(c, 68230.5 / (i + 1) ** 4, now, (-1) ** i * (1.26 + i))
                for i, c in enumerate(self.coins)
            )
        )


class _Point(BaseModel):
    date: date
    close: FiniteFloat | None


class _Index(BaseModel):
    symbol: str
    interval: str
    data: list[_Point]


class _Stock(BaseModel):
    symbol: str = Field(alias="01. symbol")
    price: FiniteFloat | None = Field(alias="05. price")
    day: date = Field(alias="07. latest trading day")
    percent: str | None = Field(default=None, alias="10. change percent")


class _Global(BaseModel):
    quote: _Stock = Field(alias="Global Quote")


def _index(payload: bytes, symbol: str) -> Quote:
    data = _Index.model_validate_json(payload)
    if data.symbol != symbol or data.interval != "weekly" or not data.data:
        raise ValueError("Unexpected index")
    latest = data.data[0]
    previous = data.data[1].close if len(data.data) > 1 else None
    change = (latest.close / previous - 1) * 100 if previous and latest.close is not None else None
    return Quote(symbol, latest.close, latest.date, change)


def _stock(payload: bytes, symbol: str) -> Quote:
    quote = _Global.model_validate_json(payload).quote
    if quote.symbol != symbol:
        raise ValueError("Unexpected symbol")
    pct = quote.percent or ""
    change = float(pct[:-1]) if re.fullmatch(r"[-+]?[0-9]+(?:\.[0-9]+)?%", pct) else None
    return Quote(symbol, quote.price, quote.day, change)


class AlphaVantage(Provider[Board]):
    id = "alpha-vantage"
    source = "Alpha Vantage"
    refresh_interval = timedelta(hours=6)
    stale_after = timedelta(hours=12)
    min_request_interval = timedelta(seconds=15)
    backoff_base = timedelta(hours=6)
    backoff_max = timedelta(hours=12)

    def __init__(
        self,
        symbol: str,
        key: str | None,
        *,
        index: bool,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.symbol = symbol
        self._key = key
        self.index = index
        self._inner = inner

    @property
    def params(self) -> tuple[str, str, bool]:
        return _fingerprint(self._key), self.symbol, self.index

    async def fetch(self, client: httpx.AsyncClient) -> Board:
        del client
        if not self._key:
            return Board(needs_key=True)
        params = {
            "symbol": self.symbol,
            "apikey": self._key,
            "function": "INDEX_DATA" if self.index else "GLOBAL_QUOTE",
        }
        if self.index:
            params["interval"] = "weekly"
        # The API only accepts keys in URLs. Use the transport directly so
        # httpx's request log cannot include the credential. Never redirect.
        request = httpx.Request(
            "GET",
            "https://www.alphavantage.co/query",
            params=params,
            headers={"User-Agent": USER_AGENT},
        )
        try:
            async with self._inner or httpx.AsyncHTTPTransport() as transport:
                response = await transport.handle_async_request(request)
                try:
                    if response.status_code != httpx.codes.OK:
                        raise ValueError("Market request failed")
                    payload = await read_limited(response, 4 * 1024 * 1024)
                finally:
                    await response.aclose()
            quote = (_index if self.index else _stock)(payload, self.symbol)
        except Exception:  # noqa: BLE001 - never log a request URL or API response with a key
            raise ValueError("Check the symbol, Alpha Vantage key, quota and plan") from None
        return Board((quote,))

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Board:
        return Board(
            (
                Quote(
                    self.symbol,
                    48973.79 if self.index else 276.58,
                    now.astimezone(UTC).date(),
                    -0.04 if self.index else 2.13,
                ),
            )
        )


class _Exchange(BaseModel):
    code: str
    is_market_open: StrictBool
    time_to_open: str | None = None
    time_to_close: str | None = None


class _Exchanges(RootModel[list[_Exchange]]):
    pass


class ExchangeState(Provider[Board]):
    id = "twelve-data"
    source = "Twelve Data"
    refresh_interval = timedelta(minutes=5)
    stale_after = timedelta(minutes=10)
    min_request_interval = timedelta(seconds=8)
    backoff_base = timedelta(minutes=5)

    def __init__(self, code: str, key: str | None) -> None:
        self.code = code
        self._key = key

    @property
    def params(self) -> tuple[str, str]:
        return _fingerprint(self._key), self.code

    async def fetch(self, client: httpx.AsyncClient) -> Board:
        if not self._key:
            return Board(needs_key=True)
        data = await get_json(
            client,
            "https://api.twelvedata.com/market_state",
            _Exchanges,
            params={"code": self.code},
            headers={"Authorization": f"apikey {self._key}"},
        )
        for state in data.root:
            if state.code != self.code:
                continue
            clock = state.time_to_close if state.is_market_open else state.time_to_open
            seconds = None
            if clock and re.fullmatch(r"[0-9]{1,4}:[0-5][0-9]:[0-5][0-9]", clock):
                h, m, s = map(int, clock.split(":"))
                seconds = h * 3600 + m * 60 + s
            return Board(is_open=state.is_market_open, seconds=seconds)
        raise ValueError("Unknown exchange code")

    def simulated(self) -> Self:
        return self

    def sample(self, now: datetime) -> Board:
        del now
        return Board(is_open=True, seconds=8530)
