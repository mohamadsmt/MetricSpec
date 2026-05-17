from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class MetricStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    UNHEALTHY = "unhealthy"


class SourceType(StrEnum):
    CSV = "csv"
    SQLITE = "sqlite"
    POSTGRES = "postgres"


class Criticality(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    BOARD = "board"


class MetricLifecycle(StrEnum):
    ACTIVE = "active"
    DRAFT = "draft"
    DEPRECATED = "deprecated"


class SourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: SourceType
    path: str | None = None
    table: str | None = None
    query: str | None = None
    dsn_env: str | None = None
    timestamp_field: str | None = None

    @model_validator(mode="after")
    def validate_source_shape(self) -> SourceSpec:
        if self.type in {SourceType.CSV, SourceType.SQLITE} and not self.path:
            raise ValueError(f"{self.type.value} sources require path")
        if self.type == SourceType.POSTGRES and not self.dsn_env:
            raise ValueError("postgres sources require dsn_env")
        if self.type in {SourceType.SQLITE, SourceType.POSTGRES} and not (self.table or self.query):
            raise ValueError(f"{self.type.value} sources require table or query")
        return self


class CalculationSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["latest_row", "aggregate"] = "latest_row"
    aggregate: Literal["sum", "avg"] = "sum"
    numerator: str | None = None
    denominator: str | None = None
    formula: str

    @field_validator("formula")
    @classmethod
    def formula_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("formula cannot be empty")
        return value.strip()


class QualityCheckSpec(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal[
        "freshness",
        "denominator_not_zero",
        "null_rate",
        "min_rows",
        "accepted_range",
        "unique_key",
        "volume_change",
        "required_columns",
    ]
    max_age_hours: float | None = None
    field: str | None = None
    fields: list[str] | None = None
    columns: list[str] | None = None
    max_percent: float | None = None
    min_count: int | None = None
    min_value: float | None = None
    max_value: float | None = None

    @model_validator(mode="after")
    def validate_check_shape(self) -> QualityCheckSpec:
        if self.type == "freshness" and self.max_age_hours is None:
            raise ValueError("freshness checks require max_age_hours")
        if self.type == "null_rate":
            if not self.field:
                raise ValueError("null_rate checks require field")
            if self.max_percent is None:
                raise ValueError("null_rate checks require max_percent")
        if self.type == "min_rows" and self.min_count is None:
            raise ValueError("min_rows checks require min_count")
        if self.type == "accepted_range" and self.min_value is None and self.max_value is None:
            raise ValueError("accepted_range checks require min_value or max_value")
        if self.type == "unique_key" and not (self.field or self.fields):
            raise ValueError("unique_key checks require field or fields")
        if self.type == "volume_change" and self.max_percent is None:
            raise ValueError("volume_change checks require max_percent")
        if self.type == "required_columns" and not self.columns:
            raise ValueError("required_columns checks require columns")
        return self


class TargetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: float
    direction: Literal["increase", "decrease", "maintain"] = "increase"


class MetricSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    owner: str | None = None
    description: str = ""
    entity: str
    grain: str
    source: SourceSpec
    calculation: CalculationSpec
    quality_checks: list[QualityCheckSpec] = Field(default_factory=list)
    segments: list[str] = Field(default_factory=list)
    target: TargetSpec | None = None
    revisit_on: date | None = None
    criticality: Criticality = Criticality.MEDIUM
    status: MetricLifecycle = MetricLifecycle.ACTIVE

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("id cannot be empty")
        allowed = set("abcdefghijklmnopqrstuvwxyz0123456789_-.")
        if any(char not in allowed for char in value):
            raise ValueError("id must use lowercase letters, numbers, underscores, dashes, or dots")
        return value

    @field_validator("name", "entity", "grain")
    @classmethod
    def required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("field cannot be empty")
        return value

    @property
    def has_freshness_check(self) -> bool:
        return any(check.type == "freshness" for check in self.quality_checks)


class LoadedMetric(BaseModel):
    metric: MetricSpec
    path: Path
    raw_yaml: str

    model_config = ConfigDict(arbitrary_types_allowed=True)


class SourceMetadata(BaseModel):
    type: SourceType
    path: str | None = None
    table: str | None = None
    query: str | None = None
    row_count: int
    columns: list[str]
    freshness_age_hours: float | None = None
    max_timestamp: datetime | None = None


class SourceData(BaseModel):
    rows: list[dict[str, Any]]
    columns: list[str]
    source_path: Path | None = None
    freshness_age_hours: float | None = None
    max_timestamp: datetime | None = None
    metadata: SourceMetadata | None = None

    model_config = ConfigDict(arbitrary_types_allowed=True)


class Issue(BaseModel):
    severity: Severity
    code: str
    message: str
    metric_id: str | None = None
    affected_field: str | None = None
    sample_rows: list[int] = Field(default_factory=list)
    remediation: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class MetricCheckResult(BaseModel):
    metric_id: str
    name: str
    description: str = ""
    entity: str
    grain: str
    owner: str | None
    status: MetricStatus
    value: float | None = None
    issues: list[Issue] = Field(default_factory=list)
    changed_since_last_run: bool = False
    source_metadata: SourceMetadata | None = None
    source_preview: list[dict[str, Any]] = Field(default_factory=list)
    raw_yaml: str | None = None


class DebtScore(BaseModel):
    score: int
    problems: list[str]
    breakdown: dict[str, int] = Field(default_factory=dict)


class ProjectCheckResult(BaseModel):
    run_id: str
    created_at: datetime
    metrics_dir: Path
    project_root: Path
    state_dir: Path
    config_path: Path | None = None
    config_snapshot: dict[str, Any] = Field(default_factory=dict)
    metrics: list[MetricCheckResult]
    project_issues: list[Issue] = Field(default_factory=list)
    health_score: int
    debt_score: DebtScore

    model_config = ConfigDict(arbitrary_types_allowed=True)

    @property
    def passed_count(self) -> int:
        return sum(1 for metric in self.metrics if metric.status == MetricStatus.HEALTHY)

    @property
    def warning_count(self) -> int:
        return sum(1 for metric in self.metrics if metric.status == MetricStatus.WARNING)

    @property
    def unhealthy_count(self) -> int:
        return sum(1 for metric in self.metrics if metric.status == MetricStatus.UNHEALTHY)
