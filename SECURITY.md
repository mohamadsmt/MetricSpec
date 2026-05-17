# Security Policy

MetricSpec is local-first and designed to run against private metric definitions and data sources.

## Supported versions

Security fixes are considered for the latest released version.

## Reporting a vulnerability

Open a private security advisory or contact the maintainers before publishing details publicly.

## Data and credential handling

- Postgres credentials must be provided through environment variables referenced by `dsn_env`.
- MetricSpec does not require cloud services for checks, history, diffs, briefs, or exports.
- `.metricspec/state.db` may contain metric definitions, issue details, source metadata, and row previews. Keep it out of Git.
