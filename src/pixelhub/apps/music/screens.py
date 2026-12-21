"""An original record sleeve, owner pixel covers and latest reported playhead."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PIL import Image, ImageDraw

from pixelhub.apps.music.model import Cover, Track, View
from pixelhub.render import Canvas, load_font
from pixelhub.sdk import DataState, Freshness, RenderContext, RenderProfile
from pixelhub.sdk.hires import cap, draw_fitted, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page, draw_page_notice
from pixelhub.sdk.panels import stack
from pixelhub.sdk.screen import (
    ACCENT,
    CAUTION,
    FAINT,
    LABEL,
    TEXT,
    Rect,
    draw_frame,
    draw_notice,
    draw_ticker,
)

if TYPE_CHECKING:
    from pixelhub.render import RGB

NARROW = 300
MIN_ART = 12
COMPACT = 96
SHORT = 48
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return "--"
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02}"


def _record(canvas: Canvas, x: int, y: int, size: int, *, paper: bool) -> None:
    painter = ImageDraw.Draw(canvas.image)
    paper_ink = BLACK if paper else (133, 164, 169)
    groove = BLACK if paper else (42, 57, 66)
    background = WHITE if paper else (12, 16, 21)
    label = WHITE if paper else CAUTION
    stroke = max(1, size // 120)

    def circle(inset: int) -> tuple[int, int, int, int]:
        return (x + inset, y + inset, x + size - 1 - inset, y + size - 1 - inset)

    painter.ellipse(circle(0), fill=background, outline=paper_ink, width=stroke)
    for inset in range(max(2, size // 25), size * 3 // 10, max(2, size // 28)):
        box = circle(inset)
        painter.ellipse(box, outline=groove, width=stroke)
        for start in (124, 304):
            painter.arc(box, start, start + 22, fill=WHITE if paper else paper_ink, width=stroke)
    ring = size * 31 // 100
    painter.ellipse(circle(ring), fill=label, outline=BLACK, width=stroke)
    painter.pieslice(circle(ring + stroke), 180, 360, fill=BLACK if paper else (234, 89, 43))
    hole = (size - max(3, size // 15)) // 2
    painter.ellipse(circle(hole), fill=background, outline=paper_ink, width=stroke)


def _art(canvas: Canvas, rect: Rect, cover: Cover | None, *, paper: bool = False) -> None:
    size = min(rect.width, rect.height)
    if size < MIN_ART:
        return
    x = rect.x + (rect.width - size) // 2
    y = rect.y + (rect.height - size) // 2
    if not cover:
        _record(canvas, x, y, size, paper=paper)
        return
    side = len(cover.rows)
    source = Image.new("RGB", (side, side))
    painter = ImageDraw.Draw(source)
    for j, row in enumerate(cover.rows):
        for i, pixel in enumerate(row):
            painter.point((i, j), fill=cover.palette[int(pixel, 16)])
    if paper:
        source = source.convert("1", dither=Image.Dither.NONE).convert("RGB")
    canvas.image.paste(source.resize((size, size), Image.Resampling.NEAREST), (x, y))


def _progress(canvas: Canvas, rect: Rect, track: Track, *, ink: RGB, muted: RGB) -> None:
    if not track.duration_s or track.position_s is None:
        return
    width = round(rect.width * track.position_s / track.duration_s)
    canvas.hline(rect.x, rect.y + rect.height // 2, rect.width, muted)
    if width:
        canvas.rect(rect.x, rect.y, width, rect.height, ink, filled=True)


def _matrix(canvas: Canvas, ctx: RenderContext, view: View) -> None:
    compact = canvas.width < COMPACT or canvas.height < SHORT
    t = view.track
    title = "PLAYING" if compact and view.label == "Now playing" else view.label.upper()
    body = draw_frame(
        canvas,
        ctx,
        title=title if t else "MUSIC",
        rule=CAUTION if t and t.status == "paused" else ACCENT,
        footer=(t.album or "--") if t else "CHECK PLAYER",
        data=Freshness(DataState.OK if t else DataState.WAITING, simulated=view.simulated),
    )
    if not t or t.status in {"off", "idle"}:
        draw_notice(canvas, body, "--", ["NO TRACK"])
        return
    art, detail = body.columns([min(body.height, body.width * 36 // 100), 0], gap=3)
    _art(canvas, art, t.cover)
    title_box, artist_box, time_box = stack(detail, [1.0, 1.0, 1.0])
    for box, text, ink in ((title_box, t.title, TEXT), (artist_box, t.artist, LABEL)):
        font = load_font("4x6" if compact else "6x10")
        draw_ticker(canvas, box, text or "--", font, ink, now=ctx.now, speed=10)
    position = _clock(t.position_s)
    text = position if compact else position + " / " + _clock(t.duration_s)
    canvas.text(time_box.x, time_box.y, text, load_font("4x6"), CAUTION)
    height = 1 if compact else 4
    _progress(
        canvas,
        Rect(detail.x, detail.bottom - height, detail.width, height),
        t,
        ink=CAUTION,
        muted=FAINT,
    )


def draw(canvas: Canvas, ctx: RenderContext, view: View) -> None:
    if ctx.profile is RenderProfile.MATRIX:
        _matrix(canvas, ctx, view)
        return
    t = view.track
    style = style_for(ctx)
    narrow = canvas.width < NARROW
    body = draw_page(
        canvas,
        ctx,
        style,
        title=("SIM " if narrow and view.simulated else "") + (view.label if t else "Music"),
        footer="" if narrow else "LOCAL PLAYER",
        updated=view.updated,
        data=Freshness(
            DataState.OK if t else DataState.WAITING, simulated=view.simulated and not narrow
        ),
    )
    if not t or t.status in {"idle", "off"}:
        draw_page_notice(canvas, style, body, "--", ["No current track"])
        return
    portrait = body.height > body.width
    side = (
        min(body.width, body.height * 48 // 100)
        if portrait
        else min(body.width * 40 // 100, body.height)
    )
    art, info = stack(
        body, [side, 1.0], gap=max(5, min(body.width, body.height) // 12), vertical=portrait
    )
    _art(canvas, art, t.cover, paper=style.eink)
    title, artist, album, meter = stack(info, [1.6, 1.0, 1.0, 1.3])
    for row, text, ink in (
        (title, t.title, style.text),
        (artist, t.artist, style.accent),
        (album, t.album, style.muted),
    ):
        size = max(7, min(round(row.height * 0.77), info.width // 6))
        draw_fitted(
            canvas,
            style,
            info.x,
            row.y + (row.height + cap(size)) // 2,
            text or "--",
            width=info.width,
            size=size,
            weight="semibold" if row == title else "regular",
            color=ink,
        )
    size = max(7, min(meter.height // 2, info.width // 8))
    draw_fitted(
        canvas,
        style,
        meter.x,
        meter.y + (meter.height + cap(size)) // 2,
        _clock(t.position_s) + " / " + _clock(t.duration_s),
        width=meter.width,
        size=size,
    )
    height = max(2, meter.height // 10)
    _progress(
        canvas,
        Rect(meter.x, meter.bottom - height, meter.width, height),
        t,
        ink=style.accent,
        muted=style.border,
    )
    apply_burn_in_shift(canvas, ctx)
