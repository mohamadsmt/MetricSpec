from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from metricspec.brief import html_brief, markdown_brief
from metricspec.checker import run_check
from metricspec.config import ConfigError, ProjectContext, resolve_project_context
from metricspec.diff import diff_metric_files, diff_metrics
from metricspec.exporter import export_html_catalog
from metricspec.models import MetricSpec, MetricStatus, ProjectCheckResult, Severity
from metricspec.parser import load_metrics
from metricspec.state import StateStore, issue_counts
from metricspec.text import slugify
from metricspec.web import create_app

app = typer.Typer(help="Local-first metrics-as-code for trusted KPIs.")
console = Console()

MetricsDir = Annotated[Path | None, typer.Option("--metrics-dir", help="Directory containing metric YAML files.")]


@app.command()
def init(
    metrics_dir: MetricsDir = None,
    with_example: Annotated[bool, typer.Option("--with-example", help="Create a small sample metric and CSV.")] = False,
) -> None:
    """Initialize a MetricSpec project."""
    metrics_dir = metrics_dir or Path("metrics")
    metrics_dir.mkdir(parents=True, exist_ok=True)
    project_root = metrics_dir.parent.resolve()
    (project_root / "metricspec.yaml").write_text(
        "version: 1\n"
        "metrics_dir: metrics\n"
        "state_dir: .metricspec\n"
        "source_env_policy: env_only\n"
        "outputs:\n"
        "  brief: dist/metricspec/brief.md\n"
        "  catalog: dist/metricspec\n"
        "ui:\n"
        "  host: 127.0.0.1\n"
        "  port: 8765\n",
        encoding="utf-8",
    )
    data_dir = project_root / "data"
    data_dir.mkdir(exist_ok=True)
    if with_example:
        (data_dir / "example.csv").write_text(
            "date,numerator,denominator,segment\n"
            "2026-05-15,42,120,organic\n"
            "2026-05-16,49,130,organic\n"
            "2026-05-17,55,140,paid\n",
            encoding="utf-8",
        )
        (metrics_dir / "activation_rate.yaml").write_text(
            _metric_yaml("activation_rate", "Activation Rate"),
            encoding="utf-8",
        )
    console.print(f"Initialized MetricSpec project at [bold]{project_root}[/bold].")


@app.command()
def new(
    name: Annotated[str, typer.Argument(help="Human-readable metric name.")],
    metrics_dir: MetricsDir = None,
    owner: Annotated[str, typer.Option("--owner", help="Metric owner.")] = "product",
) -> None:
    """Create a new metric YAML file."""
    context = resolve_context_or_exit(metrics_dir)
    metrics_dir = context.metrics_dir
    metric_id = slugify(name)
    metrics_dir.mkdir(parents=True, exist_ok=True)
    path = metrics_dir / f"{metric_id}.yaml"
    if path.exists():
        raise typer.BadParameter(f"metric already exists: {path}")
    path.write_text(_metric_yaml(metric_id, name, owner=owner), encoding="utf-8")
    console.print(f"Created [bold]{path}[/bold].")


@app.command()
def check(
    metrics_dir: MetricsDir = None,
    format: Annotated[str, typer.Option("--format", help="Output format: text or json.")] = "text",
) -> None:
    """Run metric validation and quality checks."""
    result = run_check(metrics_dir, persist=True)
    if format == "json":
        emit_json(result.model_dump(mode="json"))
        raise typer.Exit(1 if has_errors(result) else 0)
    if format != "text":
        raise typer.BadParameter("format must be text or json")
    print_check_result(result)
    raise typer.Exit(1 if has_errors(result) else 0)


