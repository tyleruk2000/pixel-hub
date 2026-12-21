"""Module boundaries from docs/architecture.md, enforced statically and at runtime."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "pixelhub"

FORBIDDEN = {
    "sdk": ("pixelhub.engine", "pixelhub.displays", "pixelhub.api", "pixelhub.registry"),
    "render": ("pixelhub.engine", "pixelhub.displays", "pixelhub.api", "pixelhub.registry"),
    "engine": ("pixelhub.api", "pixelhub.displays", "fastapi", "starlette", "uvicorn"),
    "displays": ("pixelhub.api", "pixelhub.apps", "pixelhub.registry", "fastapi", "starlette"),
    "apps": ("pixelhub.engine", "pixelhub.displays", "pixelhub.api", "pixelhub.registry"),
    "store": ("pixelhub.api", "pixelhub.engine", "pixelhub.core", "fastapi", "starlette"),
    "auth": ("pixelhub.api", "pixelhub.engine", "pixelhub.core", "fastapi", "starlette"),
    "core": ("pixelhub.api", "fastapi", "starlette", "uvicorn"),
    "devices": (
        "pixelhub.api",
        "pixelhub.core",
        "pixelhub.engine",
        "pixelhub.displays",
        "pixelhub.registry",
        "fastapi",
        "starlette",
    ),
    "scheduler": (
        "pixelhub.engine",
        "pixelhub.api",
        "pixelhub.store",
        "pixelhub.render",
        "pixelhub.core",
        "pixelhub.displays",
    ),
    "integrations": (
        "pixelhub.engine",
        "pixelhub.api",
        "pixelhub.displays",
        "pixelhub.core",
        "pixelhub.registry",
        "fastapi",
        "starlette",
    ),
    "providers": (
        "pixelhub.engine",
        "pixelhub.api",
        "pixelhub.displays",
        "pixelhub.config",
        "pixelhub.store",
        "pixelhub.sdk",
        "pixelhub.registry",
        "pixelhub.core",
        "fastapi",
        "starlette",
    ),
}
MODULES = {
    "settings.py": ("pixelhub.engine", "pixelhub.api", "pixelhub.store"),
}


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


@pytest.mark.parametrize("package", sorted(FORBIDDEN))
def test_package_does_not_import_forbidden_modules(package: str) -> None:
    violations = [
        f"{path.relative_to(SRC)} imports {name}"
        for path in sorted((SRC / package).rglob("*.py"))
        for name in imported_modules(path)
        if name.startswith(FORBIDDEN[package])
    ]
    assert violations == []


@pytest.mark.parametrize("module", sorted(MODULES))
def test_module_does_not_import_forbidden_modules(module: str) -> None:
    bad = [n for n in imported_modules(SRC / module) if n.startswith(MODULES[module])]
    assert bad == []


def test_importing_sdk_loads_no_engine_displays_or_api() -> None:
    code = (
        "import sys, pixelhub.sdk; "
        "bad = sorted(m for m in sys.modules if m.startswith("
        "('pixelhub.engine', 'pixelhub.displays', 'pixelhub.api', 'fastapi'))); "
        "print(','.join(bad))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == ""
