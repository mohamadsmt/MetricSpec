import sqlite3
from pathlib import Path

from metricspec.checker import run_check
from metricspec.diff import diff_metrics
from metricspec.models import MetricStatus


def write_metric_project(tmp_path: Path, denominator: int = 20) -> Path:
    (tmp_path / "data").mkdir()
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    (tmp_path / "data/example.csv").write_text(
        f"date,numerator,denominator,segment\n2026-05-17,10,{denominator},organic\n",
        encoding="utf-8",
    )
    (metrics_dir / "activation_rate.yaml").write_text(
        """
id: activation_rate
name: Activation Rate
owner: product
description: Test metric.
entity: user
grain: daily
source:
  type: csv
  path: data/example.csv
  timestamp_field: date
calculation:
  numerator: numerator
  denominator: denominator
  formula: numerator / denominator
quality_checks:
  - type: freshness
    max_age_hours: 72
  - type: min_rows
    min_count: 1
  - type: accepted_range
    min_value: 0.1
    max_value: 0.9
  - type: denominator_not_zero
  - type: null_rate
    field: segment
    max_percent: 10
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return metrics_dir


def test_run_check_healthy_metric(tmp_path: Path) -> None:
    result = run_check(write_metric_project(tmp_path))

    assert result.health_score == 100
    assert result.metrics[0].status == MetricStatus.HEALTHY
    assert result.metrics[0].value == 0.5
    assert (tmp_path / ".metricspec/state.db").exists()


def test_denominator_zero_is_unhealthy(tmp_path: Path) -> None:
    result = run_check(write_metric_project(tmp_path, denominator=0))

    assert result.metrics[0].status == MetricStatus.UNHEALTHY
    assert any(issue.code == "denominator_zero" for issue in result.metrics[0].issues)


def test_example_detects_active_merchant_conflict() -> None:
    result = run_check(Path("examples/fintech/metrics"), persist=False)

    conflict_codes = {
        issue.code
        for metric in result.metrics
        for issue in metric.issues
    }
    assert "potential_metric_conflict" in conflict_codes


def test_aggregate_mode_sums_before_formula(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    (tmp_path / "data/revenue.csv").write_text(
        "date,gross,refunds,fees\n2026-05-16,100,10,5\n2026-05-17,200,20,8\n",
        encoding="utf-8",
    )
    (metrics_dir / "net_revenue.yaml").write_text(
        """
id: net_revenue
name: Net Revenue
owner: finance
description: Test aggregate metric.
entity: company
grain: daily
source:
  type: csv
  path: data/revenue.csv
  timestamp_field: date
calculation:
  mode: aggregate
  aggregate: sum
  formula: gross - refunds - fees
quality_checks:
  - type: freshness
    max_age_hours: 72
  - type: required_columns
    columns: [gross, refunds, fees]
""".strip()
        + "\n",
        encoding="utf-8",
    )

    result = run_check(metrics_dir)

    assert result.metrics[0].status == MetricStatus.HEALTHY
    assert result.metrics[0].value == 257


def test_sqlite_source_and_unique_key_check(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    db_path = tmp_path / "data/warehouse.db"
    with sqlite3.connect(db_path) as connection:
        connection.execute("create table daily_metrics (date text, numerator integer, denominator integer)")
        connection.executemany(
            "insert into daily_metrics values (?, ?, ?)",
            [("2026-05-17", 10, 20), ("2026-05-17", 11, 21)],
        )
    (metrics_dir / "sqlite_metric.yaml").write_text(
        """
id: sqlite_metric
name: SQLite Metric
owner: data
description: Test SQLite source.
entity: account
grain: daily
source:
  type: sqlite
  path: data/warehouse.db
  table: daily_metrics
  timestamp_field: date
calculation:
  numerator: numerator
  denominator: denominator
  formula: numerator / denominator
quality_checks:
  - type: freshness
    max_age_hours: 72
  - type: unique_key
    field: date
""".strip()
        + "\n",
        encoding="utf-8",
    )

    result = run_check(metrics_dir)

    assert result.metrics[0].status == MetricStatus.UNHEALTHY
    assert result.metrics[0].issues[0].code == "unique_key_duplicated"


def test_volume_change_compares_against_previous_run(tmp_path: Path) -> None:
    metrics_dir = write_metric_project(tmp_path)
    metric_path = metrics_dir / "activation_rate.yaml"
    metric_path.write_text(
        metric_path.read_text(encoding="utf-8").replace(
            "  - type: null_rate\n    field: segment\n    max_percent: 10\n",
            "  - type: null_rate\n"
            "    field: segment\n"
            "    max_percent: 10\n"
            "  - type: volume_change\n"
            "    max_percent: 10\n",
        ),
        encoding="utf-8",
    )
    run_check(metrics_dir)
    (tmp_path / "data/example.csv").write_text(
        "date,numerator,denominator,segment\n"
        "2026-05-17,10,20,organic\n"
        "2026-05-18,11,21,paid\n",
        encoding="utf-8",
    )

    result = run_check(metrics_dir)

    assert any(issue.code == "volume_change_exceeded" for issue in result.metrics[0].issues)


def test_local_diff_uses_state_without_git(tmp_path: Path) -> None:
    metrics_dir = write_metric_project(tmp_path)
    run_check(metrics_dir)
    metric_path = metrics_dir / "activation_rate.yaml"
    metric_path.write_text(
        metric_path.read_text(encoding="utf-8").replace("owner: product", "owner: growth"),
        encoding="utf-8",
    )

    diffs = diff_metrics(metrics_dir, metric_id="activation_rate")

    assert len(diffs) == 1
    assert diffs[0].has_changes
    assert "-owner: product" in diffs[0].unified_diff
    assert "+owner: growth" in diffs[0].unified_diff
