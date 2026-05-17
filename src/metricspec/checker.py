from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from metricspec.config import resolve_project_context
from metricspec.connectors import SourceReadError, read_source
from metricspec.formula import FormulaError, evaluate_formula, validate_formula
from metricspec.models import (
    DebtScore,
    Issue,
    LoadedMetric,
    MetricCheckResult,
    MetricStatus,
    ProjectCheckResult,
    Severity,
    SourceData,
    SourceMetadata,
)
from metricspec.parser import load_metrics, metric_fingerprint
from metricspec.state import StateStore
from metricspec.text import normalize_metric_name


def run_check(metrics_dir: Path | str | None = None, persist: bool = True) -> ProjectCheckResult:
    context = resolve_project_context(metrics_dir)
    metrics_dir = context.metrics_dir
    project_root = context.project_root
    store = StateStore(project_root, context.state_dir)
    previous_snapshots = store.latest_snapshots()
    loaded, load_errors = load_metrics(metrics_dir)
    run_id = store.new_run_id()
    created_at = datetime.now(UTC)
    metric_results: list[MetricCheckResult] = []
    project_issues: list[Issue] = [
        Issue(
            severity=Severity.ERROR,
            code="load_error",
            message=error.message,
            metric_id=None,
            details={"path": str(error.path)},
        )
        for error in load_errors
    ]
    ids = [item.metric.id for item in loaded]
    for metric_id, count in Counter(ids).items():
        if count > 1:
            project_issues.append(
                Issue(
                    severity=Severity.ERROR,
                    code="duplicate_metric_id",
                    message=f"Duplicate metric id: {metric_id}",
                    details={"metric_id": metric_id},
                )
            )

    loaded_by_id: dict[str, tuple[Path, str, str, dict[str, Any]]] = {}
    for item in loaded:
        fingerprint = metric_fingerprint(item.metric)
        loaded_by_id[item.metric.id] = (
            item.path,
            item.raw_yaml,
            fingerprint,
            item.metric.model_dump(mode="json"),
        )
        result = check_metric(item, project_root, previous_snapshots.get(item.metric.id))
        previous = previous_snapshots.get(item.metric.id)
        if previous and previous["fingerprint"] != fingerprint:
            result.changed_since_last_run = True
            result.issues.append(
                Issue(
                    severity=Severity.INFO,
                    code="definition_changed",
                    message="Definition changed since the last local run.",
                    metric_id=item.metric.id,
                    remediation=(
                        "Review the definition change and confirm it was intentional "
                        "before using this metric in reporting."
                    ),
                    details={"previous_run_id": previous["run_id"]},
                )
            )
        result.status = status_from_issues(result.issues)
        metric_results.append(result)

    conflict_issues = detect_conflicts(loaded)
    project_issues.extend(conflict_issues)
    for issue in conflict_issues:
        for result in metric_results:
            if result.metric_id in issue.details.get("metric_ids", []):
                result.issues.append(issue.model_copy(update={"metric_id": result.metric_id}))
                result.status = status_from_issues(result.issues)

    debt_score = calculate_debt_score(loaded, metric_results, project_issues)
    health_score = calculate_health_score(metric_results, project_issues)
    result = ProjectCheckResult(
        run_id=run_id,
        created_at=created_at,
        metrics_dir=metrics_dir,
        project_root=project_root,
        state_dir=context.state_dir,
        config_path=context.config_path,
        config_snapshot=context.config.model_dump(mode="json"),
        metrics=metric_results,
        project_issues=project_issues,
        health_score=health_score,
        debt_score=debt_score,
    )
    if persist and not load_errors and len(ids) == len(set(ids)):
        store.save_run(result, loaded_by_id)
    return result


