# CLI Reference

```bash
metricspec init
metricspec new "Activation Rate"
metricspec check
metricspec doctor
metricspec history
metricspec schema --format json
metricspec sample-data
metricspec diff
metricspec brief
metricspec export --format html
metricspec list --owner product
metricspec web
```

## Exit codes

`metricspec check` and `metricspec doctor` return exit code `1` when project-level errors or unhealthy metrics are present. Warnings do not fail the process.

## JSON output

Use `--format json` with `check`, `doctor`, and `history` for script-friendly output.

## Diff modes

Compare current metrics with the latest local snapshot:

```bash
metricspec diff
```

Compare with a specific run:

```bash
metricspec diff --against-run 20260517191309-bffb9840
```

Compare two YAML files directly:

```bash
metricspec diff --from-file old.yaml --to-file new.yaml
```
