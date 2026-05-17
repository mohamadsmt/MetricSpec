# MetricSpec

MetricSpec is a local-first metric dictionary, quality checker, diff tool, and executive brief generator for startups.

It is built for teams that need trusted KPIs before they need a full BI platform. Define metrics in YAML, check source health and definition quality, keep local run history, compare changes, and generate founder/CEO-ready briefs and catalogs.

## Positioning

Dashboards answer: **what is the number?**

MetricSpec answers: **what does this number mean, where did it come from, who owns it, is it healthy, and did its definition change?**

MetricSpec does not replace BI tools, dbt, semantic layers, or warehouses. It complements them with a lightweight metrics-as-code layer that works locally with CSV, SQLite, and Postgres.

## Features

- YAML metric registry with owner, entity, grain, source, formula, targets, segments, and review dates.
- Deterministic checks for ownership, source availability, formula safety, freshness, denominator zero, null rate, row count, accepted range, unique keys, row volume changes, and required columns.
- Local-first run history and definition snapshots in `.metricspec/state.db`.
- Local diff against the latest run, a specific run, or two YAML files.
- Metric Debt Score with an explainable breakdown.
- Markdown and HTML executive briefs.
- Static HTML metric catalog export.
- Local FastAPI web UI for overview, history, catalog, detail, diff, downloads, and create/edit validation.
- English product language with Persian and mixed RTL/LTR metric content support.

## Install for development

```bash
uv sync --extra dev
```

Run tests and lint:

```bash
uv run pytest
uv run ruff check .
```

Build the package:

```bash
uv build
```

## Quick start

Check the bundled fintech example:

```bash
uv run metricspec doctor --metrics-dir examples/fintech/metrics
uv run metricspec check --metrics-dir examples/fintech/metrics
```

Generate an executive brief:

```bash
uv run metricspec brief --metrics-dir examples/fintech/metrics --format md
```

Export a static catalog:

```bash
uv run metricspec export --metrics-dir examples/fintech/metrics --format html --out dist/metricspec
```

Run the local web UI:

```bash
uv run metricspec web --metrics-dir examples/fintech/metrics --host 127.0.0.1 --port 8765
```

Create a standalone sample project:

```bash
uv run metricspec sample-data --out sample-metricspec
uv run metricspec check --metrics-dir sample-metricspec/metrics
```

## Configuration

MetricSpec reads `metricspec.yaml` from the project root:

```yaml
version: 1
metrics_dir: metrics
state_dir: .metricspec
source_env_policy: env_only
outputs:
  brief: dist/metricspec/brief.md
  catalog: dist/metricspec
ui:
  host: 127.0.0.1
  port: 8765
```

CLI `--metrics-dir` remains an explicit override. See [docs/configuration.md](docs/configuration.md).

## Metric example

```yaml
id: activation_rate
name: Activation Rate
owner: product
description: >
  Percentage of new users who complete their first successful transaction
  within 7 days of signup.
entity: user
grain: daily
criticality: high
source:
  type: csv
  path: data/users_daily.csv
  timestamp_field: date
calculation:
  mode: latest_row
  numerator: users_with_first_successful_transaction_7d
  denominator: new_users
  formula: numerator / denominator
quality_checks:
  - type: freshness
    max_age_hours: 72
  - type: min_rows
    min_count: 3
  - type: required_columns
    columns:
      - date
      - new_users
      - users_with_first_successful_transaction_7d
  - type: denominator_not_zero
  - type: null_rate
    field: acquisition_channel
    max_percent: 10
  - type: accepted_range
    min_value: 0.2
    max_value: 0.6
segments:
  - acquisition_channel
  - city
target:
  value: 0.32
  direction: increase
revisit_on: 2026-07-01
```

For aggregate metrics:

```yaml
calculation:
  mode: aggregate
  aggregate: sum
  formula: gross_revenue - refunds - processing_fees
```

See [docs/metric-schema.md](docs/metric-schema.md).

## Source types

CSV:

```yaml
source:
  type: csv
  path: data/users_daily.csv
```

SQLite:

```yaml
source:
  type: sqlite
  path: data/warehouse.db
  table: daily_metrics
```

Postgres:

```yaml
source:
  type: postgres
  dsn_env: METRICSPEC_POSTGRES_DSN
  query: "select * from analytics.daily_metrics"
```

Postgres credentials should stay in environment variables, not YAML.

## CLI

```bash
metricspec init
metricspec new "Activation Rate"
metricspec check --format json
metricspec doctor
metricspec history
metricspec schema --format json
metricspec sample-data
metricspec diff
metricspec brief --format md
metricspec export --format html
metricspec list --owner product
metricspec web
```

See [docs/cli.md](docs/cli.md).

## RTL support

MetricSpec's product language is English. User-authored metric names, descriptions, owners, segment labels, remediations, and YAML previews can contain Persian or mixed Persian/English. The web UI and HTML exports render content with `dir="auto"` and RTL-safe CSS.

## Local-first behavior

MetricSpec writes run history and definition snapshots to `.metricspec/state.db`. The state database may include metric definitions, issue details, source metadata, and source previews, so it should not be committed.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
