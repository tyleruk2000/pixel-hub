"""Feed ticker: headlines from an RSS/Atom custom source, or text from any custom
source, as pages (one headline at a time) or a scrolling ticker, with the source
name in the header."""

from __future__ import annotations

import re
import textwrap
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from pixelhub.apps.native import PROFILES, RotatingPage, lettering, paper_time
from pixelhub.providers.hacker_news import HackerNews
from pixelhub.sdk import (
    Align,
    AppCategory,
    AppContext,
    AppManifest,
    Canvas,
    DataSubscription,
    Freshness,
    RenderContext,
    RenderProfile,
    draw_data_notice,
    draw_frame,
    draw_notice,
    frame_layout,
    load_font,
)
from pixelhub.sdk.extract import check_expression, compile_expression, display_text
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import (
    apply_burn_in_shift,
    draw_page,
    draw_page_data_notice,
    draw_page_notice,
)
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import CAUTION, LABEL, TEXT, Rect, draw_ticker
from pixelhub.sdk.sources import (
    CUSTOM_FILE,
    CUSTOM_HTTP,
    CUSTOM_RSS,
    SOURCE_ID_PATTERN,
    WEBHOOK,
    CustomSourceRef,
)
from pixelhub.sdk.widgets import page_index

MAX_ITEMS = 30
MAX_TEXT = 256
MAX_LAYOUTS = 8
SEPARATOR = "   •   "


class FeedConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hacker_news: bool = Field(
        default=False,
        title="Hacker News",
        description="Use the public top stories instead of the custom source and expression. "
        "Up to 10 headlines, refreshed every 10 minutes.",
    )
    source: str = Field(
        default="",
        max_length=32,
        description="Id of a custom source (Settings → Custom sources): an RSS/Atom feed, "
        "or any source with text",
        json_schema_extra={"x-pixelhub-source": "custom"},
    )
    label: str = Field(default="", max_length=16, description="Header; empty uses the feed title")
    expression: str = Field(
        default="",
        max_length=256,
        description="For non-feed sources: which text to show (e.g. 'message')",
    )
    mode: Literal["paged", "scroll"] = "paged"
    page_seconds: int = Field(default=8, ge=3, le=120, description="Seconds per page")
    max_items: int = Field(default=10, ge=1, le=MAX_ITEMS)

    @field_validator("source")
    @classmethod
    def _source(cls, value: str) -> str:
        if value and not re.fullmatch(SOURCE_ID_PATTERN, value):
            raise ValueError("a custom source id")
        return value

    @field_validator("expression")
    @classmethod
    def _expression(cls, value: str) -> str:
        return check_expression(value)


def headlines(value: JsonValue, expression: str, limit: int) -> tuple[str, list[str]]:
    """(feed title, headlines) from a feed document, a list, or text."""
    if isinstance(value, dict) and not expression:
        raw_items = value.get("items")
        if isinstance(raw_items, list):
            title = value.get("title")
            items: list[str] = []
            for item in raw_items:
                headline = item.get("title") if isinstance(item, dict) else None
                if isinstance(headline, str) and headline:
                    items.append(
                        headline if len(headline) <= MAX_TEXT else headline[: MAX_TEXT - 1] + "…"
                    )
                    if len(items) == limit:
                        break
            return (title[:MAX_TEXT] if isinstance(title, str) else ""), items
    result = compile_expression(expression).apply(value)
    if isinstance(result, list):
        texts = [t for t in (display_text(r) for r in result) if t]
        return "", texts[:limit]
    text = display_text(result)
    return "", [text] if text else []


def _matrix_pages(items: list[str], columns: int, rows: int) -> list[list[str]]:
    """Keep each headline separate, continuing long ones over as many pages as needed."""
    pages: list[list[str]] = []
    for item in items:
        lines = textwrap.wrap(" ".join(item.upper().split()), columns, break_on_hyphens=False)
        pages.extend(lines[i : i + rows] for i in range(0, len(lines), rows))
    return pages or [["--"]]


