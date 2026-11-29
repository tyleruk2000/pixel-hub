"""Dashboard tiles: pages of one to six live values from MQTT, Home Assistant and
custom sources (indoor/outdoor temperature, solar, battery, grid, smart home).

Pages rotate every ``page_seconds``. On small displays (under 96 px wide or 48
px high) each page is shown two tiles at a time. History for sparklines is a
bounded in-memory ring per tile (``HISTORY_POINTS`` samples over the tile's
window); it starts empty after a restart.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from pixelhub.apps.tiles_model import (
    HISTORY_POINTS,
    Level,
    Reading,
    Tile,
    TileKind,
    TilePage,
    TilesConfig,
)
from pixelhub.apps.tiles_screens import chunk_size, draw_tiles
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
    UpdateContext,
    draw_frame,
    draw_notice,
)
from pixelhub.sdk.extract import MISSING, compile_expression, display_text, numeric
from pixelhub.sdk.push import PushReading, read_push
from pixelhub.sdk.screen import ACCENT, ALERT, CAUTION, GOOD
from pixelhub.sdk.sources import SOURCE_PROVIDERS
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from pydantic import JsonValue

    from pixelhub.sdk import RGB

RULE: dict[Level, RGB] = {"none": ACCENT, "good": GOOD, "caution": CAUTION, "alert": ALERT}
_SEVERITY: dict[Level, int] = {"none": 0, "good": 1, "caution": 2, "alert": 3}


class _Bound:
    """A tile with its subscription, its history ring and its last level."""

    def __init__(self, tile: Tile, subscription: DataSubscription[JsonValue] | None) -> None:
        self.tile = tile
        self.subscription = subscription
        self.extractor = compile_expression(tile.expression)
        self.history: deque[float] = deque(maxlen=HISTORY_POINTS)
        self.last_sample: datetime | None = None
        self.level: Level = "none"
        self.error: str | None = None

    @property
    def sample_every(self) -> timedelta:
        return timedelta(minutes=self.tile.history_minutes) / HISTORY_POINTS

    def read(self, now: datetime, tz: Any = None) -> Reading:  # noqa: ANN401 - tzinfo or None
        tile = self.tile
        freshness = Freshness.of(self.subscription, now)
        snapshot = self.subscription.snapshot if self.subscription else None
        if tile.kind == "pushed" and snapshot is not None:
            pushed = read_push(snapshot.value, now)
            if pushed is not None:
                return _pushed(tile, pushed, freshness, tuple(self.history))
        result: Any = MISSING
        if snapshot is not None:
            result = self.extractor.apply(snapshot.value, tz=tz, skip_path=snapshot.simulated)
        number = numeric(result) if not isinstance(result, bool) else None
        text = display_text(result)
        if number is not None and tile.decimals is not None and tile.kind != "text":
            text = f"{number:.{tile.decimals}f}"
        on: bool | None = None
        color = None
        if tile.kind == "indicator" and text is not None:
            on = result if isinstance(result, bool) else _is_on(text, tile.on_values)
            text = tile.on_text if on else tile.off_text
            color = tile.on_color if on else tile.off_color
        fraction = None
        if number is not None:
            fraction = (number - tile.min) / (tile.max - tile.min)
        return Reading(
            label=tile.label,
            kind=tile.kind,
            text=text,
            unit=tile.unit,
            number=number,
            level=tile.thresholds.level(number),
            state=freshness.state,
            on=on,
            fraction=fraction,
            history=tuple(self.history),
            simulated=freshness.simulated,
            color=color,
        )

    def sample(self, now: datetime, reading: Reading) -> None:
        if reading.number is None or not reading.state <= DataState.STALE:
            return
        if (
            self.last_sample is None
            or not timedelta(0) <= now - self.last_sample < self.sample_every
        ):
            self.history.append(reading.number)
            self.last_sample = now


PUSH_LEVELS: dict[str, Level] = {"info": "none", "ok": "good", "warn": "caution", "error": "alert"}


def _pushed(
    tile: Tile, pushed: PushReading, freshness: Freshness, history: tuple[float, ...]
) -> Reading:
    """A push key's document as a tile: a value (a gauge with ``progress``) or text."""
    number = numeric(pushed.value) if not isinstance(pushed.value, bool) else None
    text: str | None
    if pushed.value is not None:
        text = display_text(pushed.value)
        if number is not None and tile.decimals is not None:
            text = f"{number:.{tile.decimals}f}"
    else:
        text = pushed.text or (" · ".join(pushed.items) if pushed.items else None)
    fraction = pushed.progress / 100 if pushed.progress is not None else None
    level = PUSH_LEVELS[pushed.level]
    if tile.thresholds.active and number is not None:
        level = tile.thresholds.level(number)
    if pushed.expired:
        text, number, fraction, level = None, None, None, "none"
    shown: TileKind = "gauge" if fraction is not None else "value"
    if pushed.value is None and fraction is None:
        shown = "text"
    return Reading(
        label=tile.label or (pushed.title or ""),
        kind=shown,
        text=text,
        unit=tile.unit or (pushed.unit or ""),
        number=number,
        level=level,
        state=freshness.state,
        on=None,
        fraction=fraction,
        history=history,
        simulated=freshness.simulated,
    )


def _is_on(text: str, on_values: tuple[str, ...]) -> bool:
    return text.strip().lower() in {v.lower() for v in on_values}