def check_metric(item: LoadedMetric, project_root: Path, previous_snapshot: Any | None = None) -> MetricCheckResult:
    metric = item.metric
    issues: list[Issue] = []
    if not metric.owner:
        severity = Severity.ERROR if metric.criticality.value in {"high", "board"} else Severity.WARNING
        issues.append(
            Issue(
                severity=severity,
                code="missing_owner",
                message="Metric has no owner.",
                metric_id=metric.id,
                affected_field="owner",
                remediation="Set owner to the team or person accountable for this metric.",
            )
        )
    if not metric.has_freshness_check:
        issues.append(
            Issue(
                severity=Severity.WARNING,
                code="missing_freshness_sla",
                message="Metric has no freshness SLA.",
                metric_id=metric.id,
                affected_field="quality_checks",
                remediation="Add a freshness quality check with max_age_hours.",
            )
        )
    if metric.revisit_on and metric.revisit_on < datetime.now(UTC).date():
        issues.append(
            Issue(
                severity=Severity.WARNING,
                code="review_overdue",
                message=f"Metric review date has passed: {metric.revisit_on.isoformat()}",
                metric_id=metric.id,
                affected_field="revisit_on",
                remediation="Review the metric definition and move revisit_on to the next review date.",
            )
        )

    source_data: SourceData | None = None
    source_metadata: SourceMetadata | None = None
    source_preview: list[dict[str, Any]] = []
    try:
        source_data = read_source(metric, project_root)
        source_metadata = source_data.metadata
        source_preview = source_data.rows[:10]
    except SourceReadError as exc:
        issues.append(
            Issue(
                severity=Severity.ERROR,
                code="source_unavailable",
                message=str(exc),
                metric_id=metric.id,
                affected_field="source",
                remediation="Fix the source path, query, or environment variable and rerun checks.",
            )
        )

    value: float | None = None
    if source_data is not None:
        issues.extend(validate_calculation(metric.id, metric.calculation, source_data))
        value = calculate_latest_value(metric.calculation, source_data)
        issues.extend(
            run_quality_checks(
                metric.id,
                metric.quality_checks,
                metric.calculation.denominator,
                source_data,
                value,
                previous_snapshot,
            )
        )

    return MetricCheckResult(
        metric_id=metric.id,
        name=metric.name,
        description=metric.description,
        entity=metric.entity,
        grain=metric.grain,
        owner=metric.owner,
        status=status_from_issues(issues),
        value=value,
        issues=issues,
        source_metadata=source_metadata,
        source_preview=source_preview,
        raw_yaml=item.raw_yaml,
    )


def validate_calculation(metric_id: str, calculation: Any, source_data: SourceData) -> list[Issue]:
    issues: list[Issue] = []
    names = set(source_data.columns)
    if calculation.numerator:
        names.add("numerator")
        if calculation.numerator not in source_data.columns:
            issues.append(
                Issue(
                    severity=Severity.ERROR,
                    code="missing_numerator",
                    message=f"Numerator column not found: {calculation.numerator}",
                    metric_id=metric_id,
                    affected_field="calculation.numerator",
                    remediation="Rename numerator to an existing source column or update the source query.",
                )
            )
    if calculation.denominator:
        names.add("denominator")
        if calculation.denominator not in source_data.columns:
            issues.append(
                Issue(
                    severity=Severity.ERROR,
                    code="missing_denominator",
                    message=f"Denominator column not found: {calculation.denominator}",
                    metric_id=metric_id,
                    affected_field="calculation.denominator",
                    remediation="Rename denominator to an existing source column or update the source query.",
                )
            )
    try:
        validate_formula(calculation.formula, names)
    except FormulaError as exc:
        issues.append(
            Issue(
                severity=Severity.ERROR,
                code="invalid_formula",
                message=str(exc),
                metric_id=metric_id,
                affected_field="calculation.formula",
                remediation=(
                    "Use only numeric constants, source columns, numerator, denominator, and arithmetic operators."
                ),
            )
        )
    return issues


