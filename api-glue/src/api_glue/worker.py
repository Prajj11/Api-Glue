"""Durable single-worker execution engine with leases, recovery, and verification."""

from __future__ import annotations

import json
import logging
import random
import sqlite3
import time
from typing import Any

from api_glue.config import Settings, get_settings
from api_glue.core.classifier import classify_issue
from api_glue.core.model_client import ModelClient, model_client_for
from api_glue.core.models import (
    Decision,
    IssueFact,
    Operation,
    ProviderReceipt,
    RunState,
    StepConfig,
    StepState,
    WorkflowPlan,
)
from api_glue.core.templates import (
    build_discord_content,
    build_linear_description,
    render_title,
    source_marker,
)
from api_glue.providers.base import (
    AmbiguousOutcome,
    AuthBlocked,
    KnownRejection,
    ProviderError,
    RateLimited,
    VerificationFailed,
)
from api_glue.providers.factory import AdapterSet, build_adapters
from api_glue.storage.db import (
    add_audit,
    reader,
    reserve_model_call,
    row_dict,
    rows_dict,
    transaction,
    utc_after,
    utc_now,
)

logger = logging.getLogger("api_glue.worker")

MAX_WRITE_ATTEMPTS = 3
MAX_VERIFY_ATTEMPTS = 3


