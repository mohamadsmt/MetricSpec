import json
from pathlib import Path

from typer.testing import CliRunner

from metricspec.cli import app

runner = CliRunner()


def test_cli_check_json_on_example() -> None:
    result = runner.invoke(
        app,
        ["check", "--metrics-dir", "examples/fintech/metrics", "--format", "json"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["health_score"] == 92
    assert any(metric["metric_id"] == "activation_rate" for metric in payload["metrics"])


def test_cli_init_and_new(tmp_path: Path) -> None:
    with runner.isolated_filesystem(temp_dir=tmp_path):
        init_result = runner.invoke(app, ["init", "--with-example"])
        new_result = runner.invoke(app, ["new", "Net Revenue", "--owner", "finance"])

        assert init_result.exit_code == 0
        assert new_result.exit_code == 0
        assert Path("metrics/activation_rate.yaml").exists()
        assert Path("metrics/net_revenue.yaml").exists()


def test_cli_brief_and_export(tmp_path: Path) -> None:
    brief_path = tmp_path / "brief.md"
    export_dir = tmp_path / "catalog"

    brief_result = runner.invoke(
        app,
        ["brief", "--metrics-dir", "examples/fintech/metrics", "--format", "md", "--out", str(brief_path)],
    )
    export_result = runner.invoke(
        app,
        ["export", "--metrics-dir", "examples/fintech/metrics", "--format", "html", "--out", str(export_dir)],
    )

    assert brief_result.exit_code == 0
    assert export_result.exit_code == 0
    assert "Metric health brief" in brief_path.read_text(encoding="utf-8")
    assert (export_dir / "index.html").exists()


def test_cli_doctor_history_and_schema() -> None:
    check_result = runner.invoke(app, ["check", "--metrics-dir", "examples/fintech/metrics"])
    doctor_result = runner.invoke(app, ["doctor", "--metrics-dir", "examples/fintech/metrics", "--format", "json"])
    history_result = runner.invoke(app, ["history", "--metrics-dir", "examples/fintech/metrics", "--format", "json"])
    schema_result = runner.invoke(app, ["schema", "--format", "json"])

    assert check_result.exit_code == 0
    assert doctor_result.exit_code == 0
    assert json.loads(doctor_result.stdout)["metrics_found"] == 9
    assert history_result.exit_code == 0
    assert json.loads(history_result.stdout)
    assert schema_result.exit_code == 0
    assert json.loads(schema_result.stdout)["title"] == "MetricSpec"


def test_cli_diff_and_list_json() -> None:
    check_result = runner.invoke(app, ["check", "--metrics-dir", "examples/fintech/metrics"])
    diff_result = runner.invoke(
        app,
        ["diff", "--metrics-dir", "examples/fintech/metrics", "--last", "--format", "json"],
    )
    list_result = runner.invoke(
        app,
        ["list", "--metrics-dir", "examples/fintech/metrics", "--status", "warning", "--format", "json"],
    )

    assert check_result.exit_code == 0
    assert diff_result.exit_code == 0
    assert all(not item["has_changes"] for item in json.loads(diff_result.stdout))
    assert list_result.exit_code == 0
    rows = json.loads(list_result.stdout)
    assert rows
    assert all(row["status"] == "warning" for row in rows)


def test_cli_sample_data(tmp_path: Path) -> None:
    out = tmp_path / "sample"

    result = runner.invoke(app, ["sample-data", "--out", str(out)])

    assert result.exit_code == 0
    assert (out / "metricspec.yaml").exists()
    assert (out / "metrics/activation_rate.yaml").exists()
