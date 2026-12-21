"""Render a reviewed local plugin in isolation and check its default pixels."""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageChops

from pixelhub.registry import build_registry
from pixelhub.sdk import Preferences, RenderProfile
from pixelhub.sdk.testing import AppTester

SIZES = (
    (128, 64, RenderProfile.MATRIX),
    (64, 32, RenderProfile.MATRIX),
    (792, 272, RenderProfile.EINK),
    (800, 480, RenderProfile.COLOUR),
)


async def check(root: Path, *, record: bool) -> None:
    registry = build_registry([], plugin_dir=root / "plugins")
    if registry.problems or len(registry.apps) != 1:
        raise SystemExit(f"Expected one valid local plugin, got {registry.problems}")
    entry = next(iter(registry))
    tester = AppTester(
        entry.plugin,
        now=datetime(2026, 1, 2, 12, 0, tzinfo=UTC),
        preferences=Preferences(timezone=ZoneInfo("UTC")),
    )
    await tester.start()
    try:
        for width, height, profile in SIZES:
            if profile not in entry.manifest.profiles:
                raise SystemExit(f"Missing native profile {profile.value}")
            image = tester.render(width, height, profile=profile).image
            reference = root / "golden" / f"{profile.value}_{width}x{height}.png"
            if record:
                reference.parent.mkdir(exist_ok=True)
                image.save(reference)
            with Image.open(reference) as saved:
                if (
                    saved.size != image.size
                    or ImageChops.difference(saved.convert("RGB"), image).getbbox()
                ):
                    output = root / f"{reference.stem}.actual.png"
                    image.save(output)
                    raise SystemExit(f"Pixels changed. Inspect {output}")
    finally:
        await tester.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).resolve().parent)
    parser.add_argument(
        "--record",
        action="store_true",
        help="Replace reference images after reviewing intended changes",
    )
    args = parser.parse_args()
    asyncio.run(check(args.root, record=args.record))
