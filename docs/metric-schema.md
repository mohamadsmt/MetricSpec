# Metric Schema

Metric files are YAML documents. Existing v0.1 files remain valid.

```yaml
id: activation_rate
name: Activation Rate
owner: product
description: Percentage of new users who activate within 7 days.
entity: user
grain: daily
criticality: high
source:
  type: csv
  path: data/users_daily.csv
  timestamp_field: date
calculation:
  mode: latest_row
  numerator: activated_users
  denominator: new_users
  formula: numerator / denominator
quality_checks:
  - type: freshness
    max_age_hours: 72
  - type: denominator_not_zero
target:
  value: 0.32
  direction: increase
revisit_on: 2026-07-01
```

## Calculation modes

- `latest_row`: evaluate the formula against the last source row.
- `aggregate`: aggregate numeric source columns before evaluating the formula.

```yaml
calculation:
  mode: aggregate
  aggregate: sum
  formula: gross_revenue - refunds - processing_fees
```

## Quality checks

Supported checks:

- `freshness`
- `denominator_not_zero`
- `null_rate`
- `min_rows`
- `accepted_range`
- `unique_key`
- `volume_change`
- `required_columns`

Every issue includes a code, severity, affected field when available, sample rows when useful, and a remediation message.
