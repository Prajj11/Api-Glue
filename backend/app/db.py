"""SQLite durable storage for workflows, webhook deliveries, runs, and steps."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.models import RunRecord, RunStepRecord, WorkflowPlan


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DurableStore:
    """Thread-safe SQLite store with WAL mode for API-Glue."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY,
                    version INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    approved INTEGER NOT NULL DEFAULT 0,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS webhook_deliveries (
                    delivery_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    signature_valid INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    received_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    plan_version INTEGER NOT NULL,
                    delivery_id TEXT NOT NULL UNIQUE,
                    issue_number INTEGER NOT NULL,
                    issue_title TEXT NOT NULL,
                    issue_url TEXT NOT NULL,
                    classification TEXT NOT NULL,
                    classification_reason TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (workflow_id) REFERENCES workflows(id)
                );

                CREATE TABLE IF NOT EXISTS run_steps (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    step_index INTEGER NOT NULL,
                    step_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    transport TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    external_id TEXT,
                    external_url TEXT,
                    read_back_verified INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    receipt_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES runs(id)
                );

                CREATE TABLE IF NOT EXISTS api_test_history (
                    id TEXT PRIMARY KEY,
                    route_id TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    request_json TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    error_message TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_workflow(self, plan: WorkflowPlan) -> WorkflowPlan:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO workflows
                (id, version, name, prompt, plan_json, approved, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan.id,
                    plan.version,
                    plan.name,
                    plan.prompt,
                    plan.model_dump_json(),
                    int(plan.approved),
                    int(plan.enabled),
                    plan.created_at,
                ),
            )
        return plan

    def get_workflow(self, workflow_id: str) -> WorkflowPlan | None:
        with self._connect() as conn:
            row = conn.execute("SELECT plan_json, approved, enabled FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
            if not row:
                return None
            plan = WorkflowPlan.model_validate_json(row["plan_json"])
            plan.approved = bool(row["approved"])
            plan.enabled = bool(row["enabled"])
            return plan

    def get_active_workflow(self) -> WorkflowPlan | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT plan_json, approved, enabled FROM workflows WHERE approved = 1 AND enabled = 1 ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            plan = WorkflowPlan.model_validate_json(row["plan_json"])
            plan.approved = True
            plan.enabled = True
            return plan

    def list_workflows(self) -> list[WorkflowPlan]:
        with self._connect() as conn:
            rows = conn.execute("SELECT plan_json, approved, enabled FROM workflows ORDER BY created_at DESC").fetchall()
            out: list[WorkflowPlan] = []
            for row in rows:
                plan = WorkflowPlan.model_validate_json(row["plan_json"])
                plan.approved = bool(row["approved"])
                plan.enabled = bool(row["enabled"])
                out.append(plan)
            return out

    def approve_workflow(self, workflow_id: str) -> WorkflowPlan | None:
        plan = self.get_workflow(workflow_id)
        if not plan:
            return None
        plan.approved = True
        plan.enabled = True
        with self._connect() as conn:
            # Disable previously active workflows so the latest approved plan handles incoming events cleanly
            conn.execute("UPDATE workflows SET enabled = 0 WHERE id != ?", (workflow_id,))
            conn.execute(
                "UPDATE workflows SET approved = 1, enabled = 1, plan_json = ? WHERE id = ?",
                (plan.model_dump_json(), workflow_id),
            )
        return plan

    def record_delivery(
        self,
        *,
        delivery_id: str,
        event_type: str,
        signature_valid: bool,
        status: str,
        payload: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO webhook_deliveries
                (delivery_id, event_type, signature_valid, status, payload_json, received_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (delivery_id, event_type, int(signature_valid), status, json.dumps(payload), utc_now()),
            )

    def delivery_exists(self, delivery_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM webhook_deliveries WHERE delivery_id = ? AND signature_valid = 1",
                (delivery_id,),
            ).fetchone()
            return row is not None

    def get_last_valid_delivery(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT delivery_id, payload_json FROM webhook_deliveries WHERE signature_valid = 1 ORDER BY received_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            return {"delivery_id": row["delivery_id"], "payload": json.loads(row["payload_json"])}

    def create_run(self, run: RunRecord) -> RunRecord:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs
                (id, workflow_id, plan_version, delivery_id, issue_number, issue_title, issue_url,
                 classification, classification_reason, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.id,
                    run.workflow_id,
                    run.plan_version,
                    run.delivery_id,
                    run.issue_number,
                    run.issue_title,
                    run.issue_url,
                    run.classification,
                    run.classification_reason,
                    run.status,
                    run.created_at,
                    run.updated_at,
                ),
            )
            for step in run.steps:
                conn.execute(
                    """
                    INSERT INTO run_steps
                    (id, run_id, step_index, step_name, status, transport, idempotency_key,
                     external_id, external_url, read_back_verified, error_message, receipt_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        step.id,
                        step.run_id,
                        step.step_index,
                        step.step_name,
                        step.status,
                        step.transport,
                        step.idempotency_key,
                        step.external_id,
                        step.external_url,
                        int(step.read_back_verified),
                        step.error_message,
                        json.dumps(step.receipt),
                        step.updated_at,
                    ),
                )
        return run

    def update_run_status(self, run_id: str, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE runs SET status = ?, updated_at = ? WHERE id = ?",
                (status, utc_now(), run_id),
            )

    def update_step(self, step: RunStepRecord) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE run_steps
                SET status = ?, transport = ?, external_id = ?, external_url = ?,
                    read_back_verified = ?, error_message = ?, receipt_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    step.status,
                    step.transport,
                    step.external_id,
                    step.external_url,
                    int(step.read_back_verified),
                    step.error_message,
                    json.dumps(step.receipt),
                    utc_now(),
                    step.id,
                ),
            )

    def _hydrate_run(self, conn: sqlite3.Connection, row: sqlite3.Row) -> RunRecord:
        step_rows = conn.execute(
            "SELECT * FROM run_steps WHERE run_id = ? ORDER BY step_index ASC",
            (row["id"],),
        ).fetchall()
        steps = [
            RunStepRecord(
                id=s["id"],
                run_id=s["run_id"],
                step_index=s["step_index"],
                step_name=s["step_name"],
                status=s["status"],
                transport=s["transport"],
                idempotency_key=s["idempotency_key"],
                external_id=s["external_id"],
                external_url=s["external_url"],
                read_back_verified=bool(s["read_back_verified"]),
                error_message=s["error_message"],
                receipt=json.loads(s["receipt_json"]),
                updated_at=s["updated_at"],
            )
            for s in step_rows
        ]
        return RunRecord(
            id=row["id"],
            workflow_id=row["workflow_id"],
            plan_version=row["plan_version"],
            delivery_id=row["delivery_id"],
            issue_number=row["issue_number"],
            issue_title=row["issue_title"],
            issue_url=row["issue_url"],
            classification=row["classification"],
            classification_reason=row["classification_reason"],
            status=row["status"],
            steps=steps,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def get_run(self, run_id: str) -> RunRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if not row:
                return None
            return self._hydrate_run(conn, row)

    def list_runs(self) -> list[RunRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY created_at DESC").fetchall()
            return [self._hydrate_run(conn, r) for r in rows]

    def list_recoverable_runs(self) -> list[RunRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs WHERE status IN ('queued', 'running') ORDER BY created_at ASC"
            ).fetchall()
            return [self._hydrate_run(conn, r) for r in rows]

    def record_api_test(
        self,
        *,
        test_id: str,
        route_id: str,
        mode: str,
        status_code: int,
        request_data: dict[str, Any],
        response_data: dict[str, Any] | None,
        error_message: str | None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO api_test_history
                (id, route_id, mode, status_code, request_json, response_json, error_message, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    test_id,
                    route_id,
                    mode,
                    status_code,
                    json.dumps(request_data),
                    json.dumps(response_data or {}),
                    error_message,
                    now,
                ),
            )
        return {
            "id": test_id,
            "route_id": route_id,
            "mode": mode,
            "status_code": status_code,
            "request": request_data,
            "response": response_data,
            "error": error_message,
            "created_at": now,
        }

    def list_api_tests(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM api_test_history ORDER BY created_at DESC LIMIT 30").fetchall()
            return [
                {
                    "id": r["id"],
                    "route_id": r["route_id"],
                    "mode": r["mode"],
                    "status_code": r["status_code"],
                    "request": json.loads(r["request_json"]),
                    "response": json.loads(r["response_json"]),
                    "error": r["error_message"],
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
