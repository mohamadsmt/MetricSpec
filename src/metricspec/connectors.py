from __future__ import annotations

import csv
import os
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from metricspec.models import MetricSpec, SourceData, SourceMetadata, SourceType


class SourceReadError(Exception):
    pass


IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def resolve_source_path(project_root: Path, raw_path: str | None) -> Path:
    if not raw_path:
        raise SourceReadError("source path is required")
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = project_root / path
    return path.resolve()


def read_source(metric: MetricSpec, project_root: Path) -> SourceData:
    if metric.source.type == SourceType.CSV:
        return read_csv_source(metric, project_root)
    if metric.source.type == SourceType.SQLITE:
        return read_sqlite_source(metric, project_root)
    if metric.source.type == SourceType.POSTGRES:
        return read_postgres_source(metric)
    raise SourceReadError(f"unsupported source type: {metric.source.type}")


def read_csv_source(metric: MetricSpec, project_root: Path) -> SourceData:
    path = resolve_source_path(project_root, metric.source.path)
    if not path.exists():
        raise SourceReadError(f"source file does not exist: {path}")
    try:
        with duckdb.connect(":memory:") as connection:
            rows = connection.execute(
                "select * from read_csv_auto(?, header=true)",
                [str(path)],
            ).fetchall()
            columns = [column[0] for column in connection.description or []]
    except Exception:
        # Fall back to the standard library for tiny or unusual CSV files while keeping DuckDB as the primary path.
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            dict_rows = list(reader)
            metadata = _metadata(
                metric,
                dict_rows,
                reader.fieldnames or [],
                path,
                _file_age_hours(path),
                _max_timestamp(dict_rows, metric.source.timestamp_field),
            )
            return SourceData(
                rows=dict_rows,
                columns=reader.fieldnames or [],
                source_path=path,
                freshness_age_hours=metadata.freshness_age_hours,
                max_timestamp=metadata.max_timestamp,
                metadata=metadata,
            )

    dict_rows = [dict(zip(columns, row, strict=True)) for row in rows]
    metadata = _metadata(
        metric,
        dict_rows,
        columns,
        path,
        _file_age_hours(path),
        _max_timestamp(dict_rows, metric.source.timestamp_field),
    )
    return SourceData(
        rows=dict_rows,
        columns=columns,
        source_path=path,
        freshness_age_hours=metadata.freshness_age_hours,
        max_timestamp=metadata.max_timestamp,
        metadata=metadata,
    )


def read_sqlite_source(metric: MetricSpec, project_root: Path) -> SourceData:
    path = resolve_source_path(project_root, metric.source.path)
    if not path.exists():
        raise SourceReadError(f"sqlite database does not exist: {path}")
    query = _safe_sql_query(metric.source.query, metric.source.table)
    try:
        with sqlite3.connect(path) as connection:
            connection.row_factory = sqlite3.Row
            rows = [dict(row) for row in connection.execute(query).fetchall()]
    except sqlite3.Error as exc:
        raise SourceReadError(f"sqlite read failed: {exc}") from exc
    columns = list(rows[0].keys()) if rows else []
    metadata = _metadata(
        metric,
        rows,
        columns,
        path,
        _file_age_hours(path),
        _max_timestamp(rows, metric.source.timestamp_field),
    )
    return SourceData(
        rows=rows,
        columns=columns,
        source_path=path,
        freshness_age_hours=metadata.freshness_age_hours,
        max_timestamp=metadata.max_timestamp,
        metadata=metadata,
    )


def read_postgres_source(metric: MetricSpec) -> SourceData:
    dsn = os.environ.get(metric.source.dsn_env or "")
    if not dsn:
        raise SourceReadError(f"environment variable is not set: {metric.source.dsn_env}")
    query = _safe_sql_query(metric.source.query, metric.source.table)
    try:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(dsn, row_factory=dict_row) as connection:
            with connection.cursor() as cursor:
                cursor.execute(query)
                rows = list(cursor.fetchall())
    except Exception as exc:
        raise SourceReadError(f"postgres read failed: {exc}") from exc
    columns = list(rows[0].keys()) if rows else []
    metadata = _metadata(metric, rows, columns, None, None, _max_timestamp(rows, metric.source.timestamp_field))
    return SourceData(
        rows=rows,
        columns=columns,
        max_timestamp=metadata.max_timestamp,
        metadata=metadata,
    )


def _safe_sql_query(query: str | None, table: str | None) -> str:
    if query:
        cleaned = query.strip().rstrip(";")
        if not cleaned.lower().startswith("select"):
            raise SourceReadError("only SELECT queries are allowed")
        return cleaned
    if not table:
        raise SourceReadError("table or query is required")
    if not IDENTIFIER_RE.match(table):
        raise SourceReadError("table names may only contain letters, numbers, underscores, and dots")
    return f"select * from {table}"


def _file_age_hours(path: Path) -> float:
    modified_at = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
    return (datetime.now(UTC) - modified_at).total_seconds() / 3600


def _max_timestamp(rows: list[dict[str, Any]], field: str | None) -> datetime | None:
    if not field or not rows:
        return None
    values: list[datetime] = []
    for row in rows:
        value = row.get(field)
        if value in (None, ""):
            continue
        if isinstance(value, datetime):
            values.append(value if value.tzinfo else value.replace(tzinfo=UTC))
            continue
        parsed = _parse_datetime(str(value))
        if parsed:
            values.append(parsed)
    return max(values) if values else None


def _parse_datetime(value: str) -> datetime | None:
    candidates = [value, value.replace("Z", "+00:00")]
    for candidate in candidates:
        try:
            parsed = datetime.fromisoformat(candidate)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _metadata(
    metric: MetricSpec,
    rows: list[dict[str, Any]],
    columns: list[str],
    path: Path | None,
    freshness_age_hours: float | None,
    max_timestamp: datetime | None,
) -> SourceMetadata:
    return SourceMetadata(
        type=metric.source.type,
        path=str(path) if path else None,
        table=metric.source.table,
        query=metric.source.query,
        row_count=len(rows),
        columns=columns,
        freshness_age_hours=freshness_age_hours,
        max_timestamp=max_timestamp,
    )