def _parse_json(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _count_audit(conn: sqlite3.Connection, run_id: str, step_id: str, event_type: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS count FROM audit_log WHERE run_id = ? AND step_id = ? AND event_type = ?",
        (run_id, step_id, event_type),
    ).fetchone()
    return int(row["count"])


def _backoff_seconds(attempt_index: int) -> float:
    """Bounded exponential backoff with small jitter."""
    return float(2 ** max(0, attempt_index)) + random.uniform(0.0, 0.2)


class RunWorker:
    """Claim and process durable runs one at a time using expiring leases."""

    def __init__(
        self,
        settings: Settings,
        *,
        adapters: AdapterSet | None = None,
        model_client: ModelClient | None = None,
        worker_id: str = "worker-1",
    ) -> None:
        self.settings = settings
        self.adapters = adapters or build_adapters(settings)
        self.model_client = model_client if model_client is not None else model_client_for(settings)
        self.worker_id = worker_id

    # ------------------------------------------------------------------ claims
    def _recover_expired(self, conn: sqlite3.Connection, now: str) -> None:
        expired = conn.execute(
            "SELECT * FROM execution_runs WHERE mode = ? AND state = 'running' "
            "AND (lease_until IS NULL OR lease_until <= ?)",
            (self.settings.app_mode.value, now),
        ).fetchall()
        for run in expired:
            inflight = conn.execute(
                "SELECT * FROM execution_steps WHERE run_id = ? AND state = 'in_flight'",
                (run["id"],),
            ).fetchall()
            if inflight:
                for step in inflight:
                    conn.execute(
                        "UPDATE execution_steps SET state = 'unknown', last_error_code = 'lease_expired', "
                        "last_error_detail = ?, updated_at = ? WHERE id = ?",
                        (
                            "Worker lease expired while the operation was in flight; reconcile before any retry.",
                            now,
                            step["id"],
                        ),
                    )
                    add_audit(
                        conn,
                        run_id=run["id"],
                        step_id=step["id"],
                        event_type="step_outcome_unknown",
                        transport="internal",
                        metadata={"code": "lease_expired", "operation": step["operation"]},
                    )
                conn.execute(
                    "UPDATE execution_runs SET state = 'reconcile', lease_until = NULL, "
                    "error_code = 'lease_expired', error_detail = ?, version = version + 1, updated_at = ? "
                    "WHERE id = ?",
                    (
                        "Worker lease expired after dispatch; outcome requires reconciliation before any retry.",
                        now,
                        run["id"],
                    ),
                )
                add_audit(
                    conn,
                    run_id=run["id"],
                    step_id=None,
                    event_type="run_reconcile_required",
                    transport="internal",
                    metadata={"code": "lease_expired"},
                )
            else:
                conn.execute(
                    "UPDATE execution_runs SET state = 'queued', lease_until = NULL, version = version + 1, "
                    "updated_at = ? WHERE id = ?",
                    (now, run["id"]),
                )
                add_audit(
                    conn,
                    run_id=run["id"],
                    step_id=None,
                    event_type="run_lease_recovered",
                    transport="internal",
                    metadata={},
                )

    def claim_next(self) -> str | None:
        """Recover expired leases and atomically claim one due run."""
        with transaction(self.settings.database_path) as conn:
            now = utc_now()
            self._recover_expired(conn, now)
            candidate = conn.execute(
                "SELECT * FROM execution_runs WHERE mode = ? AND state IN ('queued', 'retry_wait') "
                "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
                "ORDER BY created_at, id LIMIT 1",
                (self.settings.app_mode.value, now),
            ).fetchone()
            if candidate is None:
                return None
            lease_until = utc_after(self.settings.lease_seconds)
            updated = conn.execute(
                "UPDATE execution_runs SET state = 'running', lease_until = ?, next_attempt_at = NULL, "
                "version = version + 1, updated_at = ? WHERE id = ? AND state IN ('queued', 'retry_wait')",
                (lease_until, now, candidate["id"]),
            )
            if updated.rowcount != 1:
                return None
            add_audit(
                conn,
                run_id=str(candidate["id"]),
                step_id=None,
                event_type="run_claimed",
                transport="internal",
                metadata={"worker_id": self.worker_id, "lease_seconds": self.settings.lease_seconds},
            )
            return str(candidate["id"])

    def run_once(self) -> bool:
        """Process at most one due run. Return True when a run was claimed."""
        run_id = self.claim_next()
        if run_id is None:
            return False
        self.process_run(run_id)
        return True

    def run_forever(self, *, max_iterations: int | None = None) -> None:
        """Poll for due runs until stopped or max_iterations is reached."""
        iterations = 0
        while max_iterations is None or iterations < max_iterations:
            iterations += 1
            processed = self.run_once()
            if not processed:
                time.sleep(self.settings.worker_poll_seconds)

    # --------------------------------------------------------------- helpers
    def _load_bundle(self, run_id: str) -> dict[str, Any] | None:
        with reader(self.settings.database_path) as conn:
            run = row_dict(conn.execute("SELECT * FROM execution_runs WHERE id = ?", (run_id,)).fetchone())
            if run is None:
                return None
            event = row_dict(
                conn.execute("SELECT * FROM webhook_events WHERE id = ?", (run["event_id"],)).fetchone()
            )
            version = row_dict(
                conn.execute(
                    "SELECT * FROM workflow_versions WHERE id = ?", (run["version_id"],)
                ).fetchone()
            )
            integration = row_dict(
                conn.execute(
                    "SELECT * FROM integrations WHERE id = ?", (run["integration_id"],)
                ).fetchone()
            )
            steps = rows_dict(
                conn.execute(
                    "SELECT * FROM execution_steps WHERE run_id = ? ORDER BY rowid", (run_id,)
                ).fetchall()
            )
        if not event or not version or not integration:
            return None
        return {
            "run": run,
            "event": event,
            "workflow_version": version,
            "integration": integration,
            "steps": steps,
        }

    def _integration_enabled(self, integration_id: str) -> bool:
        with reader(self.settings.database_path) as conn:
            row = conn.execute(
                "SELECT enabled FROM integrations WHERE id = ?", (integration_id,)
            ).fetchone()
            return bool(row and row["enabled"])

    def _pause_run(self, run_id: str, reason: str) -> None:
        now = utc_now()
        with transaction(self.settings.database_path) as conn:
            conn.execute(
                "UPDATE execution_runs SET state = 'paused', lease_until = NULL, error_code = 'workflow_paused', "
                "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                (reason, now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=None,
                event_type="run_paused",
                transport="internal",
                metadata={"reason": "workflow_disabled"},
            )

    def _adapter_transport(self, operation: str) -> str:
        if operation == Operation.LINEAR_CREATE.value:
            return self.adapters.linear.transport.value
        return self.adapters.discord.transport.value

    def _verify_step(self, run_id: str, step_id: str) -> bool:
        """Read back a stored receipt without repeating the write. Return True when verified."""
        bundle = self._load_bundle(run_id)
        if bundle is None:
            return False
        step = next((item for item in bundle["steps"] if item["id"] == step_id), None)
        if step is None or not step["receipt_json"]:
            return False
        receipt = ProviderReceipt.model_validate_json(step["receipt_json"])
        intent = _parse_json(step["intent_json"])
        adapter = (
            self.adapters.linear
            if step["operation"] == Operation.LINEAR_CREATE.value
            else self.adapters.discord
        )
        transport = adapter.transport.value
        try:
            if step["operation"] == Operation.LINEAR_CREATE.value:
                verified = self.adapters.linear.get_issue(
                    receipt.provider_id,
                    expected_marker=str(intent.get("marker") or ""),
                    expected_team_alias=str(intent.get("team_alias") or ""),
                    expected_title=str(intent.get("title") or ""),
                )
            else:
                verified = self.adapters.discord.get_message(
                    receipt.provider_id,
                    expected_marker=str(intent.get("marker") or ""),
                    expected_task_url=str(intent.get("task_url") or ""),
                    expected_channel_alias=str(intent.get("channel_alias") or ""),
                )
        except VerificationFailed as exc:
            now = utc_now()
            with transaction(self.settings.database_path) as conn:
                conn.execute(
                    "UPDATE execution_steps SET state = 'failed', last_error_code = ?, last_error_detail = ?, "
                    "updated_at = ? WHERE id = ?",
                    (exc.code, exc.detail, now, step_id),
                )
                conn.execute(
                    "UPDATE execution_runs SET state = 'failed', lease_until = NULL, error_code = ?, "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    (exc.code, exc.detail, now, run_id),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=step_id,
                    event_type="step_verification_failed",
                    transport=transport,
                    metadata={"code": exc.code, "operation": step["operation"], "provider_id": receipt.provider_id},
                )
            return False
        except AuthBlocked as exc:
            now = utc_now()
            with transaction(self.settings.database_path) as conn:
                conn.execute(
                    "UPDATE execution_steps SET last_error_code = ?, last_error_detail = ?, updated_at = ? "
                    "WHERE id = ?",
                    (exc.code, exc.detail, now, step_id),
                )
                conn.execute(
                    "UPDATE execution_runs SET state = 'auth_blocked', lease_until = NULL, error_code = ?, "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    (exc.code, exc.detail, now, run_id),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=step_id,
                    event_type="step_auth_blocked",
                    transport=transport,
                    metadata={"code": exc.code, "operation": step["operation"]},
                )
            return False
        except RateLimited as exc:
            delay = max(0.0, exc.retry_after_seconds)
            self._handle_verify_retry(run_id, step_id, step, transport, exc.code, exc.detail, delay)
            return False
        except ProviderError as exc:
            delay = _backoff_seconds(0)
            self._handle_verify_retry(run_id, step_id, step, transport, exc.code, exc.detail, delay)
            return False

        now = utc_now()
        with transaction(self.settings.database_path) as conn:
            conn.execute(
                "UPDATE execution_steps SET state = 'verified', receipt_json = ?, last_error_code = NULL, "
                "last_error_detail = NULL, next_attempt_at = NULL, updated_at = ? WHERE id = ?",
                (verified.model_dump_json(), now, step_id),
            )
            conn.execute(
                "UPDATE repair_attempts SET outcome = 'applied' WHERE step_id = ? AND outcome = 'accepted'",
                (step_id,),
            )
            conn.execute(
                "UPDATE execution_runs SET error_code = NULL, error_detail = NULL, version = version + 1, "
                "updated_at = ? WHERE id = ?",
                (now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=step_id,
                event_type="step_verified",
                transport=verified.transport.value,
                metadata={
                    "operation": step["operation"],
                    "provider_id": verified.provider_id,
                    "read_back_verified": True,
                },
            )
        return True

    def _handle_verify_retry(
        self,
        run_id: str,
        step_id: str,
        step: dict[str, Any],
        transport: str,
        code: str,
        detail: str,
        delay: float,
    ) -> None:
        now = utc_now()
        with transaction(self.settings.database_path) as conn:
            prior = _count_audit(conn, run_id, step_id, "step_verify_retry")
            if prior >= MAX_VERIFY_ATTEMPTS - 1:
                conn.execute(
                    "UPDATE execution_steps SET state = 'failed', last_error_code = 'retry_exhausted', "
                    "last_error_detail = ?, updated_at = ? WHERE id = ?",
                    ("Read-back verification failed after bounded retries.", now, step_id),
                )
                conn.execute(
                    "UPDATE execution_runs SET state = 'failed', lease_until = NULL, error_code = 'retry_exhausted', "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    ("Read-back verification failed after bounded retries.", now, run_id),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=step_id,
                    event_type="step_retry_exhausted",
                    transport=transport,
                    metadata={"operation": step["operation"], "stage": "verification", "last_code": code},
                )
                return
            next_attempt = utc_after(delay)
            conn.execute(
                "UPDATE execution_steps SET last_error_code = ?, last_error_detail = ?, updated_at = ? WHERE id = ?",
                (code, detail, now, step_id),
            )
            conn.execute(
                "UPDATE execution_runs SET state = 'retry_wait', lease_until = NULL, next_attempt_at = ?, "
                "error_code = ?, error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                (next_attempt, code, detail, now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=step_id,
                event_type="step_verify_retry",
                transport=transport,
                metadata={
                    "operation": step["operation"],
                    "code": code,
                    "attempt": prior + 1,
                    "delay_seconds": round(delay, 2),
                },
            )

    def _build_intent(
        self,
        *,
        plan: WorkflowPlan,
        step_config: StepConfig,
        facts: IssueFact,
        bundle: dict[str, Any],
        existing_intent: dict[str, Any],
    ) -> dict[str, Any]:
        if existing_intent and (
            (step_config.operation.value == Operation.LINEAR_CREATE.value and existing_intent.get("title"))
            or (step_config.operation.value == Operation.DISCORD_SEND.value and existing_intent.get("content"))
        ):
            return existing_intent
        marker = source_marker(facts.repository_id, facts.issue_id)
        if step_config.operation.value == Operation.LINEAR_CREATE.value:
            team_alias = step_config.team_alias or self.settings.team_alias
            title = render_title(
                step_config.title_template or "[GitHub #{number}] {title}", facts, plan.source.repo_alias
            )
            return {
                "title": title,
                "description": build_linear_description(facts, marker),
                "team_alias": team_alias,
                "destination_alias": team_alias,
                "marker": marker,
            }
        linear_step = next(
            (item for item in bundle["steps"] if item["operation"] == Operation.LINEAR_CREATE.value), None
        )
        if linear_step is None or not linear_step["receipt_json"]:
            raise ValueError("Cannot build Discord notification without a verified Linear receipt")
        linear_receipt = ProviderReceipt.model_validate_json(linear_step["receipt_json"])
        task_url = linear_receipt.provider_url or str(linear_receipt.raw_response.get("url") or "")
        if not task_url:
            raise ValueError("Verified Linear receipt is missing a task URL")
        channel_alias = step_config.channel_alias or self.settings.channel_alias
        return {
            "content": build_discord_content(facts, task_url, marker, title=facts.title),
            "channel_alias": channel_alias,
            "destination_alias": channel_alias,
            "marker": marker,
            "task_url": task_url,
        }

    def _execute_step(self, run_id: str, step_id: str) -> str:
        """Reserve, execute, persist receipt, and verify one step."""
        bundle = self._load_bundle(run_id)
        if bundle is None:
            return "stop"
        step = next((item for item in bundle["steps"] if item["id"] == step_id), None)
        if step is None:
            return "stop"
        plan = WorkflowPlan.model_validate_json(bundle["workflow_version"]["plan_json"])
        facts = IssueFact.model_validate_json(bundle["event"]["normalized_json"])
        step_config = next((item for item in plan.steps if item.key == step["step_key"]), None)
        if step_config is None:
            return "stop"
        transport = self._adapter_transport(step["operation"])
        try:
            intent = self._build_intent(
                plan=plan,
                step_config=step_config,
                facts=facts,
                bundle=bundle,
                existing_intent=_parse_json(step["intent_json"]),
            )
        except ValueError as exc:
            now = utc_now()
            with transaction(self.settings.database_path) as conn:
                conn.execute(
                    "UPDATE execution_steps SET state = 'failed', last_error_code = 'dependency_unverified', "
                    "last_error_detail = ?, updated_at = ? WHERE id = ?",
                    (str(exc), now, step_id),
                )
                conn.execute(
                    "UPDATE execution_runs SET state = 'failed', lease_until = NULL, error_code = 'dependency_unverified', "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    (str(exc), now, run_id),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=step_id,
                    event_type="step_failed",
                    transport=transport,
                    metadata={"code": "dependency_unverified", "operation": step["operation"]},
                )
            return "stop"

        now = utc_now()
        reserved = False
        attempt = int(step["attempts"]) + 1
        with transaction(self.settings.database_path) as conn:
            enabled_row = conn.execute(
                "SELECT enabled FROM integrations WHERE id = ?", (bundle["run"]["integration_id"],)
            ).fetchone()
            if not enabled_row or not enabled_row["enabled"]:
                conn.execute(
                    "UPDATE execution_runs SET state = 'paused', lease_until = NULL, error_code = 'workflow_paused', "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    ("Workflow was paused before the next provider action.", now, run_id),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=None,
                    event_type="run_paused",
                    transport="internal",
                    metadata={"reason": "workflow_disabled"},
                )
                return "stop"
            updated = conn.execute(
                "UPDATE execution_steps SET state = 'in_flight', attempts = attempts + 1, intent_json = ?, "
                "next_attempt_at = NULL, last_error_code = NULL, last_error_detail = NULL, updated_at = ? "
                "WHERE id = ? AND state IN ('pending', 'retry_wait')",
                (json.dumps(intent, sort_keys=True), now, step_id),
            )
            if updated.rowcount != 1:
                return "stop"
            conn.execute(
                "UPDATE execution_runs SET version = version + 1, updated_at = ? WHERE id = ?", (now, run_id)
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=step_id,
                event_type="step_started",
                transport=transport,
                metadata={
                    "operation": step["operation"],
                    "destination_alias": step["destination_alias"],
                    "attempt": attempt,
                    "effect_key": step["effect_key"],
                },
            )
            reserved = True
        if not reserved:
            return "stop"

        receipt: ProviderReceipt | None = None
        try:
            if step["operation"] == Operation.LINEAR_CREATE.value:
                receipt = self.adapters.linear.create_issue(
                    effect_key=str(step["effect_key"]),
                    team_alias=str(intent["team_alias"]),
                    title=str(intent["title"]),
                    description=str(intent["description"]),
                    marker=str(intent["marker"]),
                    run_id=run_id,
                    step_id=step_id,
                )
            else:
                receipt = self.adapters.discord.send_message(
                    effect_key=str(step["effect_key"]),
                    channel_alias=str(intent["channel_alias"]),
                    content=str(intent["content"]),
                    marker=str(intent["marker"]),
                    task_url=str(intent["task_url"]),
                    run_id=run_id,
                    step_id=step_id,
                    fault=bundle["run"].get("fault"),
                )
        except KnownRejection as exc:
            self._handle_known_rejection(run_id, step_id, step, exc, transport)
            return "stop"
        except AuthBlocked as exc:
            now = utc_now()
            with transaction(self.settings.database_path) as conn:
                conn.execute(
                    "UPDATE execution_steps SET state = 'blocked', last_error_code = ?, last_error_detail = ?, "
                    "updated_at = ? WHERE id = ?",
                    (exc.code, exc.detail, now, step_id),
                )
                conn.execute(
                    "UPDATE execution_runs SET state = 'auth_blocked', lease_until = NULL, error_code = ?, "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    (exc.code, exc.detail, now, run_id),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=step_id,
                    event_type="step_auth_blocked",
                    transport=transport,
                    metadata={"code": exc.code, "operation": step["operation"]},
                )
            return "stop"
        except RateLimited as exc:
            self._handle_rate_limit(run_id, step_id, step, attempt, exc, transport)
            return "stop"
        except AmbiguousOutcome as exc:
            self._handle_ambiguous(run_id, step_id, step, exc.code, exc.detail, transport, "ambiguous_write")
            return "stop"
        except ProviderError as exc:
            # Transport/tool failures on a write cannot prove the write did not happen.
            self._handle_ambiguous(run_id, step_id, step, exc.code, exc.detail, transport, "provider_error_uncertain")
            return "stop"
        except Exception as exc:  # noqa: BLE001 - never retry a potentially dispatched write blindly
            logger.exception("Unexpected provider error on run %s step %s", run_id, step_id)
            self._handle_ambiguous(
                run_id,
                step_id,
                step,
                "unexpected_worker_error",
                f"Unexpected worker error while dispatching write: {type(exc).__name__}",
                transport,
                "unexpected_worker_error",
            )
            return "stop"

        if receipt is None:
            return "stop"
        now = utc_now()
        with transaction(self.settings.database_path) as conn:
            conn.execute(
                "UPDATE execution_steps SET state = 'received', receipt_json = ?, last_error_code = NULL, "
                "last_error_detail = NULL, updated_at = ? WHERE id = ?",
                (receipt.model_dump_json(), now, step_id),
            )
            conn.execute(
                "UPDATE execution_runs SET error_code = NULL, error_detail = NULL, version = version + 1, "
                "updated_at = ? WHERE id = ?",
                (now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=step_id,
                event_type="step_received",
                transport=receipt.transport.value,
                metadata={
                    "operation": step["operation"],
                    "provider_id": receipt.provider_id,
                    "has_provider_url": bool(receipt.provider_url),
                },
            )
        if not self._verify_step(run_id, step_id):
            return "stop"
        return "verified"

    def _handle_known_rejection(
        self, run_id: str, step_id: str, step: dict[str, Any], exc: KnownRejection, transport: str
    ) -> None:
        now = utc_now()
        repairable = (
            step["operation"] == Operation.DISCORD_SEND.value and exc.code == "discord_content_rejected"
        )
        run_state = RunState.REPAIR_REQUIRED.value if repairable else RunState.FAILED.value
        with transaction(self.settings.database_path) as conn:
            conn.execute(
                "UPDATE execution_steps SET state = 'blocked', last_error_code = ?, last_error_detail = ?, "
                "updated_at = ? WHERE id = ?",
                (exc.code, exc.detail, now, step_id),
            )
            conn.execute(
                "UPDATE execution_runs SET state = ?, lease_until = NULL, error_code = ?, error_detail = ?, "
                "version = version + 1, updated_at = ? WHERE id = ?",
                (run_state, exc.code, exc.detail, now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=step_id,
                event_type="step_rejected",
                transport=transport,
                metadata={
                    "code": exc.code,
                    "operation": step["operation"],
                    "repairable": repairable,
                    "synthetic_fault": "discord_reject" if transport == "fixture" else None,
                },
            )

    def _handle_rate_limit(
        self,
        run_id: str,
        step_id: str,
        step: dict[str, Any],
        attempt: int,
        exc: RateLimited,
        transport: str,
    ) -> None:
        now = utc_now()
        with transaction(self.settings.database_path) as conn:
            if attempt >= MAX_WRITE_ATTEMPTS:
                detail = f"Provider rate limit persisted after {attempt} attempts; retry budget exhausted."
                conn.execute(
                    "UPDATE execution_steps SET state = 'failed', last_error_code = 'retry_exhausted', "
                    "last_error_detail = ?, updated_at = ? WHERE id = ?",
                    (detail, now, step_id),
                )
                conn.execute(
                    "UPDATE execution_runs SET state = 'failed', lease_until = NULL, error_code = 'retry_exhausted', "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    (detail, now, run_id),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=step_id,
                    event_type="step_retry_exhausted",
                    transport=transport,
                    metadata={"operation": step["operation"], "attempt": attempt, "code": exc.code},
                )
                return
            delay = max(0.0, exc.retry_after_seconds)
            next_attempt = utc_after(delay)
            conn.execute(
                "UPDATE execution_steps SET state = 'retry_wait', next_attempt_at = ?, last_error_code = ?, "
                "last_error_detail = ?, updated_at = ? WHERE id = ?",
                (next_attempt, exc.code, exc.detail, now, step_id),
            )
            conn.execute(
                "UPDATE execution_runs SET state = 'retry_wait', lease_until = NULL, next_attempt_at = ?, "
                "error_code = ?, error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                (next_attempt, exc.code, exc.detail, now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=step_id,
                event_type="step_retry_scheduled",
                transport=transport,
                metadata={
                    "operation": step["operation"],
                    "attempt": attempt,
                    "delay_seconds": round(delay, 2),
                    "code": exc.code,
                },
            )

    def _handle_ambiguous(
        self,
        run_id: str,
        step_id: str,
        step: dict[str, Any],
        code: str,
        detail: str,
        transport: str,
        audit_event: str,
    ) -> None:
        now = utc_now()
        with transaction(self.settings.database_path) as conn:
            conn.execute(
                "UPDATE execution_steps SET state = 'unknown', last_error_code = ?, last_error_detail = ?, "
                "updated_at = ? WHERE id = ?",
                (code, detail, now, step_id),
            )
            conn.execute(
                "UPDATE execution_runs SET state = 'reconcile', lease_until = NULL, error_code = ?, "
                "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                (code, detail, now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=step_id,
                event_type=audit_event,
                transport=transport,
                metadata={
                    "operation": step["operation"],
                    "code": code,
                    "destination_alias": step["destination_alias"],
                    "blind_retry": False,
                },
            )

    # ------------------------------------------------------------- main flow
    def process_run(self, run_id: str) -> None:
        """Process one already-claimed run."""
        bundle = self._load_bundle(run_id)
        if bundle is None:
            return
        if bundle["run"]["state"] != RunState.RUNNING.value:
            return
        if not bundle["integration"]["enabled"]:
            self._pause_run(run_id, "Workflow is paused; pending actions were held at a safe boundary.")
            return

        plan = WorkflowPlan.model_validate_json(bundle["workflow_version"]["plan_json"])
        facts = IssueFact.model_validate_json(bundle["event"]["normalized_json"])

        if not bundle["run"]["decision_json"]:
            result = classify_issue(
                plan,
                facts,
                model_client=self.model_client,
                reserve_model_call=(
                    (lambda: reserve_model_call(self.settings.database_path, self.settings, "classify"))
                    if self.model_client is not None
                    else None
                ),
            )
            decision_payload = result.model_dump(mode="json")
            now = utc_now()
            if result.decision == Decision.REVIEW:
                next_state = RunState.REVIEW.value
            elif result.decision == Decision.SKIP:
                next_state = RunState.SKIPPED.value
            else:
                next_state = RunState.RUNNING.value
            next_lease = (
                utc_after(self.settings.lease_seconds)
                if next_state == RunState.RUNNING.value
                else None
            )
            with transaction(self.settings.database_path) as conn:
                conn.execute(
                    "UPDATE execution_runs SET decision_json = ?, state = ?, lease_until = ?, "
                    "error_code = ?, error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    (
                        json.dumps(decision_payload, sort_keys=True),
                        next_state,
                        next_lease,
                        "review_required" if result.decision == Decision.REVIEW else None,
                        result.explanation if result.decision == Decision.REVIEW else None,
                        now,
                        run_id,
                    ),
                )
                add_audit(
                    conn,
                    run_id=run_id,
                    step_id=None,
                    event_type="decision_recorded",
                    transport="internal",
                    metadata={
                        "decision": result.decision.value,
                        "criterion": result.criterion.value if result.criterion else None,
                        "model_mode": "fixture" if self.model_client is None else self.settings.model_provider,
                    },
                )
                if result.decision == Decision.REVIEW:
                    add_audit(
                        conn,
                        run_id=run_id,
                        step_id=None,
                        event_type="run_review_required",
                        transport="internal",
                        metadata={"decision": "review"},
                    )
                elif result.decision == Decision.SKIP:
                    add_audit(
                        conn,
                        run_id=run_id,
                        step_id=None,
                        event_type="run_skipped",
                        transport="internal",
                        metadata={
                            "criterion": result.criterion.value if result.criterion else None,
                            "reason": "no_enabled_criterion",
                        },
                    )
            if result.decision in {Decision.REVIEW, Decision.SKIP}:
                return

        for summary in bundle["steps"]:
            if not self._integration_enabled(bundle["run"]["integration_id"]):
                self._pause_run(run_id, "Workflow is paused; pending actions were held at a safe boundary.")
                return
            with reader(self.settings.database_path) as conn:
                step = row_dict(
                    conn.execute("SELECT * FROM execution_steps WHERE id = ?", (summary["id"],)).fetchone()
                )
            if step is None:
                return
            state = step["state"]
            if state == StepState.VERIFIED.value:
                continue
            if state in {StepState.IN_FLIGHT.value, StepState.UNKNOWN.value}:
                now = utc_now()
                with transaction(self.settings.database_path) as conn:
                    conn.execute(
                        "UPDATE execution_runs SET state = 'reconcile', lease_until = NULL, error_code = ?, "
                        "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                        (
                            "reconcile_required",
                            "Step outcome is unknown; reconcile before any retry.",
                            now,
                            run_id,
                        ),
                    )
                    add_audit(
                        conn,
                        run_id=run_id,
                        step_id=step["id"],
                        event_type="run_reconcile_required",
                        transport="internal",
                        metadata={"operation": step["operation"], "blind_retry": False},
                    )
                return
            if state == StepState.RECEIVED.value:
                if not self._verify_step(run_id, step["id"]):
                    return
                continue
            if state in {StepState.BLOCKED.value, StepState.FAILED.value}:
                now = utc_now()
                with transaction(self.settings.database_path) as conn:
                    conn.execute(
                        "UPDATE execution_runs SET state = 'failed', lease_until = NULL, error_code = ?, "
                        "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                        (
                            step["last_error_code"] or "step_blocked",
                            step["last_error_detail"] or "A required step is blocked or failed.",
                            now,
                            run_id,
                        ),
                    )
                return
            if state == StepState.RETRY_WAIT.value:
                due = step["next_attempt_at"]
                if due and due > utc_now():
                    with transaction(self.settings.database_path) as conn:
                        conn.execute(
                            "UPDATE execution_runs SET state = 'retry_wait', lease_until = NULL, "
                            "next_attempt_at = ?, version = version + 1, updated_at = ? WHERE id = ?",
                            (due, utc_now(), run_id),
                        )
                    return
            if state not in {StepState.PENDING.value, StepState.RETRY_WAIT.value}:
                return
            step_result = self._execute_step(run_id, step["id"])
            if step_result != "verified":
                return

        # All steps verified.
        now = utc_now()
        with transaction(self.settings.database_path) as conn:
            counts = conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN state = 'verified' THEN 1 ELSE 0 END) AS verified "
                "FROM execution_steps WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if int(counts["total"]) == 0 or int(counts["verified"] or 0) != int(counts["total"]):
                conn.execute(
                    "UPDATE execution_runs SET state = 'failed', lease_until = NULL, error_code = 'incomplete_steps', "
                    "error_detail = ?, version = version + 1, updated_at = ? WHERE id = ?",
                    ("Not all required steps are verified.", now, run_id),
                )
                return
            conn.execute(
                "UPDATE execution_runs SET state = 'completed', lease_until = NULL, next_attempt_at = NULL, "
                "error_code = NULL, error_detail = NULL, version = version + 1, updated_at = ? WHERE id = ?",
                (now, run_id),
            )
            add_audit(
                conn,
                run_id=run_id,
                step_id=None,
                event_type="run_completed",
                transport="internal",
                metadata={"verified_steps": int(counts["verified"])},
            )


def main() -> int:
    """Run the durable worker polling loop."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    worker = RunWorker(settings)
    logger.info("API-Glue worker started (mode=%s, db=%s)", settings.app_mode.value, settings.database_path)
    try:
        worker.run_forever()
    except KeyboardInterrupt:
        logger.info("API-Glue worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
