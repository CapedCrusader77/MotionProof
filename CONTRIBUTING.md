# Contributing

```bash
uv sync
```

```bash
uv run pytest -n auto --dist loadfile
```

On Windows, stop `motionproof serve` first: `uv run` reinstalls the package and cannot replace
`motionproof.exe` while the server holds it (`os error 32`). Or run the tests without the
reinstall: `.venv\Scripts\python -m pytest`.

```bash
uv run ruff check motionproof tests
```

Frontend: `npm install`, then `npm run build` in `frontend/`.

Tools in `frontend/tools/` run against a server started on a copy of a workspace that holds the
reference design (see the header of each file):

* `audit-contrast.mjs` measures the contrast of every text (WCAG AA) on all screens in both themes;
  run it after any colour change.
* `capture-screens.mjs` and `capture-step.mjs` take the pictures of the app. Then
  `uv run python scripts/place_screenshots.py <folder>` puts them where the README, the docs and the
  homepage look for them, and `scripts/make_tour.py` rebuilds the tour.
* `record-demo.mjs` and `demo_gif.py` make the demo at the top of the README from a fresh start.

The figures of the README (`scripts/make_title_anim.py`, `scripts/make_result_figures.py`), the numbers
of the homepage (`scripts/export_homepage_run.py`) and `docs/sample-report.pdf` all show one published
run: the demo experiment with 1000 assemblies, seed 42. Change them together.

Rules for changes:

* Every numerical method needs a test against an analytic value or an independent calculation.
  State the expected value and the accepted tolerance in the test.
* A bug fix comes with a regression test. Do not loosen a threshold to make a test pass.
* Never add default tolerance, motor or measurement values that could be mistaken for real
  data. Placeholder values must be labelled `assumed`.
* State the modelling level (A or C) and fidelity of anything that produces a result.
* Documentation describes what is implemented. Planned work belongs in an issue, not in the docs.
* Update `docs/development-status.md` when something is verified or found broken.
