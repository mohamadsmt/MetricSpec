from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

CONFIG_FILE = "metricspec.yaml"


class OutputConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief: str = "dist/metricspec/brief.md"
    catalog: str = "dist/metricspec"


class UIConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8765


class ProjectConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    metrics_dir: str = "metrics"
    state_dir: str = ".metricspec"
    source_env_policy: Literal["env_only"] = "env_only"
    outputs: OutputConfig = Field(default_factory=OutputConfig)
    ui: UIConfig = Field(default_factory=UIConfig)


class ProjectContext(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    project_root: Path
    config_path: Path | None
    config: ProjectConfig
    metrics_dir: Path
    state_dir: Path


class ConfigError(Exception):
    pass


def resolve_project_context(metrics_dir: Path | str | None = None, start: Path | None = None) -> ProjectContext:
    start = (start or Path.cwd()).resolve()
    if metrics_dir is not None:
        resolved_metrics_dir = Path(metrics_dir).expanduser()
        if not resolved_metrics_dir.is_absolute():
            resolved_metrics_dir = (start / resolved_metrics_dir).resolve()
        else:
            resolved_metrics_dir = resolved_metrics_dir.resolve()
        config_path = find_config_path(resolved_metrics_dir)
        config_root = config_path.parent if config_path else None
        config = load_project_config(config_path) if config_path else ProjectConfig()
        project_root = config_root or infer_project_root_from_metrics_dir(resolved_metrics_dir)
    else:
        config_path = find_config_path(start)
        config_root = config_path.parent if config_path else None
        config = load_project_config(config_path) if config_path else ProjectConfig()
        project_root = config_root or start
        resolved_metrics_dir = resolve_project_path(project_root, config.metrics_dir)

    state_dir = resolve_project_path(project_root, config.state_dir)
    return ProjectContext(
        project_root=project_root.resolve(),
        config_path=config_path,
        config=config,
        metrics_dir=resolved_metrics_dir.resolve(),
        state_dir=state_dir.resolve(),
    )


def find_config_path(start: Path) -> Path | None:
    current = start if start.is_dir() else start.parent
    for candidate in [current, *current.parents]:
        path = candidate / CONFIG_FILE
        if path.exists():
            return path.resolve()
    return None


def load_project_config(path: Path) -> ProjectConfig:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(payload, dict):
            raise ConfigError(f"{path}: config must be a YAML mapping")
        return ProjectConfig.model_validate(payload)
    except ValidationError as exc:
        raise ConfigError(f"{path}: invalid config: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc


def resolve_project_path(project_root: Path, value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = project_root / path
    return path.resolve()


def infer_project_root_from_metrics_dir(metrics_dir: Path) -> Path:
    if metrics_dir.name == "metrics":
        return metrics_dir.parent.resolve()
    return Path.cwd().resolve()
