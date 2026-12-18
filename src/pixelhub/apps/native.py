"""Shared page selection and large, wrapped type for the built-in apps."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel

from pixelhub.sdk import Align, AppPlugin, RenderProfile
from pixelhub.sdk.hires import cap, draw_text, ellipsize, width_of, wrap
from pixelhub.sdk.page import next_minute
from pixelhub.sdk.widgets import page_index

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from pixelhub.sdk import RGB, Canvas, InputEvent, Rect, RenderContext
    from pixelhub.sdk.hires import Style

PROFILES = (RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR)
Config = TypeVar("Config", bound=BaseModel)


def paper_time(ctx: RenderContext) -> RenderContext:
    """Use one snapshot per minute, including for playback and relative times."""
    if ctx.profile is RenderProfile.EINK:
        return replace(ctx, now=ctx.now.replace(second=0, microsecond=0))
    return ctx


class MinutePage(AppPlugin[Config]):
    """Pages with a minute stamp. No extra wake-ups for colour or LED displays."""

    def next_change(self, ctx: RenderContext) -> datetime | None:
        return next_minute(ctx.now) if ctx.profile is RenderProfile.EINK else None


class RotatingPage(MinutePage[Config]):
    """Touch steps offset the automatic colour rotation. Paper holds the first page."""

    _offset = 0
    _page_count = 0

    def page(self, ctx: RenderContext, seconds: float, count: int) -> int:
        if ctx.profile is RenderProfile.EINK:
            return 0
        self._page_count = count
        return (page_index(ctx.now, seconds, count) + self._offset) % max(count, 1)

    def on_input(self, event: InputEvent) -> bool:
        if self._page_count < 2 or event.action not in {"next", "previous"}:  # noqa: PLR2004
            return False
        self._offset += 1 if event.action == "next" else -1
        return True


def lettering(
    canvas: Canvas,
    style: Style,
    rect: Rect,
    lines: Sequence[str],
    *,
    limit: int,
    align: Align = Align.CENTER,
    color: RGB | None = None,
) -> None:
    """Fit explicit line breaks first, then wrap long phrases without losing words."""
    floor = 13 if style.eink else 10
    lo, hi = floor, min(limit, rect.height)
    shown: list[str] = []
    size = floor
    while lo <= hi:
        candidate = (lo + hi) // 2
        block = [
            row for line in lines for row in (wrap(line, candidate, rect.width, "semibold") or [""])
        ]
        if len(block) * candidate * 1.15 <= rect.height and all(
            width_of(word, candidate, "semibold") <= rect.width
            for line in lines
            for word in line.split()
        ):
            size, shown = candidate, block
            lo = candidate + 1
        else:
            hi = candidate - 1
    if not shown:
        shown = [row for line in lines for row in wrap(line, size, rect.width, "semibold")]
    pitch = round(size * 1.15)
    count = max(1, rect.height // pitch)
    if len(shown) > count:
        shown = shown[:count]
        shown[-1] = ellipsize(shown[-1] + "…", size, rect.width, "semibold")
    baseline = rect.y + (rect.height - (len(shown) - 1) * pitch + cap(size)) // 2
    x = {Align.LEFT: rect.x, Align.CENTER: rect.x + rect.width // 2, Align.RIGHT: rect.right}[align]
    for line in shown:
        draw_text(
            canvas, style, x, baseline, line, size=size, weight="semibold", align=align, color=color
        )
        baseline += pitch
