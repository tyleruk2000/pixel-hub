"""One selected market feed per display, with independent credentials and quotas."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pixelhub.apps.markets.render import Display, draw_board
from pixelhub.providers.base import Provider
from pixelhub.providers.markets import AlphaVantage, Board, CoinGecko, ExchangeState, Frankfurter
from pixelhub.providers.snapshot import Snapshot
from pixelhub.sdk import (
    AppCategory,
    AppContext,
    AppManifest,
    AppPlugin,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    RenderContext,
    RenderProfile,
    UpdateContext,
)
from pixelhub.sdk.page import next_minute

_CREDENTIALS = {
    "crypto": "coingecko_demo_key",
    "stock": "alpha_vantage_key",
    "index": "alpha_vantage_key",
    "exchange": "twelve_data_key",
}
_SOURCE = {
    "fx": Frankfurter.source,
    "crypto": CoinGecko.source,
    "stock": AlphaVantage.source,
    "index": AlphaVantage.source,
    "exchange": ExchangeState.source,
}


class MarketsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    view: Literal["fx", "crypto", "stock", "index", "exchange"] = Field(
        default="fx",
        description="Only FX is keyless. Indices may require a paid plan.",
    )
    base_currency: str = Field(
        default="GBP",
        pattern="^[A-Z]{3}$",
        description="FX base and cryptocurrency pricing currency.",
    )
    quotes: str = Field(
        default="EUR,USD,JPY",
        max_length=24,
        description="One to four FX currency codes, comma-separated.",
    )
    coins: str = Field(
        default="bitcoin,ethereum",
        max_length=100,
        description="One or two CoinGecko IDs, comma-separated. Requires coingecko_demo_key.",
    )
    stock_symbol: str = Field(
        default="IBM",
        pattern=r"^[A-Z0-9][A-Z0-9.-]{0,14}$",
        description="End-of-day quote. Requires alpha_vantage_key.",
    )
    index_symbol: str = Field(
        default="DJI",
        pattern=r"^[A-Z0-9]{2,10}$",
        description="Weekly close. Requires alpha_vantage_key with index access.",
    )
    exchange: str = Field(
        default="XNYS",
        pattern=r"^[A-Z0-9]{4}$",
        description="Four-character exchange code. Requires twelve_data_key.",
    )

    @field_validator("base_currency", "stock_symbol", "index_symbol", "exchange", mode="before")
    @classmethod
    def uppercase(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("quotes")
    @classmethod
    def currency_codes(cls, value: str) -> str:
        codes = tuple(dict.fromkeys(q.strip().upper() for q in value.split(",")))
        if len(codes) > 4 or not all(re.fullmatch("[A-Z]{3}", q) for q in codes):  # noqa: PLR2004
            raise ValueError("Give one to four three-letter currency codes")
        return ",".join(codes)

    @field_validator("coins")
    @classmethod
    def coin_ids(cls, value: str) -> str:
        ids = tuple(dict.fromkeys(c.strip().lower() for c in value.split(",")))
        if len(ids) > 2 or not all(re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,47}", c) for c in ids):  # noqa: PLR2004
            raise ValueError("Give one or two CoinGecko IDs")
        return ",".join(ids)

    @model_validator(mode="after")
    def currencies_differ(self) -> Self:
        if self.view == "fx" and self.quotes == self.base_currency:
            raise ValueError("Include at least one currency other than the base")
        return self

    def provider(self, key: str | None) -> Provider[Board]:
        if self.view == "fx":
            return Frankfurter(
                self.base_currency,
                tuple(q for q in self.quotes.split(",") if q != self.base_currency),
            )
        if self.view == "crypto":
            return CoinGecko(tuple(self.coins.split(",")), self.base_currency, key)
        if self.view == "exchange":
            return ExchangeState(self.exchange, key)
        index = self.view == "index"
        return AlphaVantage(self.index_symbol if index else self.stock_symbol, key, index=index)


def _session(snap: Snapshot[Board] | None, now: datetime) -> tuple[bool | None, int | None]:
    if not snap or snap.is_stale(now) or snap.value.seconds is None:
        return None, None
    remaining = snap.value.seconds - int(snap.age(now).total_seconds())
    return (snap.value.is_open, remaining) if remaining > 0 else (None, None)


class MarketsApp(AppPlugin[MarketsConfig]):
    manifest = AppManifest(
        id="markets",
        name="Markets",
        version="1.0.0",
        author="PixelHub",
        category=AppCategory.OTHER,
        description=(
            "ECB rates, delayed crypto, end-of-day stocks, weekly indices and estimated "
            "exchange times. Keys required except FX. Some indices require paid access."
        ),
        icon_art=("......#", "....##.", "...#...", ".#.#...", "#.#....", ".......", "#######"),
        min_width=64,
        min_height=32,
        frame_interval=60.0,
        refresh_interval=60.0,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        suits=("led_matrix", "browser", "eink", "lcd", "oled", "amoled"),
        required_providers=(Frankfurter.id, CoinGecko.id, AlphaVantage.id, ExchangeState.id),
        attribution="ECB via Frankfurter. Crypto powered by CoinGecko. Alpha Vantage. Twelve Data.",
        attribution_url="https://www.coingecko.com/en/api",
    )
    Config = MarketsConfig

    def __init__(self, config: MarketsConfig) -> None:
        super().__init__(config)
        self._sub: DataSubscription[Board] | None = None
        self._now: datetime | None = None

    async def start(self, ctx: AppContext) -> None:
        self._now = ctx.now
        name = _CREDENTIALS.get(self.config.view)
        self._sub = ctx.subscribe(self.config.provider(ctx.secret(name) if name else None))

    async def stop(self) -> None:
        if self._sub:
            self._sub.close()
            self._sub = None

    async def update(self, ctx: UpdateContext) -> None:
        self._now = ctx.now

    def _data(self, now: datetime) -> Freshness:
        data = Freshness.of(self._sub, now)
        snap = self._sub.snapshot if self._sub else None
        if self.config.view == "crypto" and snap:
            ages = [now - q.as_of for q in snap.value.rows if isinstance(q.as_of, datetime)]
            if ages and max(ages) > CoinGecko.stale_after:
                return replace(data, state=DataState.STALE, age=max(ages))
        return data

    def state(self) -> dict[str, Any]:
        snap = self._sub.snapshot if self._sub else None
        board = snap.value if snap else Board()
        opened, remaining = _session(snap, self._now) if self._now else (None, None)
        view = self.config.view
        return {
            "view": view,
            "source": _SOURCE[view],
            "needs_key": board.needs_key,
            "currency": self.config.base_currency if view in {"fx", "crypto"} else None,
            "exchange": self.config.exchange if view == "exchange" else None,
            "delayed": view != "exchange",
            "estimated": view == "exchange",
            "simulated": bool(snap and snap.simulated),
            "stale": bool(self._now and self._data(self._now).state == DataState.STALE),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
            "is_open": opened,
            "remaining_seconds": remaining,
            "quotes": [
                {
                    "symbol": q.symbol,
                    "value": q.value,
                    "as_of": q.as_of.isoformat() if q.as_of else None,
                    "change_percent": q.change_percent,
                }
                for q in board.rows
            ],
        }

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        snap = self._sub.snapshot if self._sub else None
        board = snap.value if snap else Board()
        opened, remaining = _session(snap, ctx.now)
        view = self.config.view
        display = Display(
            view,
            self.config.base_currency,
            self.config.exchange,
            _SOURCE[view],
            _CREDENTIALS[view] if board.needs_key else None,
            board.rows,
            opened,
            remaining,
        )
        draw_board(canvas, ctx, display, self._data(ctx.now), snap.fetched_at if snap else None)

    def next_change(self, ctx: RenderContext) -> datetime:
        return next_minute(ctx.now.astimezone(UTC))
