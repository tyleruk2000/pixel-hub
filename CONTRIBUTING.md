# Contributing to PixelHub

Thanks for helping. Bug reports, app ideas, documentation and code are all
welcome. By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Getting set up

You need [uv](https://docs.astral.sh/uv/) and Node.js 22.18 or newer.

```bash
git clone https://github.com/tyleruk2000/pixel-hub.git
cd pixel-hub
make install frontend-install frontend-build
uv run pixelhub run        # http://127.0.0.1:8080/display/matrix
```

[docs/development.md](docs/development.md) covers the repository layout, the
frontend development loop, golden images and the end-to-end tests.

## Before you open a pull request

Run the same checks as CI:

```bash
make check                  # Ruff lint + format check, mypy --strict, pytest
cd frontend && npm run lint && npm run typecheck && npm test
make e2e                    # if you changed the frontend, the API or the WebSocket stream
```

`make format` fixes most Ruff findings for you.

## What we expect in a change

- **Tests.** Behaviour changes and bug fixes come with tests: pytest for the
  backend, Vitest for `frontend/src/lib`, Playwright for flows across both.
  Rendering changes update golden images deliberately
  (`PIXELHUB_UPDATE_GOLDEN=1 uv run pytest`) and the diff is reviewed.
- **Small, focused pull requests**, one concern each, with a description of
  what changed, why, and how you tested it. The PR template has a checklist.
- **Commits** with a short imperative subject line ("Add countdown app",
  "Fix reconnect after sleep") and a body explaining why when it is not
  obvious. Keep unrelated formatting changes out.
- **Docs** updated in the same pull request when behaviour, configuration or
  commands change. Do not document features that do not exist yet.
- **Architecture.** Respect the module boundaries and decisions in
  [docs/architecture.md](docs/architecture.md): `render()` is synchronous and
  does no I/O; the SDK must not import the engine, displays or API; display
  endpoints stay public and read-only while everything that changes state
  requires a session (see [docs/api.md](docs/api.md)); settings live in the
  web UI, not in new environment variables. Larger changes
  start with an issue or a short design note.
- **Licences.** New dependencies must have licences compatible with MIT. Do
  not vendor GPL code (the HUB75 driver stays an optional, separately
  installed dependency). Bundled assets such as fonts carry their notices.
- **Privacy and data.** PixelHub is local-first: no telemetry, and no network
  access a user did not configure. Do not invent or simulate live data in
  place of a real source outside tests and clearly labelled demo modes.

## Proposing an app

Open an issue with the **Feature or app request** template. Describe what the
screen shows and for whom, sketch the 128×64 layout if you can (see the
[design language](docs/design-language.md)), and name the data source,
including whether it is free and its terms allow this use. You can build and
use an app as a local plugin first ([docs/plugins.md](docs/plugins.md)); apps
that need external data will use the provider framework planned for Phase 4.

## Tracking work

Work is tracked with [Beads](https://github.com/gastownhall/beads) (`bd`).
`bd ready` lists tickets with no open blockers; claim one with
`bd update <id> --status in_progress` and close it with `bd close <id>` when
the change lands. Mention the ticket id in your pull request. If you do not
use `bd`, a GitHub issue is fine. See
[docs/development.md](docs/development.md#tracking-work-with-beads).

## Reporting bugs and security issues

Use the **Bug report** issue template. Security vulnerabilities must not be
reported in public issues; follow [SECURITY.md](SECURITY.md).

## Licence

By contributing you agree that your contributions are licensed under the
project's [MIT licence](LICENSE).
