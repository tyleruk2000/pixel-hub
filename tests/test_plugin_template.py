"""Exercise the exact Python shipped in the Cookiecutter template without downloading tools."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from pixelhub.registry import build_registry

TEMPLATE = Path(__file__).parents[1] / "templates" / "plugin"


def test_starter_is_discoverable_configurable_and_matches_reference_pixels(tmp_path: Path) -> None:
    # Cookiecutter supplies the path. Python and the PNGs are copied verbatim.
    template = next(TEMPLATE.glob("pixelhub-*"))
    slug = json.loads((TEMPLATE / "cookiecutter.json").read_text())["app_id"]
    files = tmp_path / "plugins"
    files.mkdir()
    shutil.copyfile(next((template / "plugins").glob("*.py")), files / f"{slug}.py")
    shutil.copytree(template / "golden", tmp_path / "golden")
    registry = build_registry([], plugin_dir=files, configs={slug: {"message": "Quiet"}})
    assert not registry.problems
    entry = registry.get(slug)
    assert entry.plugin.state()["message"] == "Quiet"
    assert entry.config_schema()["properties"]["message"]["maxLength"] == 10
    subprocess.run(
        [sys.executable, str(template / "check.py"), str(tmp_path)], cwd=tmp_path, check=True
    )
