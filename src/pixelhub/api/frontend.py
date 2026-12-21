"""Serves the prebuilt web UI with single-page-app fallback (ADR-6)."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response

DEFAULT_STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"
RESERVED_PREFIXES = ("api", "ws")

NOT_BUILT_PAGE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>PixelHub</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{font:16px/1.5 system-ui,sans-serif;background:#111;color:#eee;
  max-width:40rem;margin:3rem auto;padding:0 1rem}
code{background:#222;padding:.1em .3em;border-radius:3px}a{color:#ffb000}
</style></head>
<body>
<h1>PixelHub is running</h1>
<p>The web interface has not been built yet. From the repository root run:</p>
<pre><code>make frontend-install
make frontend-build</code></pre>
<p>then reload this page. The API is available meanwhile:
<a href="/api/health">/api/health</a>,
<a href="/api/display/frame.png">/api/display/frame.png</a>.</p>
</body></html>
"""


def frontend_router(static_dir: Path) -> APIRouter:
    """A catch-all GET route; register it after every other route."""
    root = static_dir.resolve()
    index = root / "index.html"
    router = APIRouter()

    @router.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> Response:
        parts = PurePosixPath(path).parts
        if parts and parts[0] in RESERVED_PREFIXES:
            raise HTTPException(status_code=404, detail="not found")
        flasher = bool(parts and parts[0] == "flasher")
        if flasher and path.endswith("/"):
            path += "index.html"
        if path:
            try:
                candidate = (root / path).resolve()
                is_file = candidate.is_relative_to(root) and candidate.is_file()
            except (OSError, ValueError) as exc:  # e.g. NUL bytes or over-long names
                raise HTTPException(status_code=404, detail="not found") from exc
            if is_file:
                if flasher:
                    return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
                return FileResponse(candidate)
            if flasher or (parts and "." in parts[-1]):
                # A missing asset must 404, not return HTML in place of JS or CSS.
                raise HTTPException(status_code=404, detail="not found")
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(NOT_BUILT_PAGE, status_code=503)

    return router
