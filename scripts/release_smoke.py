"""Exercise an installed wheel from a new virtual environment without binding a port."""

from __future__ import annotations

import re
import sys
from importlib.metadata import version
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import features

import pixelhub
from pixelhub.api import create_app
from pixelhub.config import BootConfig
from pixelhub.render.typeface import scalable_font


def main() -> None:
    if not Path(pixelhub.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise SystemExit("PixelHub imported from outside the smoke environment")
    if version("pixelhub") != pixelhub.__version__:
        raise SystemExit("The Python and wheel versions differ")
    if not features.check_feature("raqm"):
        raise SystemExit("Pillow needs RAQM. Install libfribidi0 on Debian or Ubuntu.")
    scalable_font(19, "semibold")
    with TestClient(create_app(BootConfig(data_dir=Path.cwd() / "data"))) as client:
        health = client.get("/api/health").raise_for_status().json()
        if health != {"status": "ok", "version": pixelhub.__version__}:
            raise SystemExit("Installed hub is unhealthy")
        page = client.get("/").raise_for_status()
        if '<div id="root">' not in page.text or client.get("/devices").content != page.content:
            raise SystemExit("Missing dashboard or SPA routing")
        for asset in re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.text):
            response = client.get(asset).raise_for_status()
            if not response.content or "text/html" in response.headers["content-type"]:
                raise SystemExit(f"Web bundle did not load: {asset}")
        frame = client.get("/api/display/frame.png?app=clock").raise_for_status()
        if not frame.content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise SystemExit("Matrix preview is not a PNG")


if __name__ == "__main__":
    main()
