# syntax=docker/dockerfile:1
#
# PixelHub container image: the web UI, API and display stream, for browsers
# and network displays. The optional HUB75 LED panel driver (GPL,
# rpi-rgb-led-matrix) is deliberately not included; drive a panel with the
# native install instead (docs/raspberry-pi.md). See docs/docker.md.
#
#   docker build -t pixelhub .
#   docker run -d -p 8080:8080 -v pixelhub-data:/data pixelhub

ARG NODE_VERSION=22.23.5
ARG PYTHON_VERSION=3.13.18
ARG DEBIAN_RELEASE=trixie
ARG UV_VERSION=0.11.32

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# --- 1. Web UI -----------------------------------------------------------------
# The Vite output is plain HTML/JS/CSS, so it is built once on the build
# machine's own platform, not under emulation for every target architecture.
FROM --platform=$BUILDPLATFORM node:${NODE_VERSION}-${DEBIAN_RELEASE}-slim AS frontend
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund
COPY frontend/ ./
# `npm run build` type-checks, then writes to ../src/pixelhub/web/static
# (vite.config.ts build.outDir), i.e. /src/src/pixelhub/web/static here.
RUN npm run build

# --- 2. Python environment ------------------------------------------------------
# Same base image as the runtime stage, so the venv's interpreter path matches.
FROM python:${PYTHON_VERSION}-slim-${DEBIAN_RELEASE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
# Dependencies first (their own layer, reused while only PixelHub changes).
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra mqtt --extra broker --extra tls --no-install-project
# Then PixelHub itself, as a regular (non-editable) wheel install. Hatch ships
# the gitignored web/static build output via `artifacts` in pyproject.toml.
COPY README.md LICENSE ./
COPY src/ src/
COPY --from=frontend /src/src/pixelhub/web/static/ src/pixelhub/web/static/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --extra mqtt --extra broker --extra tls --no-editable \
 && /opt/venv/bin/python -c "import pathlib, pixelhub; \
p = pathlib.Path(pixelhub.__file__).parent / 'web' / 'static' / 'index.html'; \
assert p.is_file(), f'web UI missing from the installed package: {p}'"

# --- 3. Runtime -----------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-${DEBIAN_RELEASE}

ARG VERSION=0.1.0
ARG REVISION=unknown
ARG CREATED=unknown
ARG SOURCE=https://github.com/tyleruk2000/pixel-hub
LABEL org.opencontainers.image.title="PixelHub" \
      org.opencontainers.image.description="Local-first information display server: web UI, API and LED matrix display stream" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="${SOURCE}" \
      org.opencontainers.image.url="${SOURCE}" \
      org.opencontainers.image.documentation="${SOURCE}/blob/main/docs/docker.md" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.created="${CREATED}"

# Pillow's RAQM text layout loads FriBiDi at runtime.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libfribidi0 \
 && rm -rf /var/lib/apt/lists/*

# Fixed UID/GID so a bind-mounted data directory can be chowned to match.
# /data is created owned by that user: a new named volume copies this ownership.
RUN groupadd --system --gid 10001 pixelhub \
 && useradd --system --uid 10001 --gid 10001 --no-create-home \
        --home-dir /data --shell /usr/sbin/nologin pixelhub \
 && install -d -o 10001 -g 10001 -m 0700 /data

COPY --from=build /opt/venv /opt/venv
RUN /opt/venv/bin/python -c "from PIL import features; assert features.check_feature('raqm'), 'Pillow needs RAQM for high-resolution text'"

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIXELHUB_HOST=0.0.0.0 \
    PIXELHUB_PORT=8080 \
    PIXELHUB_DATA_DIR=/data

VOLUME ["/data"]
USER 10001:10001
WORKDIR /data
EXPOSE 8080 8443

# Liveness via the public /api/health endpoint, with the stdlib only (no curl).
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PIXELHUB_PORT', '8080') + '/api/health', timeout=4)"]

# Exec form: pixelhub is PID 1 and gets SIGTERM directly; uvicorn handles it
# (stops accepting, closes connections, runs shutdown). PixelHub starts no
# child processes, so no init is needed to reap zombies.
STOPSIGNAL SIGTERM
ENTRYPOINT ["pixelhub"]
CMD ["run"]
