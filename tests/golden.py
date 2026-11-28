"""Golden-image assertions. Set PIXELHUB_UPDATE_GOLDEN=1 to (re)write the goldens."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageChops

GOLDEN_DIR = Path(__file__).parent / "golden"
UPDATE_ENV = "PIXELHUB_UPDATE_GOLDEN"


def assert_golden(image: Image.Image, name: str, tmp_dir: Path) -> None:
    path = GOLDEN_DIR / f"{name}.png"
    if os.environ.get(UPDATE_ENV) == "1":
        GOLDEN_DIR.mkdir(exist_ok=True)
        image.save(path)
        return
    assert path.is_file(), f"missing golden {path}; run with {UPDATE_ENV}=1 to create it"
    with Image.open(path) as golden:
        expected = golden.convert("RGB")
    actual = image.convert("RGB")
    if expected.size != actual.size or ImageChops.difference(expected, actual).getbbox():
        out = tmp_dir / f"{name}.actual.png"
        actual.save(out)
        raise AssertionError(f"{name} differs from {path}; actual written to {out}")