def run_quality_checks(
    metric_id: str,
    checks: list[Any],
    denominator: str | None,
    source_data: SourceData,
    value: float | None,
    previous_snapshot: Any | None,
) -> list[Issue]:
    issues: list[Issue] = []
    for check in checks:
        if check.type == "freshness":
            age_hours = source_data.freshness_age_hours
            if source_data.max_timestamp:
                age_hours = (datetime.now(UTC) - source_data.max_timestamp).total_seconds() / 3600
            if age_hours is not None and age_hours > float(check.max_age_hours):
                issues.append(
                    Issue(
                        severity=Severity.WARNING,
                        code="stale_source",
                        message=f"Source data is {age_hours:.1f} hours old; max is {check.max_age_hours:g}.",
                        metric_id=metric_id,
                        affected_field="source.timestamp_field",
                        remediation=(
                            "Refresh the source data or adjust the freshness SLA if the cadence is intentional."
                        ),
                        details={"age_hours": age_hours, "max_age_hours": check.max_age_hours},
                    )
                )
        elif check.type == "denominator_not_zero":
            if not denominator:
                issues.append(
                    Issue(
                        severity=Severity.WARNING,
                        code="missing_denominator_for_check",
                        message="denominator_not_zero check is configured, but calculation.denominator is missing.",
                        metric_id=metric_id,
                        affected_field="calculation.denominator",
                        remediation="Set calculation.denominator or remove the denominator_not_zero check.",
                    )
                )
                continue
            zero_rows = [
                index + 1
                for index, row in enumerate(source_data.rows)
                if _as_float(row.get(denominator)) == 0
            ]
            if zero_rows:
                issues.append(
                    Issue(
                        severity=Severity.ERROR,
                        code="denominator_zero",
                        message=f"Denominator is zero in {len(zero_rows)} row(s).",
                        metric_id=metric_id,
                        affected_field=denominator,
                        sample_rows=zero_rows[:20],
                        remediation="Filter invalid rows, fix upstream data, or adjust the denominator definition.",
                        details={"rows": zero_rows[:20], "field": denominator},
                    )
                )
        elif check.type == "null_rate":
            field = check.field or ""
            if field not in source_data.columns:
                issues.append(
                    Issue(
                        severity=Severity.ERROR,
                        code="null_rate_field_missing",
                        message=f"Null-rate field not found: {field}",
                        metric_id=metric_id,
                        affected_field=field,
                        remediation="Point the null_rate check at an existing source column.",
                    )
                )
                continue
            total = max(len(source_data.rows), 1)
            nulls = sum(1 for row in source_data.rows if row.get(field) in (None, ""))
            percent = (nulls / total) * 100
            if percent > float(check.max_percent):
                issues.append(
                    Issue(
                        severity=Severity.WARNING,
                        code="null_rate_exceeded",
                        message=f"{field} null rate is {percent:.1f}%; max is {check.max_percent:g}%.",
                        metric_id=metric_id,
                        affected_field=field,
                        remediation="Investigate missing values or loosen the threshold if this null rate is expected.",
                        details={"field": field, "null_percent": percent, "max_percent": check.max_percent},
                    )
                )
        elif check.type == "min_rows":
            row_count = len(source_data.rows)
            if row_count < int(check.min_count):
                issues.append(
                    Issue(
                        severity=Severity.ERROR,
                        code="min_rows_not_met",
                        message=f"Source has {row_count} row(s); minimum is {check.min_count}.",
                        metric_id=metric_id,
                        affected_field="source",
                        remediation="Confirm the source query/path is correct and that upstream data loaded.",
                        details={"row_count": row_count, "min_count": check.min_count},
                    )
                )
        elif check.type == "accepted_range":
            if value is None:
                issues.append(
                    Issue(
                        severity=Severity.WARNING,
                        code="accepted_range_value_missing",
                        message="Accepted range check could not run because the metric value is unavailable.",
                        metric_id=metric_id,
                        affected_field="calculation.formula",
                        remediation="Fix calculation errors so the metric value can be checked.",
                    )
                )
                continue
            below = check.min_value is not None and value < float(check.min_value)
            above = check.max_value is not None and value > float(check.max_value)
            if below or above:
                issues.append(
                    Issue(
                        severity=Severity.WARNING,
                        code="accepted_range_exceeded",
                        message=f"Metric value {value:.6g} is outside the accepted range.",
                        metric_id=metric_id,
                        affected_field="calculation.formula",
                        remediation=(
                            "Investigate whether the metric moved unusually or update accepted_range thresholds."
                        ),
                        details={"value": value, "min_value": check.min_value, "max_value": check.max_value},
                    )
                )
        elif check.type == "unique_key":
            fields = check.fields or ([check.field] if check.field else [])
            missing = [field for field in fields if field not in source_data.columns]
            if missing:
                issues.append(
                    Issue(
                        severity=Severity.ERROR,
                        code="unique_key_field_missing",
                        message=f"Unique-key field(s) not found: {', '.join(missing)}",
                        metric_id=metric_id,
                        affected_field="quality_checks.unique_key",
                        remediation="Use existing source columns for the unique key.",
                        details={"missing": missing},
                    )
                )
                continue
            seen: dict[tuple[Any, ...], int] = {}
            duplicates: list[int] = []
            for index, row in enumerate(source_data.rows, start=1):
                key = tuple(row.get(field) for field in fields)
                if key in seen:
                    duplicates.append(index)
                else:
                    seen[key] = index
            if duplicates:
                issues.append(
                    Issue(
                        severity=Severity.ERROR,
                        code="unique_key_duplicated",
                        message=f"Unique key is duplicated in {len(duplicates)} row(s).",
                        metric_id=metric_id,
                        affected_field=", ".join(fields),
                        sample_rows=duplicates[:20],
                        remediation="Deduplicate the source or choose the correct grain/key columns.",
                        details={"fields": fields, "rows": duplicates[:20]},
                    )
                )
        elif check.type == "volume_change":
            previous = previous_source_metadata(previous_snapshot)
            if not previous or previous.row_count == 0:
                continue
            current_count = len(source_data.rows)
            percent = abs(current_count - previous.row_count) / previous.row_count * 100
            if percent > float(check.max_percent):
                issues.append(
                    Issue(
                        severity=Severity.WARNING,
                        code="volume_change_exceeded",
                        message=f"Row volume changed by {percent:.1f}%; max is {check.max_percent:g}%.",
                        metric_id=metric_id,
                        affected_field="source",
                        remediation="Check for partial loads, query filters, or upstream schema changes.",
                        details={
                            "current_row_count": current_count,
                            "previous_row_count": previous.row_count,
                            "change_percent": percent,
                            "max_percent": check.max_percent,
                        },
                    )
                )
        elif check.type == "required_columns":
            missing = [column for column in check.columns or [] if column not in source_data.columns]
            if missing:
                issues.append(
                    Issue(
                        severity=Severity.ERROR,
                        code="required_columns_missing",
                        message=f"Required column(s) missing: {', '.join(missing)}",
                        metric_id=metric_id,
                        affected_field="quality_checks.required_columns",
                        remediation="Update the source query/path or the required_columns check.",
                        details={"missing": missing},
                    )
                )
    return issues