@app.command()
def doctor(
    metrics_dir: MetricsDir = None,
    format: Annotated[str, typer.Option("--format", help="Output format: text or json.")] = "text",
) -> None:
    """Inspect project config, local state, metric files, and source reachability."""
    context = resolve_context_or_exit(metrics_dir)
    loaded, load_errors = load_metrics(context.metrics_dir)
    result = run_check(context.metrics_dir, persist=False)
    payload = {
        "project_root": str(context.project_root),
        "config_path": str(context.config_path) if context.config_path else None,
        "metrics_dir": str(context.metrics_dir),
        "state_dir": str(context.state_dir),
        "metrics_found": len(loaded),
        "load_errors": [str(error) for error in load_errors],
        "health_score": result.health_score,
        "debt_score": result.debt_score.score,
        "issue_counts": issue_counts(result),
    }
    if format == "json":
        emit_json(payload)
        raise typer.Exit(1 if load_errors or has_errors(result) else 0)
    if format != "text":
        raise typer.BadParameter("format must be text or json")
    console.print("[bold]MetricSpec doctor[/bold]")
    for key, value in payload.items():
        console.print(f"{key}: {value}")
    raise typer.Exit(1 if load_errors or has_errors(result) else 0)


@app.command()
def history(
    metrics_dir: MetricsDir = None,
    metric: Annotated[str | None, typer.Option("--metric", help="Show history for one metric id.")] = None,
    limit: Annotated[int, typer.Option("--limit", help="Maximum rows to show.")] = 20,
    format: Annotated[str, typer.Option("--format", help="Output format: text or json.")] = "text",
) -> None:
    """Show local run or metric history from project state."""
    context = resolve_context_or_exit(metrics_dir)
    store = StateStore(context.project_root, context.state_dir)
    rows = store.metric_history(metric, limit=limit) if metric else store.recent_runs(limit=limit)
    if format == "json":
        emit_json([dict(row) for row in rows])
        return
    if format != "text":
        raise typer.BadParameter("format must be text or json")
    table = Table(title=f"MetricSpec {'metric' if metric else 'run'} history")
    if metric:
        table.add_column("Run")
        table.add_column("Created")
        table.add_column("Status")
        table.add_column("Value")
        for row in rows:
            value = "-" if row["value"] is None else f"{row['value']:.6g}"
            table.add_row(row["run_id"], row["created_at"], row["status"], value)
    else:
        table.add_column("Run")
        table.add_column("Created")
        table.add_column("Health")
        table.add_column("Debt")
        table.add_column("Metrics dir")
        for row in rows:
            table.add_row(
                row["id"],
                row["created_at"],
                str(row["health_score"]),
                str(row["debt_score"]),
                row["metrics_dir"],
            )
    console.print(table)


@app.command()
def schema(
    format: Annotated[str, typer.Option("--format", help="Output format. Only json is supported.")] = "json",
) -> None:
    """Print the MetricSpec YAML JSON Schema."""
    if format != "json":
        raise typer.BadParameter("only json schema output is supported")
    emit_json(MetricSpec.model_json_schema())


@app.command("sample-data")
def sample_data(
    out: Annotated[Path, typer.Option("--out", help="Output project directory.")] = Path("sample-metricspec"),
    force: Annotated[bool, typer.Option("--force", help="Overwrite existing sample files.")] = False,
) -> None:
    """Create a small local sample project."""
    if out.exists() and any(out.iterdir()) and not force:
        raise typer.BadParameter(f"{out} is not empty; pass --force to write sample files")
    metrics_dir = out / "metrics"
    data_dir = out / "data"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    (out / "metricspec.yaml").write_text(
        "version: 1\nmetrics_dir: metrics\nstate_dir: .metricspec\n",
        encoding="utf-8",
    )
    (data_dir / "activation.csv").write_text(
        "date,new_users,activated_users,channel\n"
        "2026-05-15,100,31,organic\n"
        "2026-05-16,120,42,paid\n"
        "2026-05-17,140,50,partner\n",
        encoding="utf-8",
    )
    (metrics_dir / "activation_rate.yaml").write_text(
        _metric_yaml("activation_rate", "Activation Rate").replace("data/example.csv", "data/activation.csv")
        .replace("numerator: numerator", "numerator: activated_users")
        .replace("denominator: denominator", "denominator: new_users")
        .replace("field: segment", "field: channel")
        .replace("  - segment", "  - channel"),
        encoding="utf-8",
    )
    console.print(f"Wrote sample MetricSpec project to [bold]{out.resolve()}[/bold].")