class FeedApp(RotatingPage[FeedConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id="feed",
        name="News & feed ticker",
        description="Hacker News, RSS or Atom headlines, or text from your own source, "
        "page by page or as a scrolling ticker.",
        icon="feed",
        icon_art=(
            "#......",
            ".##....",
            "...#...",
            "##..#..",
            "..#..#.",
            "#..#.#.",
            "##.#.#.",
        ),
        category=AppCategory.OTHER,
        version="1.0.0",
        author="PixelHub",
        min_width=64,
        min_height=32,
        frame_interval=0.1,
        required_providers=(CUSTOM_RSS, CUSTOM_HTTP, CUSTOM_FILE, WEBHOOK, HackerNews.id),
    )
    Config = FeedConfig

    def __init__(self, config: FeedConfig) -> None:
        super().__init__(config)
        self._feed: DataSubscription[JsonValue] | None = None
        self._error: str | None = None
        self._layouts: dict[tuple[int, int], list[list[str]]] = {}
        self._wrapped_items: tuple[str, ...] = ()

    async def start(self, ctx: AppContext) -> None:
        self._error = None
        if self.config.hacker_news:
            self._feed = ctx.subscribe(HackerNews())
            return
        if not self.config.source:
            return
        try:
            self._feed = ctx.subscribe_source(CustomSourceRef(source=self.config.source))
        except LookupError as exc:
            self._error = str(exc)

    async def stop(self) -> None:
        self._layouts.clear()
        self._wrapped_items = ()
        if self._feed is not None:
            self._feed.close()
            self._feed = None

    def _items(self) -> tuple[str, list[str]]:
        snapshot = self._feed.snapshot if self._feed is not None else None
        if snapshot is None:
            return ("Hacker News" if self.config.hacker_news else ""), []
        expression = "" if self.config.hacker_news else self.config.expression
        return headlines(snapshot.value, expression, self.config.max_items)

    def state(self) -> dict[str, Any]:
        title, items = self._items()
        snap = self._feed.snapshot if self._feed else None
        return {
            "title": self.config.label or title,
            "items": items,
            "mode": self.config.mode,
            "simulated": bool(snap and snap.simulated),
            "stale": bool(self._feed and self._feed.status().stale),
            "fetched_at": snap.fetched_at.isoformat() if snap else None,
        }

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        data = Freshness.of(self._feed, ctx.now)
        snap = self._feed.snapshot if self._feed else None
        title, items = self._items()
        index = self.page(ctx, self.config.page_seconds, len(items))
        body = draw_page(
            canvas,
            ctx,
            style,
            title=self.config.label or title or self.config.source or "Feed",
            context=f"{index + 1} / {len(items)}" if items else "",
            data=data,
            updated=snap.fetched_at if snap else None,
        )
        if self._feed is None:
            draw_page_notice(
                canvas,
                style,
                body,
                "No feed",
                ["Choose a source in Applications" if not self._error else "Source unavailable"],
            )
            return
        if draw_page_data_notice(canvas, style, body, data):
            return
        if not items:
            draw_page_notice(canvas, style, body, "Nothing new")
            return
        count = min(len(items), 3 if m.tall else 2)
        boxes = stack(body, [2.6] + [1.0] * (count - 1), gap=m.gap * 2)
        for i, box in enumerate(boxes):
            if i:
                canvas.hline(box.x, box.y - m.gap, box.width, style.border)
            lettering(
                canvas,
                style,
                box,
                [items[(index + i) % len(items)]],
                limit=m.em * (2 if i else 4),
                align=Align.LEFT,
                color=style.muted if i else style.text,
            )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        if self._feed is None:
            body = draw_frame(canvas, ctx, title="FEED", rule=CAUTION)
            detail = ["CHOOSE A SOURCE", "IN THE WEB UI"] if not self._error else ["SOURCE MISSING"]
            draw_notice(canvas, body, "NO FEED", detail)
            return
        data = Freshness.of(self._feed, ctx.now)
        title, items = self._items()
        label = (self.config.label or title or self.config.source).upper()
        if not items:
            body = draw_frame(canvas, ctx, title=label, data=data)
            if not draw_data_notice(canvas, body, data):
                draw_notice(canvas, body, "NOTHING NEW", [], color=LABEL)
            return
        if self.config.mode == "scroll":
            self._scroll(canvas, ctx, label, items, data)
            return
        layout = frame_layout(canvas.width, canvas.height)
        font = load_font("4x6" if layout.compact else "5x8")
        # Both matrix fonts have fixed advances, including fallback glyphs.
        columns = max(1, layout.body.width // font.text_width("M"))
        rows = max(1, layout.body.height // (font.line_height + 1))
        # Configured displays can share this instance. Keep private text local
        # to the app and discard every layout as soon as headlines change.
        current = tuple(items)
        if current != self._wrapped_items:
            self._layouts.clear()
            self._wrapped_items = current
        layout_key = (columns, rows)
        pages = self._layouts.get(layout_key)
        if pages is None:
            if len(self._layouts) >= MAX_LAYOUTS:
                self._layouts.pop(next(iter(self._layouts)))
            pages = _matrix_pages(items, columns, rows)
            self._layouts[layout_key] = pages
        index = page_index(ctx.now, self.config.page_seconds, len(pages))
        body = draw_frame(canvas, ctx, title=label, context=f"{index + 1}/{len(pages)}", data=data)
        wrapped = pages[index]
        y = body.y + max(0, (body.height - len(wrapped) * (font.line_height + 1)) // 2)
        for line in wrapped:
            canvas.text(body.x, y, line, font, TEXT)
            y += font.line_height + 1

    def _scroll(
        self, canvas: Canvas, ctx: RenderContext, label: str, items: list[str], data: Freshness
    ) -> None:
        body = draw_frame(canvas, ctx, title=label, data=data)
        font = load_font("6x10" if body.height >= 10 else "4x6")  # noqa: PLR2004
        line = SEPARATOR.join(item.upper() for item in items)
        y = body.y + (body.height - font.line_height) // 2
        draw_ticker(
            canvas,
            Rect(body.x, y, body.width, font.line_height),
            line,
            font,
            TEXT,
            now=ctx.now,
            speed=20,
        )


PLUGIN = FeedApp
