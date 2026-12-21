from PIL import Image

from pixelhub.engine.views import DisplayView
from pixelhub.render.themes import themed
from pixelhub.sdk import NoConfig, RenderProfile
from pixelhub.sdk.screen import ALERT, GOOD, TEXT
from tests.fakes import SecondsApp
from tests.test_engine import make_engine


def test_themes_keep_semantic_signals() -> None:
    image = Image.new("RGB", (4, 1))
    image.putpixel((1, 0), TEXT)
    image.putpixel((2, 0), GOOD)
    image.putpixel((3, 0), ALERT)
    assert themed(image, "instrument") is image
    for theme in ("amber", "blueprint", "midnight", "mint"):
        out = themed(image, theme)
        assert out.getpixel((0, 0)) == (0, 0, 0)
        assert out.getpixel((1, 0)) != TEXT
        green, red = out.getpixel((2, 0)), out.getpixel((3, 0))
        assert isinstance(green, tuple)
        assert green[1] > green[0]
        assert isinstance(red, tuple)
        assert red[0] > red[1]


async def test_target_theme_is_independent() -> None:
    engine = make_engine(SecondsApp(NoConfig()))
    try:
        engine.set_theme("blueprint")
        main = (await engine.snapshot("seconds", 8, 8)).data[:3]
        assert main[0] < main[2]
        virtual = DisplayView(8, 8, RenderProfile.MATRIX, theme="amber")
        other = (await engine.snapshot_view("seconds", virtual)).data[:3]
        assert other[0] > other[2]
        assert (await engine.snapshot("seconds", 8, 8)).data[:3] == main
    finally:
        await engine.shutdown()
