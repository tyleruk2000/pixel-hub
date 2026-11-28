## What and why

<!-- What this changes and the problem it solves. Link the issue or Beads ticket (e.g. ph-xxx). -->

## How it was tested

<!-- Tests added or changed; manual checks (e.g. which display URL you looked at). -->

## Checklist

- [ ] `make check` passes (Ruff, mypy, pytest)
- [ ] Frontend changes: `npm run lint`, `npm run typecheck` and `npm test` pass in `frontend/`
- [ ] Behaviour changes come with tests; rendering changes update golden images deliberately
- [ ] Docs updated where behaviour, configuration or commands changed
- [ ] No new network access from `render()`; no bundled GPL code
