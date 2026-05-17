from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from metricspec.models import LoadedMetric, MetricSpec


class MetricLoadError(Exception):
    def __init__(self, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


def load_metric_file(path: Path) -> LoadedMetric:
    raw_yaml = path.read_text(encoding="utf-8")
    try:
        payload = yaml.safe_load(raw_yaml) or {}
    except yaml.YAMLError as exc:
        raise MetricLoadError(path, f"invalid YAML: {exc}") from exc
    if not isinstance(payload, dict):
        raise MetricLoadError(path, "metric file must contain a YAML mapping")
    try:
        metric = MetricSpec.model_validate(payload)
    except ValidationError as exc:
        raise MetricLoadError(path, str(exc)) from exc
    return LoadedMetric(metric=metric, path=path, raw_yaml=raw_yaml)


def load_metrics(metrics_dir: Path) -> tuple[list[LoadedMetric], list[MetricLoadError]]:
    metrics: list[LoadedMetric] = []
    errors: list[MetricLoadError] = []
    if not metrics_dir.exists():
        return metrics, [MetricLoadError(metrics_dir, "metrics directory does not exist")]
    for path in sorted(metrics_dir.glob("**/*.y*ml")):
        try:
            metrics.append(load_metric_file(path))
        except MetricLoadError as exc:
            errors.append(exc)
    return metrics, errors


def metric_fingerprint(payload: dict[str, Any] | MetricSpec | str) -> str:
    if isinstance(payload, MetricSpec):
        serialized = payload.model_dump_json(exclude_none=True, exclude_defaults=False)
    elif isinstance(payload, str):
        serialized = payload
    else:
        serialized = yaml.safe_dump(payload, sort_keys=True, allow_unicode=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
