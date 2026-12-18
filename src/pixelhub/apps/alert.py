"""The takeover alert: a large two-line message with a footer detail.

A system app (never listed in the catalogue) shown when an event trigger's action
is "alert", or when the app it names cannot be shown. It follows the shared frame
from docs/design-language.md: header with where the alert came from (left) and its
priority (right), a status rule coloured by priority (blue normal, amber high, red
critical, grey low), the message as large as two lines allow, and the event's
detail in the footer (scrolling if long). The hub supplies what to show through
``feed``, read at every frame, so a new alert never flashes the previous one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pixelhub.apps.native import PROFILES, MinutePage, lettering, paper_time
from pixelhub.render import RGB, Align, BitmapFont, Canvas, load_font
from pixelhub.sdk import AppManifest, NoConfig, RenderContext, RenderProfile
from pixelhub.sdk.events import PriorityName
from pixelhub.sdk.hires import Metrics, style_for
from pixelhub.sdk.page import apply_burn_in_shift, chip, draw_page, draw_page_notice
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import (
    ACCENT,
    ALERT,
    CAUTION,
    LABEL,
    TEXT,
    Rect,
    draw_frame,
    draw_notice,
    fit_text,
)

ALERT_APP_ID = "alert"
MESSAGE_FONTS = ("9x18B", "7x13B", "6x10", "5x8", "4x6")
LINE_GAP = 2
RULES: dict[PriorityName, RGB] = {
    "low": LABEL,
    "normal": ACCENT,
    "high": CAUTION,
    "critical": ALERT,
}


@dataclass(frozen=True, slots=True)
class Announcement:
    """A takeover that is about to start: shown as a strip over the current screen."""

    label: str
    """What is coming, e.g. the app's name (``AIRCRAFT``) or the alert's title."""
    seconds: int
    """Whole seconds left, rounded up."""
    priority: PriorityName


def announce_text(announcement: Announcement, *, short: bool) -> str:
    """``AIRCRAFT IN 3`` (or ``AIRCRAFT 3`` where space is short)."""
    label = announcement.label.upper()
    return f"{label} {announcement.seconds}" if short else f"{label} IN {announcement.seconds}"


def draw_announcement(canvas: Canvas, ctx: RenderContext, announcement: Announcement) -> None:
    """Over any screen: a 1-2 line strip at the bottom of the matrix (over the footer),
    a corner chip on colour pages. Paper gets nothing: every refresh would flash."""
    if ctx.profile is RenderProfile.EINK:
        return
    tone = RULES[announcement.priority]
    if ctx.profile is RenderProfile.COLOUR:
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        text = f"{announcement.label} in {announcement.seconds} s"
        size = max(m.em, 16)
        chip(
            canvas,
            style,
            canvas.width - m.margin,
            canvas.height - m.margin,
            text,
            size=size,
            tone=style.signal(tone),
            solid=True,
        )
        return
    font = load_font("5x8" if canvas.height >= 48 else "4x6")  # noqa: PLR2004 - matrix sizes
    height = font.line_height + 2
    top = canvas.height - height
    canvas.rect(0, top, canvas.width, height, (0, 0, 0), filled=True)
    canvas.hline(0, top, canvas.width, tone)
    text = announce_text(announcement, short=False)
    if font.text_width(text) > canvas.width - 2:
        text = fit_text(announce_text(announcement, short=True), font, canvas.width - 2)
    canvas.text(canvas.width // 2, top + 2, text, font, TEXT, align=Align.CENTER)


@dataclass(frozen=True, slots=True)
class AlertContent:
    label: str
    """Where it came from, e.g. the source app's name."""
    title: str
    detail: str | None
    priority: PriorityName


def wrap(text: str, font: BitmapFont, width: int, lines: int) -> list[str] | None:
    """Greedy word wrap into at most ``lines`` lines; None if it does not fit."""
    out: list[str] = []
    for word in text.split():
        if out and font.text_width(f"{out[-1]} {word}") <= width:
            out[-1] = f"{out[-1]} {word}"
        elif font.text_width(word) <= width and len(out) < lines:
            out.append(word)
        else:
            return None
    return out


def layout_message(text: str, body: Rect) -> tuple[BitmapFont, list[str]]:
    """The largest font that fits ``text`` into the body on one or two lines."""
    for name in MESSAGE_FONTS:
        font = load_font(name)
        lines = max(1, min(2, (body.height + LINE_GAP) // (font.line_height + LINE_GAP)))
        wrapped = wrap(text, font, body.width, lines)
        if wrapped:
            return font, wrapped
    font = load_font(MESSAGE_FONTS[-1])
    return font, [fit_text(text, font, body.width)]


def _no_alert() -> AlertContent | None:
    return None


class AlertApp(MinutePage[NoConfig]):
    manifest = AppManifest(
        profiles=PROFILES,
        id=ALERT_APP_ID,
        name="Alert",
        description="Takeover screen for event alerts.",
        icon="alert",
        version="1.0.0",
        author="PixelHub",
        min_width=16,
        min_height=8,
        frame_interval=0.2,
    )

    def __init__(
        self, config: NoConfig, feed: Callable[[], AlertContent | None] = _no_alert
    ) -> None:
        super().__init__(config)
        self.feed = feed
        """Called at every frame; the hub points it at the current interruption."""

    def state(self) -> dict[str, object]:
        alert = self.feed()
        if alert is None:
            return {"alert": None}
        return {
            "alert": {
                "label": alert.label,
                "title": alert.title,
                "detail": alert.detail,
                "priority": alert.priority,
            }
        }

    def _native(self, canvas: Canvas, ctx: RenderContext) -> None:
        alert = self.feed()
        style = style_for(ctx)
        m = Metrics.of(canvas.width, canvas.height)
        tone = style.signal(RULES[alert.priority]) if alert else style.muted
        body = draw_page(
            canvas,
            ctx,
            style,
            title=alert.label if alert else "Alert",
            context=alert.priority.upper() if alert else "",
            status=tone,
            footer="Event alert",
        )
        if not alert:
            draw_page_notice(canvas, style, body, "No active alert")
            return
        if alert.detail:
            body, detail = stack(body, [2.4, 1.0], gap=m.gap)
            lettering(canvas, style, detail, [alert.detail], limit=m.em * 2, color=style.muted)
        if style.eink and alert.priority in ("high", "critical"):
            canvas.rect(body.x, body.y, body.width, body.height, style.text, filled=True)
            tone = style.background
        lettering(
            canvas, style, body.inset(m.gap, m.gap), [alert.title], limit=m.em * 6, color=tone
        )

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        if ctx.profile is not RenderProfile.MATRIX:
            self._native(canvas, paper_time(ctx))
            apply_burn_in_shift(canvas, ctx)
            return
        alert = self.feed()
        rule = RULES[alert.priority] if alert else LABEL
        body = draw_frame(
            canvas,
            ctx,
            title=(alert.label if alert else "ALERT").upper(),
            context=alert.priority.upper() if alert else "",
            context_color=rule if alert and alert.priority in ("high", "critical") else LABEL,
            rule=rule,
            footer=(alert.detail or "").upper() if alert else "",
        )
        if alert is None:
            draw_notice(canvas, body, "NO ALERT")
            return
        font, lines = layout_message(alert.title.upper(), body)
        block = len(lines) * font.line_height + (len(lines) - 1) * LINE_GAP
        y = body.y + max(0, (body.height - block) // 2)
        for line in lines:
            canvas.text(body.x + body.width // 2, y, line, font, TEXT, align=Align.CENTER)
            y += font.line_height + LINE_GAP
