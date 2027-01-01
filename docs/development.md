# Development

```bash
uv run ruff check motionproof tests benchmarks
```

```bash
uv run mypy motionproof
```

```bash
uv run pytest -n auto --dist loadfile
```

`-n auto` uses every core, `--dist loadfile` keeps the tests of a file together, since some build on the ones
before them. On four cores the suite takes 2 to 3 minutes instead of 9. Without the options it runs one test
at a time.

```bash
cd frontend && npm run typecheck && npm run build && npm run e2e
```

`npm run e2e` starts its own backend on port 8765 with a fresh workspace. Set
`MP_E2E_CHANNEL=chrome` to use an installed Chrome instead of Playwright's Chromium, or
`MP_E2E_BROWSER=/path/to/chromium` for any other build. On
Windows, stop `motionproof serve` before `uv run pytest` (see
[`CONTRIBUTING.md`](../CONTRIBUTING.md)).
