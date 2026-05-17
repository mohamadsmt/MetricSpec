from pathlib import Path

from metricspec.config import ProjectConfig, resolve_project_context


def test_project_context_uses_config_defaults(tmp_path: Path) -> None:
    (tmp_path / "specs").mkdir()
    (tmp_path / "metricspec.yaml").write_text(
        """
version: 1
metrics_dir: specs
state_dir: .state/metricspec
outputs:
  brief: reports/brief.md
  catalog: reports/catalog
ui:
  host: 127.0.0.1
  port: 9999
""".strip()
        + "\n",
        encoding="utf-8",
    )

    context = resolve_project_context(start=tmp_path)

    assert context.config == ProjectConfig(
        metrics_dir="specs",
        state_dir=".state/metricspec",
        outputs={"brief": "reports/brief.md", "catalog": "reports/catalog"},
        ui={"host": "127.0.0.1", "port": 9999},
    )
    assert context.metrics_dir == tmp_path / "specs"
    assert context.state_dir == tmp_path / ".state/metricspec"


def test_metrics_dir_override_infers_project_root_from_metrics_parent() -> None:
    context = resolve_project_context(Path("examples/fintech/metrics"))

    assert context.project_root.name == "fintech"
    assert context.config_path and context.config_path.name == "metricspec.yaml"
