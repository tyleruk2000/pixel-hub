UV ?= uv
NPM ?= npm

.PHONY: install lint format typecheck test check run frontend-install frontend-build

install:  ## Create .venv with runtime and dev dependencies from uv.lock
	$(UV) sync --locked

lint:  ## Ruff lint and format check
	$(UV) run ruff check src tests scripts
	$(UV) run ruff format --check src tests scripts
	@if command -v shellcheck >/dev/null; then shellcheck scripts/*.sh; \
	else echo "shellcheck not installed: skipped scripts/*.sh"; fi

format:  ## Apply Ruff fixes and formatting
	$(UV) run ruff check --fix src tests scripts
	$(UV) run ruff format src tests scripts

typecheck:  ## mypy --strict
	$(UV) run mypy

test:  ## pytest (PIXELHUB_UPDATE_GOLDEN=1 rewrites golden images)
	$(UV) run pytest

check: lint typecheck test  ## Everything CI runs

run:  ## Serve on http://127.0.0.1:8080
	$(UV) run pixelhub run

frontend-install:  ## Install frontend dependencies
	$(NPM) --prefix frontend ci

frontend-build:  ## Build the web UI into src/pixelhub/web/static
	$(NPM) --prefix frontend run build

.PHONY: e2e
e2e: frontend-build  ## Playwright end-to-end tests against the real service and built UI
	$(NPM) --prefix frontend run e2e

.PHONY: benchmark
benchmark:  ## Start-up, memory, idle CPU and render times on this machine (docs/benchmarks.md)
	$(UV) run python scripts/benchmark.py

.PHONY: plugin-check
plugin-check:  ## Generate a real Cookiecutter project and verify its four reference images
	@set -eu; temp=$$(mktemp -d); trap 'rm -rf "$$temp"' EXIT; \
	$(UV) tool run --from cookiecutter==2.6.0 cookiecutter --default-config --no-input \
		--output-dir "$$temp" templates/plugin app_id=workshop-sign; \
	$(UV) run --locked python "$$temp/pixelhub-workshop-sign/check.py"; \
	$(UV) run --locked pixelhub --data-dir "$$temp/pixelhub-workshop-sign" \
		render --app workshop-sign --at 2026-01-02T12:00:00Z --out "$$temp/sign.png"

.PHONY: release release-offline
release:  ## Build in a clean temporary directory and smoke-test the installed wheel
	$(UV) run --no-project python scripts/build_release.py

release-offline:  ## Repeat the release check with warm npm and uv caches, without downloads
	$(UV) run --offline --no-project python scripts/build_release.py --offline

.PHONY: release-flasher
release-flasher:  ## Compile firmware from the release commit and bundle the local installer
	$(UV) run --no-project python scripts/build_release.py --with-flasher --out-dir dist/installer
