from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

from metricspec.config import resolve_project_context
from metricspec.parser import load_metrics
from metricspec.state import StateStore


@dataclass(frozen=True)
class MetricDiff:
    metric_id: str
    previous_run_id: str | None
    current_path: Path | None
    has_changes: bool
    unified_diff: str


def diff_metrics(
    metrics_dir: Path | str | None,
    metric_id: str | None = None,
    against_run: str | None = None,
) -> list[MetricDiff]:
    context = resolve_project_context(metrics_dir)
    metrics_dir = context.metrics_dir
    store = StateStore(context.project_root, context.state_dir)
    loaded, errors = load_metrics(metrics_dir)
    if errors:
        return [
            MetricDiff(
                metric_id="load_error",
                previous_run_id=None,
                current_path=error.path,
                has_changes=True,
                unified_diff=error.message,
            )
            for error in errors
        ]
    current = {item.metric.id: item for item in loaded}
    metric_ids = [metric_id] if metric_id else sorted(current)
    diffs: list[MetricDiff] = []
    for current_metric_id in metric_ids:
        item = current.get(current_metric_id)
        snapshot = store.snapshot_for(current_metric_id, run_id=against_run)
        if not item:
            diffs.append(
                MetricDiff(
                    metric_id=current_metric_id,
                    previous_run_id=snapshot["run_id"] if snapshot else None,
                    current_path=None,
                    has_changes=True,
                    unified_diff=f"Metric is not present in the current registry: {current_metric_id}",
                )
            )
            continue
        if not snapshot:
            diffs.append(
                MetricDiff(
                    metric_id=current_metric_id,
                    previous_run_id=None,
                    current_path=item.path,
                    has_changes=True,
                    unified_diff="No local baseline snapshot is available. Run `metricspec check` first.",
                )
            )
            continue
        previous_yaml = snapshot["yaml_text"].splitlines(keepends=True)
        current_yaml = item.raw_yaml.splitlines(keepends=True)
        unified = "".join(
            difflib.unified_diff(
                previous_yaml,
                current_yaml,
                fromfile=f"{current_metric_id}@{snapshot['run_id']}",
                tofile=str(item.path),
            )
        )
        diffs.append(
            MetricDiff(
                metric_id=current_metric_id,
                previous_run_id=snapshot["run_id"],
                current_path=item.path,
                has_changes=bool(unified),
                unified_diff=unified or "No changes.",
            )
        )
    return diffs


def diff_metric_files(left: Path | str, right: Path | str) -> MetricDiff:
    left_path = Path(left).resolve()
    right_path = Path(right).resolve()
    left_text = left_path.read_text(encoding="utf-8").splitlines(keepends=True)
    right_text = right_path.read_text(encoding="utf-8").splitlines(keepends=True)
    unified = "".join(
        difflib.unified_diff(
            left_text,
            right_text,
            fromfile=str(left_path),
            tofile=str(right_path),
        )
    )
    return MetricDiff(
        metric_id=right_path.stem,
        previous_run_id=None,
        current_path=right_path,
        has_changes=bool(unified),
        unified_diff=unified or "No changes.",
    )
