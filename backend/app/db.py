import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.services.evidence_validator import ReleaseReport


def save_assessment_history(report: ReleaseReport, db_path: Path) -> None:
    """Persist assessment run summary in SQLite (run history only, never Jira cache)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS assessment_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                project_key TEXT NOT NULL,
                dataset_scope TEXT NOT NULL,
                target_release TEXT NOT NULL,
                overall_decision TEXT NOT NULL,
                execution_time_seconds REAL NOT NULL,
                report_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO assessment_runs (
                created_at, project_key, dataset_scope, target_release,
                overall_decision, execution_time_seconds, report_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                report.project_key,
                report.dataset_scope,
                report.target_release,
                report.overall_decision,
                report.execution_time_seconds,
                report.model_dump_json(),
            ),
        )
        conn.commit()


def list_assessment_history(db_path: Path, limit: int = 20) -> list[dict]:
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'assessment_runs'").fetchone() is None:
            return []
        rows = conn.execute(
            """
            SELECT id, created_at, project_key, dataset_scope, target_release,
                   overall_decision, execution_time_seconds
            FROM assessment_runs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
