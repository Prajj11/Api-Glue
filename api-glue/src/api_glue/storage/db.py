"""SQLite storage with WAL, foreign keys, versioned migrations, and short transactions."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from api_glue.config import Settings

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS integrations (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            active_version_id TEXT,
            enabled INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS workflow_versions (
            id TEXT PRIMARY KEY,
            integration_id TEXT NOT NULL REFERENCES integrations(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            prompt TEXT NOT NULL,
            plan_json TEXT NOT NULL,
            plan_hash TEXT NOT NULL,
            approved_at TEXT,
            approval_scope_json TEXT,
            previewed_at TEXT,
            preview_json TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(integration_id, version)
        );

        CREATE TABLE IF NOT EXISTS webhook_events (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            delivery_id TEXT NOT NULL,
            repository_id INTEGER,
            action TEXT,
            issue_id INTEGER,
            issue_number INTEGER,
            payload_digest TEXT NOT NULL,
            normalized_json TEXT,
            received_at TEXT NOT NULL,
            status TEXT NOT NULL,
            rejection_reason TEXT,
            fault TEXT,
            UNIQUE(provider, delivery_id)
        );

        CREATE TABLE IF NOT EXISTS execution_runs (
            id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL REFERENCES webhook_events(id) ON DELETE CASCADE,
            integration_id TEXT NOT NULL REFERENCES integrations(id),
            version_id TEXT NOT NULL REFERENCES workflow_versions(id),
            mode TEXT NOT NULL,
            state TEXT NOT NULL,
            decision_json TEXT,
            review_resolution TEXT,
            business_key TEXT,
            lease_until TEXT,
            next_attempt_at TEXT,
            fault TEXT,
            error_code TEXT,
            error_detail TEXT,
            version INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_business_key
            ON execution_runs(business_key)
            WHERE business_key IS NOT NULL;

        CREATE TABLE IF NOT EXISTS execution_steps (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES execution_runs(id) ON DELETE CASCADE,
            step_key TEXT NOT NULL,
            operation TEXT NOT NULL,
            effect_key TEXT NOT NULL,
            destination_alias TEXT,
            state TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TEXT,
            receipt_json TEXT,
            intent_json TEXT,
            last_error_code TEXT,
            last_error_detail TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(run_id, step_key)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_steps_effect_key
            ON execution_steps(effect_key)
            WHERE effect_key != '';

        CREATE TABLE IF NOT EXISTS repair_attempts (
            id TEXT PRIMARY KEY,
            step_id TEXT NOT NULL REFERENCES execution_steps(id) ON DELETE CASCADE,
            run_id TEXT NOT NULL REFERENCES execution_runs(id) ON DELETE CASCADE,
            proposed_patch_json TEXT NOT NULL,
            approved_by TEXT NOT NULL,
            before_hash TEXT NOT NULL,
            after_hash TEXT NOT NULL,
            outcome TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS generated_artifacts (
            id TEXT PRIMARY KEY,
            version_id TEXT NOT NULL REFERENCES workflow_versions(id) ON DELETE CASCADE,
            manifest_hash TEXT NOT NULL,
            runtime_version TEXT NOT NULL,
            created_at TEXT NOT NULL,
            test_status TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT,
            step_id TEXT,
            event_type TEXT NOT NULL,
            transport TEXT NOT NULL,
            safe_metadata_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
    ),
    (
        2,
        """
        CREATE TABLE IF NOT EXISTS fixture_records (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            kind TEXT NOT NULL,
            marker TEXT,
            payload_json TEXT NOT NULL,
            url TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS fixture_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL,
            operation TEXT NOT NULL,
            run_id TEXT,
            step_id TEXT,
            outcome TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS model_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            provider TEXT NOT NULL,
            model_id TEXT NOT NULL,
            success INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS capability_probes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation TEXT NOT NULL,
            provider TEXT NOT NULL,
            transport TEXT NOT NULL,
            status TEXT NOT NULL,
            capability_id TEXT,
            schema_version TEXT,
            allowed_account_alias TEXT,
            last_probe_at TEXT NOT NULL,
            duration_ms INTEGER,
            response_class TEXT,
            sanitized_receipt_json TEXT,
            detail TEXT
        );
        """,
    ),
    (
        3,
        """
        ALTER TABLE capability_probes ADD COLUMN required_permission TEXT;
        ALTER TABLE capability_probes ADD COLUMN next_action TEXT;
        """,
    ),
]


def new_id() -> str:
    """Return a new UUID string."""
    return str(uuid4())


def utc_now() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def utc_after(seconds: float) -> str:
    """Return a UTC time offset by the given seconds."""
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()


def _connect(path: Path | str) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    if str(db_path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def init_db(path: Path | str) -> None:
    """Apply pending migrations idempotently; safe to call on every startup."""
    conn = _connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {row["version"] for row in conn.execute("SELECT version FROM schema_migrations")}
        for version, sql in MIGRATIONS:
            if version in applied:
                continue
            for statement in _split_statements(sql):
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (version, utc_now()),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _split_statements(sql: str) -> list[str]:
    """Split a migration containing only simple DDL statements on semicolons."""
    return [part.strip() for part in sql.split(";") if part.strip()]


@contextmanager
def reader(path: Path | str) -> Iterator[sqlite3.Connection]:
    """Yield a read-only connection, closing it afterward."""
    conn = _connect(path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(path: Path | str) -> Iterator[sqlite3.Connection]:
    """Yield a connection inside a short BEGIN IMMEDIATE transaction."""
    conn = _connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    """Convert a SQLite row to a plain dict."""
    return dict(row) if row is not None else None


def rows_dict(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """Convert SQLite rows to plain dicts."""
    return [dict(row) for row in rows]


def add_audit(
    conn: sqlite3.Connection,
    *,
    run_id: str | None,
    step_id: str | None,
    event_type: str,
    transport: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Append a sanitized audit entry using the caller's transaction."""
    conn.execute(
        "INSERT INTO audit_log(run_id, step_id, event_type, transport, safe_metadata_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            run_id,
            step_id,
            event_type,
            transport,
            json.dumps(metadata or {}, sort_keys=True, ensure_ascii=True),
            utc_now(),
        ),
    )


def model_call_count(path: Path | str) -> int:
    """Return the number of reserved live model calls."""
    with reader(path) as conn:
        row = conn.execute("SELECT COUNT(*) AS count FROM model_calls").fetchone()
        return int(row["count"])


def reserve_model_call(path: Path | str, settings: Settings, kind: str = "call") -> bool:
    """Atomically reserve one model call against the hard application budget."""
    with transaction(path) as conn:
        row = conn.execute("SELECT COUNT(*) AS count FROM model_calls").fetchone()
        if int(row["count"]) >= settings.model_max_calls:
            return False
        conn.execute(
            "INSERT INTO model_calls(kind, provider, model_id, success, created_at) VALUES (?, ?, ?, 0, ?)",
            (kind, settings.model_provider, settings.model_id, utc_now()),
        )
        return True