@app.command()
def diff(
    metrics_dir: MetricsDir = None,
    metric: Annotated[str | None, typer.Option("--metric", help="Limit diff to one metric id.")] = None,
    against_run: Annotated[
        str | None,
        typer.Option("--against-run", help="Compare against a specific local run id."),
    ] = None,
    last: Annotated[bool, typer.Option("--last", help="Compare against the latest local snapshot.")] = False,
    from_file: Annotated[Path | None, typer.Option("--from-file", help="Left YAML file for file-to-file diff.")] = None,
    to_file: Annotated[Path | None, typer.Option("--to-file", help="Right YAML file for file-to-file diff.")] = None,
    format: Annotated[str, typer.Option("--format", help="Output format: text or json.")] = "text",
) -> None:
    """Show local metric definition changes without depending on Git."""
    _ = last
    if from_file or to_file:
        if not from_file or not to_file:
            raise typer.BadParameter("--from-file and --to-file must be used together")
        diffs = [diff_metric_files(from_file, to_file)]
    else:
        diffs = diff_metrics(metrics_dir, metric_id=metric, against_run=against_run)
    if format == "json":
        emit_json([metric_diff_payload(item) for item in diffs])
        raise typer.Exit(1 if any(item.has_changes for item in diffs) else 0)
    if format != "text":
        raise typer.BadParameter("format must be text or json")
    for item in diffs:
        console.rule(f"{item.metric_id}")
        console.print(item.unified_diff)
    raise typer.Exit(1 if any(item.has_changes for item in diffs) else 0)


@app.command()
def brief(
    metrics_dir: MetricsDir = None,
    format: Annotated[str, typer.Option("--format", help="Output format: md or html.")] = "md",
    out: Annotated[Path | None, typer.Option("--out", help="Optional output file.")] = None,
) -> None:
    """Generate an executive metric health brief."""
    result = run_check(metrics_dir, persist=True)
    if format == "md":
        content = markdown_brief(result)
    elif format == "html":
        content = html_brief(result)
    else:
        raise typer.BadParameter("format must be md or html")
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")
        console.print(f"Wrote [bold]{out}[/bold].")
    else:
        typer.echo(content)


@app.command()
def export(
    metrics_dir: MetricsDir = None,
    format: Annotated[str, typer.Option("--format", help="Export format. Only html is supported.")] = "html",
    out: Annotated[Path | None, typer.Option("--out", help="Output directory.")] = None,
) -> None:
    """Export a static metric catalog."""
    if format != "html":
        raise typer.BadParameter("only html export is supported")
    context = resolve_context_or_exit(metrics_dir)
    out = out or Path(context.config.outputs.catalog)
    result = run_check(metrics_dir, persist=True)
    index_path = export_html_catalog(result, out)
    console.print(f"Exported catalog to [bold]{index_path}[/bold].")


@app.command(name="list")
def list_metrics(
    metrics_dir: MetricsDir = None,
    owner: Annotated[str | None, typer.Option("--owner", help="Filter by owner.")] = None,
    status: Annotated[str | None, typer.Option("--status", help="Filter by health status.")] = None,
    format: Annotated[str, typer.Option("--format", help="Output format: text or json.")] = "text",
) -> None:
    """List metrics by owner or status."""
    result = run_check(metrics_dir, persist=False)
    rows = result.metrics
    if owner:
        rows = [row for row in rows if row.owner == owner]
    if status:
        rows = [row for row in rows if row.status.value == status]
    if format == "json":
        emit_json(
            [
                {
                    "metric_id": row.metric_id,
                    "name": row.name,
                    "owner": row.owner,
                    "status": row.status.value,
                    "value": row.value,
                    "issue_count": len(row.issues),
                }
                for row in rows
            ]
        )
        return
    if format != "text":
        raise typer.BadParameter("format must be text or json")
    table = Table(title="MetricSpec metrics")
    table.add_column("ID")
    table.add_column("Name")
    table.add_column("Owner")
    table.add_column("Status")
    for row in rows:
        table.add_row(row.metric_id, row.name, row.owner or "Unowned", row.status.value)
    console.print(table)