def calculate_latest_value(calculation: Any, source_data: SourceData) -> float | None:
    if not source_data.rows:
        return None
    row = aggregate_row(source_data, calculation) if calculation.mode == "aggregate" else source_data.rows[-1]
    values = dict(row)
    if calculation.numerator:
        values["numerator"] = row.get(calculation.numerator)
    if calculation.denominator:
        values["denominator"] = row.get(calculation.denominator)
    try:
        return evaluate_formula(calculation.formula, values)
    except FormulaError:
        return None


def aggregate_row(source_data: SourceData, calculation: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    numeric_columns = {
        column
        for column in source_data.columns
        if any(_as_float(row.get(column)) is not None for row in source_data.rows)
    }
    for column in numeric_columns:
        values = [_as_float(row.get(column)) for row in source_data.rows]
        numbers = [value for value in values if value is not None]
        if not numbers:
            continue
        if calculation.aggregate == "avg":
            result[column] = sum(numbers) / len(numbers)
        else:
            result[column] = sum(numbers)
    return result


def previous_source_metadata(previous_snapshot: Any | None) -> SourceMetadata | None:
    if not previous_snapshot:
        return None
    raw = previous_snapshot["source_metadata_json"] if "source_metadata_json" in previous_snapshot.keys() else None
    if not raw:
        return None
    try:
        return SourceMetadata.model_validate_json(raw)
    except ValueError:
        return None


def detect_conflicts(loaded: list[LoadedMetric]) -> list[Issue]:
    groups: dict[tuple[str, str, str], list[LoadedMetric]] = defaultdict(list)
    for item in loaded:
        key = (
            normalize_metric_name(item.metric.name),
            item.metric.entity.lower(),
            item.metric.grain.lower(),
        )
        groups[key].append(item)
    issues: list[Issue] = []
    for (_name, entity, grain), items in groups.items():
        if len(items) < 2:
            continue
        formulas = {item.metric.calculation.formula for item in items}
        numerators = {item.metric.calculation.numerator for item in items}
        descriptions = {item.metric.description for item in items}
        if len(formulas) == 1 and len(numerators) == 1 and len(descriptions) == 1:
            continue
        metric_ids = [item.metric.id for item in items]
        issues.append(
            Issue(
                severity=Severity.WARNING,
                code="potential_metric_conflict",
                message=(
                    f"Potential metric conflict across {len(items)} metrics "
                    f"with similar name, entity={entity}, grain={grain}."
                ),
                remediation="Define one canonical metric, then mark alternatives as derived or deprecated.",
                details={"metric_ids": metric_ids},
            )
        )
    return issues


def calculate_debt_score(
    loaded: list[LoadedMetric],
    metric_results: list[MetricCheckResult],
    project_issues: list[Issue],
) -> DebtScore:
    problems: list[str] = []
    missing_owner = sum(1 for item in loaded if not item.metric.owner)
    missing_freshness = sum(1 for item in loaded if not item.metric.has_freshness_check)
    overdue = sum(1 for item in loaded if item.metric.revisit_on and item.metric.revisit_on < datetime.now(UTC).date())
    unhealthy = sum(1 for result in metric_results if result.status == MetricStatus.UNHEALTHY)
    warnings = sum(1 for result in metric_results for issue in result.issues if issue.severity == Severity.WARNING)
    conflicts = sum(1 for issue in project_issues if issue.code == "potential_metric_conflict")
    changed = sum(1 for result in metric_results if result.changed_since_last_run)

    breakdown = {
        "missing_owner": missing_owner,
        "missing_freshness": missing_freshness,
        "overdue": overdue,
        "conflicts": conflicts,
        "changed": changed,
        "unhealthy": unhealthy,
        "warnings": warnings,
        "project_errors": len([issue for issue in project_issues if issue.severity == Severity.ERROR]),
    }
    if missing_owner:
        problems.append(f"{missing_owner} metric(s) have no owner")
    if missing_freshness:
        problems.append(f"{missing_freshness} metric(s) have no freshness SLA")
    if overdue:
        problems.append(f"{overdue} metric(s) are past their review date")
    if conflicts:
        problems.append(f"{conflicts} potential metric conflict(s) detected")
    if changed:
        problems.append(f"{changed} metric definition(s) changed since the last local run")
    if unhealthy:
        problems.append(f"{unhealthy} metric(s) are unhealthy")
    if warnings:
        problems.append(f"{warnings} warning(s) need review")

    penalty = (
        missing_owner * 12
        + missing_freshness * 8
        + overdue * 8
        + conflicts * 10
        + changed * 5
        + unhealthy * 12
        + warnings * 3
        + len([issue for issue in project_issues if issue.severity == Severity.ERROR]) * 15
    )
    return DebtScore(score=max(0, 100 - penalty), problems=problems, breakdown=breakdown)


def calculate_health_score(metric_results: list[MetricCheckResult], project_issues: list[Issue]) -> int:
    if not metric_results and project_issues:
        return 0
    total = max(len(metric_results), 1) * 100
    penalty = 0
    for result in metric_results:
        for issue in result.issues:
            if issue.severity == Severity.ERROR:
                penalty += 40
            elif issue.severity == Severity.WARNING:
                penalty += 20
            else:
                penalty += 5
    for issue in project_issues:
        if issue.severity == Severity.ERROR:
            penalty += 35
        elif issue.severity == Severity.WARNING:
            penalty += 15
    return max(0, round(((total - penalty) / total) * 100))


def status_from_issues(issues: list[Issue]) -> MetricStatus:
    if any(issue.severity == Severity.ERROR for issue in issues):
        return MetricStatus.UNHEALTHY
    if any(issue.severity == Severity.WARNING for issue in issues):
        return MetricStatus.WARNING
    return MetricStatus.HEALTHY


def _as_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
