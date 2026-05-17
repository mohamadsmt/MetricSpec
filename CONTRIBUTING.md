# Contributing

MetricSpec is a local-first, deterministic metrics-as-code project. Contributions should keep the core predictable, testable, and safe to run on private data.

## Development setup

```bash
uv sync --extra dev
uv run pytest
uv run ruff check .
```

## Pull request expectations

- Keep user-facing CLI, UI, docs, and default generated copy in English.
- Preserve Persian and mixed RTL/LTR content rendering with `dir="auto"` where user-authored text appears.
- Add or update tests for changes to schema, checks, connectors, state, CLI, or web routes.
- Do not add AI or network-dependent behavior to the deterministic core.
- Do not write credentials into metric YAML; use environment variable references.

## Release checks

Before publishing a release candidate, run:

```bash
uv sync --extra dev
uv run pytest
uv run ruff check .
uv build
uv run metricspec doctor --metrics-dir examples/fintech/metrics
uv run metricspec check --metrics-dir examples/fintech/metrics
uv run metricspec history --metrics-dir examples/fintech/metrics
uv run metricspec export --metrics-dir examples/fintech/metrics --format html --out dist/metricspec
```
