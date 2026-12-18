"""A configurable local sign. The file name doubles as the unique app ID."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.sdk import (
    Align,
    AppManifest,
    AppPlugin,
    Canvas,
    RenderContext,
    RenderProfile,
    draw_frame,
)
from pixelhub.sdk.hires import cap, draw_fitted, fit_size, style_for
from pixelhub.sdk.page import apply_burn_in_shift, draw_page
from pixelhub.sdk.screen import CAUTION, largest_font

APP_ID = Path(__file__).stem


class SignConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(default="STUDIO", min_length=1, max_length=12, description="Small heading")
    message: str = Field(default="Hello", min_length=1, max_length=10, description="Main message")


class Sign(AppPlugin[SignConfig]):
    manifest = AppManifest(
        id=APP_ID,
        name=APP_ID.replace("-", " ").title(),
        description="A short message for the room.",
        version="0.1.0",
        min_width=64,
        min_height=32,
        profiles=(RenderProfile.MATRIX, RenderProfile.EINK, RenderProfile.COLOUR),
        frame_interval=60,
    )
    Config = SignConfig

    def state(self) -> dict[str, str]:
        return {"label": self.config.label, "message": self.config.message}

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:
        message = self.config.message
        if ctx.profile is RenderProfile.MATRIX:
            body = draw_frame(
                canvas, ctx, title=self.config.label.upper(), rule=CAUTION, footer="LOCAL SIGN"
            )
            font = largest_font(message, body.width, ("10x20", "9x18B", "7x13B", "6x10"))
            scale = (
                2
                if 2 * font.line_height <= body.height and font.text_width(message, 2) <= body.width
                else 1
            )
            canvas.text(
                body.x + body.width // 2,
                body.y + (body.height - font.line_height * scale) // 2,
                message,
                font,
                CAUTION,
                align=Align.CENTER,
                scale=scale,
            )
            return

        style = style_for(ctx)
        body = draw_page(canvas, ctx, style, title=self.config.label, footer="LOCAL SIGN")
        size = fit_size(
            message, body.width, max_size=max(12, body.height * 3 // 4), weight="semibold"
        )
        draw_fitted(
            canvas,
            style,
            body.x + body.width // 2,
            body.y + (body.height + cap(size)) // 2,
            message,
            size=size,
            width=body.width,
            weight="semibold",
            color=style.accent,
            align=Align.CENTER,
        )
        apply_burn_in_shift(canvas, ctx)


PLUGIN = Sign
