# Configuration

MetricSpec reads `metricspec.yaml` from the project root. CLI `--metrics-dir` remains an explicit override.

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

## Project root detection

When a config file is present, paths are resolved relative to that config file. When `--metrics-dir` points to a directory without a config file, MetricSpec treats the parent of a directory named `metrics` as the project root.

## Local state

MetricSpec stores local run history in `${state_dir}/state.db`. The database is migrated non-destructively and should remain ignored by Git.