class TilesApp(AppPlugin[TilesConfig]):
    manifest = AppManifest(
        id="tiles",
        name="Dashboard tiles",
        description="Live values from MQTT, Home Assistant and your own sources: "
        "temperatures, solar, battery, grid, anything with a number.",
        icon="tiles",
        icon_art=(
            "###.###",
            "###.###",
            ".......",
            "###.###",
            "###.###",
            ".......",
            "###.###",
        ),
        category=AppCategory.OTHER,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=1.0,
        refresh_interval=5.0,
        required_providers=SOURCE_PROVIDERS,
    )
    Config = TilesConfig

    def __init__(self, config: TilesConfig) -> None:
        super().__init__(config)
        self._pages: list[list[_Bound]] = []
        self._ctx: AppContext | None = None
        self._tz: Any = None
        self._now: datetime | None = None
        """The latest time seen in ``update``/``render`` (``state()`` has no clock)."""

    async def start(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._tz = ctx.preferences.timezone
        self._pages = [[self._bind(ctx, tile) for tile in page.tiles] for page in self.config.pages]

    def _bind(self, ctx: AppContext, tile: Tile) -> _Bound:
        try:
            subscription = ctx.subscribe_source(tile.source)
        except LookupError as exc:  # a custom source that was deleted
            bound = _Bound(tile, None)
            bound.error = str(exc)
            return bound
        return _Bound(tile, subscription)

    async def stop(self) -> None:
        for page in self._pages:
            for bound in page:
                if bound.subscription is not None:
                    bound.subscription.close()
        self._pages = []
        self._ctx = None

    # -- data ----------------------------------------------------------------------------

    async def update(self, ctx: UpdateContext) -> None:
        """Sample sparkline history and raise threshold events on entering red."""
        self._now = ctx.now
        for page_number, (page, bound_tiles) in enumerate(
            zip(self.config.pages, self._pages, strict=False)
        ):
            for index, bound in enumerate(bound_tiles):
                reading = bound.read(ctx.now, self._tz)
                bound.sample(ctx.now, reading)
                level = reading.level if reading.state is DataState.OK else "none"
                if level == "alert" and bound.level != "alert":
                    self._threshold_event(page, page_number, index, reading)
                bound.level = level

    def _threshold_event(
        self, page: TilePage, page_number: int, index: int, reading: Reading
    ) -> None:
        tile = page.tiles[index]
        if not tile.thresholds.emit_event or self._ctx is None:
            return
        value = f"{reading.text}{(' ' + reading.unit) if reading.unit else ''}"
        title = f"{tile.label or 'TILE'} {value}".strip()[:48]
        self._ctx.emit_event(
            "threshold",
            title,
            detail=page.title[:96],
            priority="high",
            dedupe_key=f"tiles:{page_number}:{index}",
        )

    def readings(self, now: datetime) -> list[list[Reading]]:
        return [[bound.read(now, self._tz) for bound in page] for page in self._pages]

    # -- view model ----------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        now = self._now
        if now is None:
            return {"page_seconds": self.config.page_seconds, "pages": []}
        return {
            "page_seconds": self.config.page_seconds,
            "pages": [
                {
                    "title": page.title,
                    "tiles": [
                        {
                            "label": r.label,
                            "kind": r.kind,
                            "text": r.text,
                            "unit": r.unit,
                            "value": r.number,
                            "level": r.level,
                            "state": r.state.name.lower(),
                            "on": r.on,
                            "fraction": r.fraction,
                            "history": list(r.history),
                            "simulated": r.simulated,
                        }
                        for r in readings
                    ],
                }
                for page, readings in zip(self.config.pages, self.readings(now), strict=False)
            ],
        }

    # -- pixels --------------------------------------------------------------------------

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        self._tz = ctx.preferences.timezone
        self._now = ctx.now
        if not self._pages:
            body = draw_frame(canvas, ctx, title="TILES", rule=CAUTION)
            draw_notice(canvas, body, "NO TILES", ["ADD TILES IN THE", "WEB UI: APPS"])
            return
        per_screen = chunk_size(canvas.width, canvas.height)
        screens = [
            (number, start)
            for number, tiles in enumerate(self._pages)
            for start in range(0, len(tiles), per_screen)
        ]
        shown = page_index(ctx.now, self.config.page_seconds, len(screens))
        page_number, start = screens[shown]
        bound = self._pages[page_number][start : start + per_screen]
        readings = [b.read(ctx.now, self._tz) for b in bound]
        data = Freshness.combine(*(Freshness.of(b.subscription, ctx.now) for b in bound))
        levels: list[Level] = [r.level for r in readings if r.state <= DataState.STALE]
        worst: Level = max(levels, key=lambda level: _SEVERITY[level], default="none")
        errors = [b.error for b in bound if b.error]
        body = draw_frame(
            canvas,
            ctx,
            title=self.config.pages[page_number].title.upper(),
            context=f"{shown + 1}/{len(screens)}" if len(screens) > 1 else "",
            rule=RULE[worst],
            footer=errors[0].upper() if errors else _footer(readings, data, ctx.now, self._tz),
            data=data,
        )
        draw_tiles(canvas, body, readings)


def _footer(readings: list[Reading], data: Freshness, now: datetime, tz: Any) -> str:  # noqa: ANN401
    alerts = [r.label.upper() for r in readings if r.level == "alert" and r.state is DataState.OK]
    if alerts:
        return f"ALERT {' '.join(alerts)}"
    if data.error:
        return data.error.upper()
    if data.age is None:
        return ""
    when = (now - data.age).astimezone(tz) if tz is not None else (now - data.age).astimezone()
    return f"UPDATED {when:%H:%M}"


PLUGIN = TilesApp
