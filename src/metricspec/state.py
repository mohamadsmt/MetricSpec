from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from metricspec.models import ProjectCheckResult

STATE_DIR = ".metricspec"
STATE_FILE = "state.db"
SCHEMA_VERSION = 2


class StateStore:
    def __init__(self, project_root: Path, state_dir: Path | None = None) -> None:
        self.project_root = project_root.resolve()
        self.state_dir = (state_dir or self.project_root / STATE_DIR).resolve()
        self.path = self.state_dir / STATE_FILE

    def connect(self) -> sqlite3.Connection:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        self._migrate(connection)
        return connection

    def _migrate(self, connection: sqlite3.Connection) -> None:
        connection.executescript(
            """
            create table if not exists schema_migrations (
              version integer primary key,
              applied_at text not null
            );
            create table if not exists runs (
              id text primary key,
              created_at text not null,
              metrics_dir text not null,
              health_score integer not null,
              debt_score integer not null,
              summary_json text not null
            );
            create table if not exists metric_snapshots (
              run_id text not null,
              metric_id text not null,
              file_path text not null,
              fingerprint text not null,
              yaml_text text not null,
              metric_json text not null,
              status text not null,
              issues_json text not null,
              created_at text not null,
              primary key (run_id, metric_id),
              foreign key (run_id) references runs(id)
            );
            create index if not exists idx_metric_snapshots_metric_created
              on metric_snapshots(metric_id, created_at desc);
            """
        )
        self._add_column_if_missing(connection, "runs", "project_root", "text")
        self._add_column_if_missing(connection, "runs", "state_dir", "text")
        self._add_column_if_missing(connection, "runs", "config_json", "text")
        self._add_column_if_missing(connection, "runs", "issue_counts_json", "text")
        self._add_column_if_missing(connection, "metric_snapshots", "value", "real")
        self._add_column_if_missing(connection, "metric_snapshots", "source_metadata_json", "text")
        self._add_column_if_missing(connection, "metric_snapshots", "source_preview_json", "text")
        connection.execute(
            "insert or ignore into schema_migrations (version, applied_at) values (?, ?)",
            (SCHEMA_VERSION, datetime.now(UTC).isoformat()),
        )
        connection.commit()

    def _add_column_if_missing(
        self,
        connection: sqlite3.Connection,
        table: str,
        column: str,
        column_type: str,
    ) -> None:
        columns = {row["name"] for row in connection.execute(f"pragma table_info({table})").fetchall()}
        if column not in columns:
            connection.execute(f"alter table {table} add column {column} {column_type}")

    def new_run_id(self) -> str:
        return datetime.now(UTC).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]

    def latest_snapshots(self) -> dict[str, sqlite3.Row]:
        with self.connect() as connection:
            rows = connection.execute(
                """
                select ms.*
                from metric_snapshots ms
                join (
                  select metric_id, max(created_at) as created_at
                  from metric_snapshots
                  group by metric_id
                ) latest
                on latest.metric_id = ms.metric_id and latest.created_at = ms.created_at
                """
            ).fetchall()
        return {row["metric_id"]: row for row in rows}

    def snapshot_for(self, metric_id: str, run_id: str | None = None) -> sqlite3.Row | None:
        with self.connect() as connection:
            if run_id:
                return connection.execute(
                    "select * from metric_snapshots where metric_id = ? and run_id = ?",
                    (metric_id, run_id),
                ).fetchone()
            return connection.execute(
                """
                select * from metric_snapshots
                where metric_id = ?
                order by created_at desc
                limit 1
                """,
                (metric_id,),
            ).fetchone()

    def latest_run(self) -> sqlite3.Row | None:
        with self.connect() as connection:
            return connection.execute(
                "select * from runs order by created_at desc limit 1"
            ).fetchone()

    def recent_runs(self, limit: int = 20) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                "select * from runs order by created_at desc limit ?",
                (limit,),
            ).fetchall()

    def metric_history(self, metric_id: str, limit: int = 20) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return connection.execute(
                """
                select * from metric_snapshots
                where metric_id = ?
                order by created_at desc
                limit ?
                """,
                (metric_id, limit),
            ).fetchall()

    def save_run(
        self,
        result: ProjectCheckResult,
        loaded_by_id: dict[str, tuple[Path, str, str, dict[str, Any]]],
    ) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                insert into runs (id, created_at, metrics_dir, health_score, debt_score, summary_json)
                values (?, ?, ?, ?, ?, ?)
                """,
                (
                    result.run_id,
                    result.created_at.isoformat(),
                    str(result.metrics_dir),
                    result.health_score,
                    result.debt_score.score,
                    result.model_dump_json(exclude={"metrics_dir", "project_root", "state_dir", "config_path"}),
                ),
            )
            connection.execute(
                """
                update runs
                set project_root = ?, state_dir = ?, config_json = ?, issue_counts_json = ?
                where id = ?
                """,
                (
                    str(result.project_root),
                    str(result.state_dir),
                    json.dumps(result.config_snapshot, ensure_ascii=False, default=str),
                    json.dumps(issue_counts(result), ensure_ascii=False),
                    result.run_id,
                ),
            )
            for metric_result in result.metrics:
                path, yaml_text, fingerprint, metric_json = loaded_by_id[metric_result.metric_id]
                connection.execute(
                    """
                    insert into metric_snapshots
                    (run_id, metric_id, file_path, fingerprint, yaml_text, metric_json, status, issues_json, created_at)
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        result.run_id,
                        metric_result.metric_id,
                        str(path),
                        fingerprint,
                        yaml_text,
                        json.dumps(metric_json, ensure_ascii=False, default=str),
                        metric_result.status.value,
                        json.dumps(
                            [issue.model_dump(mode="json") for issue in metric_result.issues],
                            ensure_ascii=False,
                        ),
                        result.created_at.isoformat(),
                    ),
                )
                connection.execute(
                    """
                    update metric_snapshots
                    set value = ?, source_metadata_json = ?, source_preview_json = ?
                    where run_id = ? and metric_id = ?
                    """,
                    (
                        metric_result.value,
                        metric_result.source_metadata.model_dump_json() if metric_result.source_metadata else None,
                        json.dumps(metric_result.source_preview, ensure_ascii=False, default=str),
                        result.run_id,
                        metric_result.metric_id,
                    ),
                )
            connection.commit()


def issue_counts(result: ProjectCheckResult) -> dict[str, int]:
    counts = {"error": 0, "warning": 0, "info": 0}
    for issue in result.project_issues:
        counts[issue.severity.value] += 1
    for metric in result.metrics:
        for issue in metric.issues:
            counts[issue.severity.value] += 1
    return counts
