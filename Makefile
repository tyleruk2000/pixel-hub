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

run:  ## Serve on http://127.0.0.1:8080 (first start prints a setup code)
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