@app.command()
def web(
    metrics_dir: MetricsDir = None,
    host: Annotated[str | None, typer.Option("--host", help="Bind host.")] = None,
    port: Annotated[int | None, typer.Option("--port", help="Bind port.")] = None,
) -> None:
    """Run the local MetricSpec web UI."""
    context = resolve_context_or_exit(metrics_dir)
    uvicorn.run(
        create_app(context.metrics_dir),
        host=host or context.config.ui.host,
        port=port or context.config.ui.port,
    )


def print_check_result(result: ProjectCheckResult) -> None:
    console.print(f"Checking {len(result.metrics)} metrics...")
    for issue in result.project_issues:
        prefix = issue_prefix(issue.severity.value)
        console.print(f"{prefix} project: {issue.message}")
    for metric in result.metrics:
        prefix = {
            MetricStatus.HEALTHY: "[green][OK][/green]",
            MetricStatus.WARNING: "[yellow][WARN][/yellow]",
            MetricStatus.UNHEALTHY: "[red][FAIL][/red]",
        }[metric.status]
        if metric.issues:
            messages = "; ".join(f"{issue.code}: {issue.message}" for issue in metric.issues)
            console.print(f"{prefix} {metric.metric_id}: {messages}")
        else:
            console.print(f"{prefix} {metric.metric_id}")
    console.print()
    console.print(f"Health score: [bold]{result.health_score}/100[/bold]")
    console.print(f"Metric Debt Score: [bold]{result.debt_score.score}/100[/bold]")
    if result.debt_score.problems:
        console.print("Problems:")
        for problem in result.debt_score.problems:
            console.print(f"- {problem}")


def has_errors(result: ProjectCheckResult) -> bool:
    return any(issue.severity == Severity.ERROR for issue in result.project_issues) or any(
        metric.status == MetricStatus.UNHEALTHY for metric in result.metrics
    )


def emit_json(payload: object) -> None:
    typer.echo(json.dumps(payload, indent=2, ensure_ascii=False, default=json_default))


def json_default(value: object) -> str:
    if isinstance(value, Path):
        return str(value)
    return str(value)


def metric_diff_payload(item: object) -> dict[str, object]:
    payload = asdict(item)
    current_path = payload.get("current_path")
    if isinstance(current_path, Path):
        payload["current_path"] = str(current_path)
    return payload


def resolve_context_or_exit(metrics_dir: Path | None) -> ProjectContext:
    try:
        return resolve_project_context(metrics_dir)
    except ConfigError as exc:
        console.print(f"[red]Config error:[/red] {exc}")
        raise typer.Exit(1) from exc


def issue_prefix(severity: str) -> str:
    if severity == "error":
        return "[red][FAIL][/red]"
    if severity == "warning":
        return "[yellow][WARN][/yellow]"
    return "[blue][INFO][/blue]"


def _metric_yaml(metric_id: str, name: str, owner: str = "product") -> str:
    return (
        f"id: {metric_id}\n"
        f"name: {name}\n"
        f"owner: {owner}\n"
        "description: Describe what this metric means and how it should be used.\n"
        "entity: user\n"
        "grain: daily\n"
        "criticality: medium\n"
        "source:\n"
        "  type: csv\n"
        "  path: data/example.csv\n"
        "  timestamp_field: date\n"
        "calculation:\n"
        "  numerator: numerator\n"
        "  denominator: denominator\n"
        "  formula: numerator / denominator\n"
        "quality_checks:\n"
        "  - type: freshness\n"
        "    max_age_hours: 24\n"
        "  - type: denominator_not_zero\n"
        "  - type: null_rate\n"
        "    field: segment\n"
        "    max_percent: 20\n"
        "segments:\n"
        "  - segment\n"
        "target:\n"
        "  value: 0.5\n"
        "  direction: increase\n"
        "revisit_on: 2026-07-01\n"
    )


if __name__ == "__main__":
    app()
