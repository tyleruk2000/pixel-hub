"""The first-run screen: where to point a browser, and the one-time setup code.

A system app: shown on the main display until setup completes, never listed in
the catalogue. Follows the shared frame from docs/design-language.md with an
amber status rule (attention: action needed).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from pixelhub.render.color import AMBER, scale
from pixelhub.sdk import Align, AppManifest, AppPlugin, BitmapFont, Canvas, RenderContext, load_font

TEXT = (215, 215, 215)
LABEL = (110, 110, 110)
RULE_DIM = (45, 45, 45)
MARGIN = 2
ADDRESS_FONTS = ("5x8", "4x6", "tom-thumb")
CODE_FONTS = ("9x18B", "7x13B", "6x10", "5x8", "4x6")
FOOTERS = ("VALID UNTIL SETUP DONE", "ONE-TIME CODE")
FULL_FRAME_HEIGHT = 56
"""Below this the screen drops the frame and shows only the code."""


class SetupScreenConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str = Field(description="host:port to open in a browser")
    code: str = Field(description="One-time setup code")


def _largest(names: tuple[str, ...], text: str, width: int) -> BitmapFont | None:
    for name in names:
        font = load_font(name)
        if font.text_width(text) <= width:
            return font
    return None


class SetupScreenApp(AppPlugin[SetupScreenConfig]):
    manifest = AppManifest(
        id="setup",
        name="Setup",
        description="First-run setup instructions.",
        icon="key",
        version="1.0.0",
        author="PixelHub",
        min_width=8,
        min_height=8,
        frame_interval=3600,
    )
    Config = SetupScreenConfig

    def render(self, canvas: Canvas, ctx: RenderContext) -> None:  # noqa: ARG002 - static screen
        if canvas.height < FULL_FRAME_HEIGHT:
            self._compact(canvas)
            return
        width = canvas.width
        small = load_font("4x6")
        tiny = load_font("tom-thumb")

        canvas.text(MARGIN, 1, "PIXELHUB", small, TEXT)
        canvas.text(width - MARGIN, 1, "SETUP", small, AMBER, align=Align.RIGHT)
        canvas.hline(0, 8, width, AMBER)

        y = 11
        address_font = _largest(ADDRESS_FONTS, self.config.address, width - 2 * MARGIN)
        if address_font is not None:
            canvas.text(MARGIN, y, "OPEN IN A BROWSER", tiny, LABEL)
            y += tiny.line_height + 1
            canvas.text(MARGIN, y, self.config.address, address_font, TEXT)
            y += address_font.line_height + 2

        canvas.text(MARGIN, y, "SETUP CODE", tiny, LABEL)
        y += tiny.line_height + 1

        footer_rule = canvas.height - tiny.line_height - 2
        canvas.hline(0, footer_rule, width, RULE_DIM)
        for footer in FOOTERS:
            if tiny.text_width(footer) <= width - 2 * MARGIN:
                canvas.text(MARGIN, footer_rule + 2, footer, tiny, scale(LABEL, 0.9))
                break

        code_font = _largest(CODE_FONTS, self.config.code, width - 2 * MARGIN)
        if code_font is not None:
            ink = code_font.ink_box(self.config.code)
            ink_top, ink_height = (ink.top, ink.height) if ink else (0, code_font.line_height)
            top = y + max(0, (footer_rule - y - ink_height) // 2) - ink_top
            canvas.text(width // 2, top, self.config.code, code_font, AMBER, align=Align.CENTER)

    def _compact(self, canvas: Canvas) -> None:
        tiny = load_font("tom-thumb")
        code_font = _largest(CODE_FONTS, self.config.code, canvas.width - 2)
        if code_font is None:
            canvas.text(canvas.width // 2, 1, "SETUP", tiny, AMBER, align=Align.CENTER)
            return
        block = tiny.line_height + 2 + code_font.line_height
        top = max(0, (canvas.height - block) // 2)
        canvas.text(canvas.width // 2, top, "SETUP CODE", tiny, LABEL, align=Align.CENTER)
        canvas.text(
            canvas.width // 2,
            top + tiny.line_height + 2,
            self.config.code,
            code_font,
            AMBER,
            align=Align.CENTER,
        )
