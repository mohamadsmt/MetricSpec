# Web UI

Run the local web UI:

```bash
metricspec web --metrics-dir examples/fintech/metrics
```

The UI includes:

- health overview and Metric Debt Score
- recent run history
- metric catalog
- metric detail with issues, remediation, source preview, value history, and YAML source
- local diff
- executive brief preview
- Markdown brief and HTML catalog downloads
- create/edit form with validation preview

User-authored Persian and mixed RTL/LTR content is rendered with `dir="auto"` and RTL-safe CSS.
