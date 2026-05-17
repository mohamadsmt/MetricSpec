from pathlib import Path

from metricspec.parser import load_metric_file, load_metrics


def test_load_example_metric() -> None:
    metric = load_metric_file(Path("examples/fintech/metrics/activation_rate.yaml")).metric
    assert metric.id == "activation_rate"
    assert metric.source.type.value == "csv"
    assert metric.has_freshness_check


def test_load_metrics_reports_schema_errors(tmp_path: Path) -> None:
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir()
    (metrics_dir / "bad.yaml").write_text("id: Bad ID\nname: Bad\n", encoding="utf-8")

    metrics, errors = load_metrics(metrics_dir)

    assert metrics == []
    assert len(errors) == 1
    assert "id must use lowercase" in errors[0].message
