"""Dashboard tiles: pages of one to six live values from MQTT, Home Assistant and
custom sources (indoor/outdoor temperature, solar, battery, grid, smart home).

Pages rotate every ``page_seconds``. On small displays (under 96 px wide or 48
px high) each page is shown two tiles at a time. History for sparklines is a
bounded ring of recent readings. Live sparkline samples survive restarts.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from pixelhub.apps.native import PROFILES, RotatingPage, lettering, paper_time
from pixelhub.apps.tiles_history import TileHistory
from pixelhub.apps.tiles_model import (
    Level,
    Reading,
    Tile,
    TileKind,
    TilePage,
    TilesConfig,
)
from pixelhub.apps.tiles_screens import chunk_size, draw_tiles
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataState,
    DataSubscription,
    Freshness,
    Rect,
    RenderContext,
    RenderProfile,
    UpdateContext,
    draw_frame,
    draw_notice,
)
from pixelhub.sdk.charts import line_chart
from pixelhub.sdk.extract import MISSING, compile_expression, display_text, numeric
from pixelhub.sdk.hires import Metrics, Style, cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice
from pixelhub.sdk.panels import big_number, panel, stack
from pixelhub.sdk.push import PushReading, read_push
from pixelhub.sdk.screen import ACCENT, ALERT, CAUTION, GOOD
from pixelhub.sdk.sources import SOURCE_PROVIDERS
from pixelhub.sdk.vector import Pen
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
        self.history = TileHistory(tile)
        self.level: Level = "none"
        self.error: str | None = None

    def read(self, now: datetime, tz: Any = None) -> Reading:  # noqa: ANN401 - tzinfo or None
        tile = self.tile
        freshness = Freshness.of(self.subscription, now)
        snapshot = self.subscription.snapshot if self.subscription else None
        if tile.kind == "pushed" and snapshot is not None:
            pushed = read_push(snapshot.value, now)
            if pushed is not None:
                return _pushed(
                    tile, pushed, freshness, self.history.values(now, simulated=freshness.simulated)
                )
        result: Any = MISSING
        if snapshot is not None:
            result = self.extractor.apply(snapshot.value, tz=tz, skip_path=snapshot.simulated)
        number = numeric(result) if not isinstance(result, bool) else None
        text = display_text(result)
        if number is not None and tile.decimals is not None and tile.kind != "text":
            text = f"{number:.{tile.decimals}f}"
        if tile.kind == "ring" and number is None:
            text = None
        on: bool | None = None
        color = None
        if tile.kind == "indicator" and text is not None:
            on = result if isinstance(result, bool) else _is_on(text, tile.on_values)
            text = tile.on_text if on else tile.off_text
            color = tile.on_color if on else tile.off_color
        fraction = None
        if number is not None:
            fraction = (number - tile.min) / (tile.max - tile.min)
            if tile.kind == "ring":
                fraction = min(1.0, max(0.0, fraction))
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
            history=self.history.values(now, simulated=freshness.simulated),
            simulated=freshness.simulated,
            color=color,
        )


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


class TilesApp(RotatingPage[TilesConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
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
        active = set()
        for page in self._pages:
            for bound in page:
                if bound.tile.kind == "sparkline" and bound.subscription is not None:
                    active.add(bound.history.key)
                    bound.history.attach(ctx.storage)
        for key in ctx.storage.keys():  # noqa: SIM118 - AppStorage has no iterator
            if key.startswith("spark.") and key not in active:
                ctx.storage.delete(key)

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
                bound.history.sample(
                    ctx.now,
                    reading.number if reading.state <= DataState.STALE else None,
                    simulated=reading.simulated,
                )
                level = (
                    reading.level
                    if reading.state is DataState.OK and not reading.simulated
                    else "none"
                )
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

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        self._tz = ctx.preferences.timezone
        self._now = ctx.now
        if not self._pages:
            body = draw_page(canvas, ctx, style, title="Dashboard tiles")
            draw_page_notice(canvas, style, body, "No tiles", ["Add tiles in Applications"])
            return
        index = self.page(ctx, self.config.page_seconds, len(self._pages))
        page = self._pages[index]
        readings = [b.read(ctx.now, self._tz) for b in page]
        data = Freshness.combine(*(Freshness.of(b.subscription, ctx.now) for b in page))
        updated = min(
            (
                b.subscription.snapshot.fetched_at
                for b in page
                if b.subscription and b.subscription.snapshot
            ),
            default=None,
        )
        body = draw_page(
            canvas,
            ctx,
            style,
            title=self.config.pages[index].title or "Dashboard",
            context=f"{index + 1} / {len(self._pages)}" if len(self._pages) > 1 else "",
            data=data,
            updated=updated,
        )
        cols = 1 if m.tall else min(3, len(page))
        rows = -(-len(page) // cols)
        for i, band in enumerate(stack(body, [1.0] * rows, gap=m.gap)):
            batch = readings[i * cols : (i + 1) * cols]
            cells = stack(band, [1.0] * len(batch), vertical=False, gap=m.gap)
            for box, reading in zip(cells, batch, strict=True):
                self._native_tile(canvas, style, box, reading)

    @staticmethod
    def _native_tile(canvas: Canvas, style: Style, box: Rect, r: Reading) -> None:
        m = Metrics.of(canvas.width, canvas.height)
        area = panel(canvas, style, box)
        tone = style.signal(r.color) if r.color else style.text
        if r.level != "none":
            tone = style.tone(r.level)
        if r.state != DataState.OK:
            tone = style.muted
        marker = {
            DataState.WAITING: "Waiting",
            DataState.STALE: "Stale",
            DataState.ERROR: "Error",
        }.get(r.state, "")
        if r.state == DataState.OK and r.level in {"caution", "alert"}:
            marker = r.level.title()
        label = " · ".join(part for part in (r.label, marker, "SIM" if r.simulated else "") if part)
        head, body = stack(area, [m.label_for(style), 1.0], gap=m.gap // 2)
        draw_fitted(
            canvas,
            style,
            head.x,
            head.y + cap(head.height),
            label.upper(),
            width=head.width,
            size=head.height,
            weight="semibold",
            color=tone if marker else style.muted,
        )
        if r.kind == "ring":
            _native_ring(canvas, style, body, r, tone)
            return
        if r.kind == "gauge" and r.fraction is not None:
            body, bar = stack(body, [1.0, max(4, m.gap // 2)], gap=m.gap // 2)
            canvas.rect(bar.x, bar.y, bar.width, bar.height, style.border)
            filled = round(bar.width * max(0, min(1, r.fraction)))
            if filled:
                canvas.rect(bar.x, bar.y, filled, bar.height, tone, filled=True)
        elif r.kind == "sparkline" and len(r.history) > 1:
            body, chart = stack(body, [2.0, 1.0], gap=m.gap // 2)
            line_chart(canvas, style, chart, r.history)
        if r.kind == "text":
            lettering(canvas, style, body, [r.text or "--"], limit=m.em * 2, color=tone)
        else:
            value = f"{r.text} {r.unit}".strip() if r.text is not None else "--"
            big_number(
                canvas, style, body, value, max_size=m.em * (3 if style.eink else 5), color=tone
            )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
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


def _native_ring(canvas: Canvas, style: Style, body: Rect, r: Reading, tone: RGB) -> None:
    """Wide cells put the value beside the dial. Squarer cells use its centre."""
    value = f"{r.text} {r.unit}".strip() if r.text is not None else "--"
    size = min(body.width, body.height)
    limit = size // 2
    if r.fraction is not None and size >= 10:  # noqa: PLR2004
        inline = body.width >= 2 * size
        if inline:
            dial, body = body.columns([size, 0], gap=max(3, size // 10))
        else:
            limit = size
            dial = body
            inset = size // 5
            body = Rect(
                body.x + (body.width - size) // 2, body.y + (body.height - size) // 2, size, size
            ).inset(inset, inset)
        cx = dial.x + (dial.width - 1) / 2
        cy = dial.y + (dial.height - 1) / 2
        stroke = max(2, size // 10)
        radius = (size - 1) / 2
        ink = style.accent if r.level == "none" and r.state is DataState.OK else tone
        with Pen(canvas, style, dial) as pen:
            pen.circle(cx, cy, radius, outline=style.border, width=1 if style.eink else stroke)
            pen.arc(cx, cy, radius, 0, 360 * r.fraction, color=ink, width=stroke)
    big_number(canvas, style, body, value, max_size=max(10, limit), align=Align.CENTER, color=tone)


def _footer(readings: list[Reading], data: Freshness, now: datetime, tz: Any) -> str:  # noqa: ANN401
    alerts = [r.label.upper() for r in readings if r.level == "alert" and r.state is DataState.OK]
    if alerts:
        return f"ALERT {' '.join(alerts)}"
    if data.error:
        return data.failure_label.upper()
    if data.age is None:
        return ""
    when = (now - data.age).astimezone(tz) if tz is not None else (now - data.age).astimezone()
    return f"UPDATED {when:%H:%M}"


PLUGIN = TilesApp
