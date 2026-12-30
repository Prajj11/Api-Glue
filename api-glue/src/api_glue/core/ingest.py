"""Signed GitHub webhook verification, normalization, deduplication, and durable enqueue."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError

from api_glue.config import Settings
from api_glue.core.models import EffectKey, IssueFact, WorkflowPlan
from api_glue.core.security import body_digest, verify_github_signature
from api_glue.storage.db import add_audit, new_id, row_dict, transaction, utc_now

ALLOWED_TEST_FAULTS = frozenset(
    {"discord_reject", "discord_lost_reply", "discord_auth", "discord_rate_limit"}
)


def _headers_lower(headers: Mapping[str, str]) -> dict[str, str]:
    return {str(key).lower(): str(value) for key, value in headers.items()}


def _record_event(
    db_path: Path | str,
    *,
    delivery_id: str,
    payload_digest: str,
    received_at: str,
    status: str,
    rejection_reason: str | None = None,
    action: str | None = None,
    repository_id: int | None = None,
    issue_id: int | None = None,
    issue_number: int | None = None,
    normalized: dict[str, Any] | None = None,
) -> str:
    event_id = new_id()
    with transaction(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO webhook_events(id, provider, delivery_id, repository_id, action, issue_id, "
            "issue_number, payload_digest, normalized_json, received_at, status, rejection_reason) "
            "VALUES (?, 'github', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event_id,
                delivery_id,
                repository_id,
                action,
                issue_id,
                issue_number,
                payload_digest,
                json.dumps(normalized, sort_keys=True) if normalized else None,
                received_at,
                status,
                rejection_reason,
            ),
        )
    return event_id


def _parse_issue(payload: dict[str, Any]) -> IssueFact:
    issue = payload.get("issue")
    repository = payload.get("repository")
    if not isinstance(issue, dict) or not isinstance(repository, dict):
        raise ValueError("Payload missing issue or repository")
    raw_user = issue.get("user")
    user: dict[str, Any] = raw_user if isinstance(raw_user, dict) else {}
    created_raw = issue.get("created_at")
    if isinstance(created_raw, str):
        try:
            created_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Invalid issue created_at timestamp") from exc
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
    elif isinstance(created_raw, datetime):
        created_at = created_raw
    else:
        created_at = datetime.now(UTC)
    repository_id = repository.get("id")
    issue_id = issue.get("id")
    issue_number = issue.get("number")
    if not isinstance(repository_id, int) or not isinstance(issue_id, int) or not isinstance(issue_number, int):
        raise ValueError("Issue identifiers must be integers")
    title = issue.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Issue title is required")
    body = issue.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        raise ValueError("Issue body must be text")
    url = issue.get("html_url")
    if not isinstance(url, str) or not url:
        url = f"https://github.com/{repository.get('full_name', 'unknown/repo')}/issues/{issue_number}"
    return IssueFact(
        repository_id=repository_id,
        issue_id=issue_id,
        issue_number=issue_number,
        title=title.strip()[:500],
        body=body[:10000],
        url=url,
        created_at=created_at,
        author_login=str(user.get("login") or "unknown")[:100],
    )


def ingest_github_delivery(
    db_path: Path | str,
    settings: Settings,
    *,
    raw_body: bytes,
    headers: Mapping[str, str],
    trusted_loopback: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Verify and durably enqueue one GitHub delivery without network or model calls."""
    del trusted_loopback
    h = _headers_lower(headers)
    delivery_id = h.get("x-github-delivery", "").strip()
    event_name = h.get("x-github-event", "").strip()
    signature = h.get("x-hub-signature-256")
    received_at = utc_now()

    if not delivery_id:
        return 400, {"status": "rejected", "code": "missing_delivery_id", "message": "X-GitHub-Delivery header is required"}
    digest = body_digest(raw_body)
    if len(raw_body) > settings.max_body_bytes:
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="rejected_oversize",
            rejection_reason="payload_too_large",
        )
        return 413, {"status": "rejected", "code": "payload_too_large", "message": "Webhook body exceeds configured limit"}

    secret = settings.webhook_secret()
    if not verify_github_signature(raw_body, signature, secret):
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="rejected_signature",
            rejection_reason="invalid_signature",
            action=event_name or None,
        )
        return 401, {
            "status": "rejected_signature",
            "code": "invalid_signature",
            "message": "Invalid or missing X-Hub-Signature-256",
        }

    with transaction(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM webhook_events WHERE provider='github' AND delivery_id = ?",
            (delivery_id,),
        ).fetchone()
        if existing is not None:
            existing_run = row_dict(
                conn.execute(
                    "SELECT id FROM execution_runs WHERE event_id = ? ORDER BY created_at LIMIT 1",
                    (existing["id"],),
                ).fetchone()
            )
            return 200, {
                "status": "duplicate_ignored",
                "duplicate": True,
                "event_id": existing["id"],
                "run_id": existing_run["id"] if existing_run else None,
                "delivery_id": delivery_id,
            }

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="rejected_malformed",
            rejection_reason="invalid_json",
            action=event_name or None,
        )
        return 400, {"status": "rejected", "code": "invalid_json", "message": "Webhook body is not valid JSON"}
    if not isinstance(payload, dict):
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="rejected_malformed",
            rejection_reason="invalid_payload",
            action=event_name or None,
        )
        return 400, {"status": "rejected", "code": "invalid_payload", "message": "Webhook JSON must be an object"}

    raw_action = payload.get("action")
    action = raw_action if isinstance(raw_action, str) else None
    raw_repository = payload.get("repository")
    repository: dict[str, Any] = raw_repository if isinstance(raw_repository, dict) else {}
    raw_issue = payload.get("issue")
    issue: dict[str, Any] = raw_issue if isinstance(raw_issue, dict) else {}
    raw_repository_id = repository.get("id")
    repository_id = raw_repository_id if isinstance(raw_repository_id, int) else None
    raw_issue_id = issue.get("id")
    issue_id = raw_issue_id if isinstance(raw_issue_id, int) else None
    raw_issue_number = issue.get("number")
    issue_number = raw_issue_number if isinstance(raw_issue_number, int) else None

    if event_name == "ping":
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="ignored_ping",
            action="ping",
        )
        return 200, {"status": "ignored_ping", "delivery_id": delivery_id}
    if event_name != "issues":
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="ignored_event",
            rejection_reason=f"unsupported_event:{event_name or 'missing'}",
            action=event_name or None,
            repository_id=repository_id,
        )
        return 200, {"status": "ignored_event", "reason": "Only GitHub issues events are supported"}
    if action != "opened":
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="ignored_action",
            rejection_reason=f"unsupported_action:{action or 'missing'}",
            action=action,
            repository_id=repository_id,
            issue_id=issue_id,
            issue_number=issue_number,
        )
        return 200, {"status": "ignored_action", "reason": "Only opened issue actions are supported"}
    if "pull_request" in issue:
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="ignored_pull_request",
            rejection_reason="pull_request_not_issue",
            action=action,
            repository_id=repository_id,
            issue_id=issue_id,
            issue_number=issue_number,
        )
        return 200, {"status": "ignored_pull_request", "reason": "Pull requests are not processed as issues"}

    configured_repo_id = settings.repository_id()
    if not configured_repo_id or repository_id != configured_repo_id:
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="rejected_repository",
            rejection_reason="repository_not_allowed",
            action=action,
            repository_id=repository_id,
            issue_id=issue_id,
            issue_number=issue_number,
        )
        return 403, {
            "status": "rejected",
            "code": "repository_not_allowed",
            "message": "Delivery repository ID does not match the configured test repository",
        }

    try:
        facts = _parse_issue(payload)
    except (ValueError, ValidationError) as exc:
        _record_event(
            db_path,
            delivery_id=delivery_id,
            payload_digest=digest,
            received_at=received_at,
            status="rejected_malformed",
            rejection_reason="invalid_issue_payload",
            action=action,
            repository_id=repository_id,
            issue_id=issue_id,
            issue_number=issue_number,
        )
        return 422, {"status": "rejected", "code": "invalid_issue_payload", "message": f"Malformed issue payload: {exc}"}

    normalized = facts.model_dump(mode="json")
    fault = h.get("x-api-glue-test-fault")
    if fault not in ALLOWED_TEST_FAULTS or not (settings.is_fixture and settings.enable_test_faults):
        fault = None

    with transaction(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM webhook_events WHERE provider='github' AND delivery_id = ?",
            (delivery_id,),
        ).fetchone()
        if existing is not None:
            existing_run = row_dict(
                conn.execute(
                    "SELECT id FROM execution_runs WHERE event_id = ? ORDER BY created_at LIMIT 1",
                    (existing["id"],),
                ).fetchone()
            )
            return 200, {
                "status": "duplicate_ignored",
                "duplicate": True,
                "event_id": existing["id"],
                "run_id": existing_run["id"] if existing_run else None,
                "delivery_id": delivery_id,
            }
        active = conn.execute(
            "SELECT i.id AS integration_id, v.id AS version_id, v.plan_json "
            "FROM integrations i JOIN workflow_versions v ON v.id = i.active_version_id "
            "WHERE i.enabled = 1 AND i.active_version_id IS NOT NULL ORDER BY i.created_at DESC LIMIT 1"
        ).fetchone()
        if active is None:
            event_id = new_id()
            conn.execute(
                "INSERT INTO webhook_events(id, provider, delivery_id, repository_id, action, issue_id, "
                "issue_number, payload_digest, normalized_json, received_at, status) "
                "VALUES (?, 'github', ?, ?, ?, ?, ?, ?, ?, ?, 'ignored_no_workflow')",
                (
                    event_id,
                    delivery_id,
                    facts.repository_id,
                    action,
                    facts.issue_id,
                    facts.issue_number,
                    digest,
                    json.dumps(normalized, sort_keys=True),
                    received_at,
                ),
            )
            return 200, {
                "status": "ignored_no_active_workflow",
                "event_id": event_id,
                "message": "No enabled workflow is active; no run was queued",
            }

        plan = WorkflowPlan.model_validate_json(active["plan_json"])
        integration_id = str(active["integration_id"])
        version_id = str(active["version_id"])
        business_key = f"{integration_id}/{facts.repository_id}/{facts.issue_id}/opened"
        prior_run = conn.execute(
            "SELECT id FROM execution_runs WHERE business_key = ?",
            (business_key,),
        ).fetchone()
        event_id = new_id()
        if prior_run is not None:
            conn.execute(
                "INSERT INTO webhook_events(id, provider, delivery_id, repository_id, action, issue_id, "
                "issue_number, payload_digest, normalized_json, received_at, status) "
                "VALUES (?, 'github', ?, ?, ?, ?, ?, ?, ?, ?, 'duplicate_business')",
                (
                    event_id,
                    delivery_id,
                    facts.repository_id,
                    action,
                    facts.issue_id,
                    facts.issue_number,
                    digest,
                    json.dumps(normalized, sort_keys=True),
                    received_at,
                ),
            )
            add_audit(
                conn,
                run_id=str(prior_run["id"]),
                step_id=None,
                event_type="duplicate_business_event",
                transport="internal",
                metadata={"event_id": event_id, "delivery_id": delivery_id},
            )
            return 200, {
                "status": "duplicate_business_event",
                "duplicate": True,
                "event_id": event_id,
                "run_id": str(prior_run["id"]),
                "message": "The same issue-opened business action already has a run; no new run was created",
            }

        run_id = new_id()
        conn.execute(
            "INSERT INTO webhook_events(id, provider, delivery_id, repository_id, action, issue_id, "
            "issue_number, payload_digest, normalized_json, received_at, status, fault) "
            "VALUES (?, 'github', ?, ?, ?, ?, ?, ?, ?, ?, 'accepted', ?)",
            (
                event_id,
                delivery_id,
                facts.repository_id,
                action,
                facts.issue_id,
                facts.issue_number,
                digest,
                json.dumps(normalized, sort_keys=True),
                received_at,
                fault,
            ),
        )
        run_mode = "fixture" if settings.is_fixture else "live"
        conn.execute(
            "INSERT INTO execution_runs(id, event_id, integration_id, version_id, mode, state, "
            "business_key, next_attempt_at, fault, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)",
            (
                run_id,
                event_id,
                integration_id,
                version_id,
                run_mode,
                business_key,
                received_at,
                fault,
                received_at,
                received_at,
            ),
        )
        try:
            integration_uuid = UUID(integration_id)
        except ValueError as exc:
            raise RuntimeError("Integration ID is not a UUID") from exc
        for step in plan.steps:
            destination = step.team_alias or step.channel_alias or "unknown"
            effect_key = EffectKey(
                integration_id=integration_uuid,
                repository_id=facts.repository_id,
                issue_id=facts.issue_id,
                action="opened",
                operation=step.operation,
                destination_alias=destination,
            ).to_string()
            conn.execute(
                "INSERT INTO execution_steps(id, run_id, step_key, operation, effect_key, destination_alias, "
                "state, attempts, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?)",
                (
                    new_id(),
                    run_id,
                    step.key,
                    step.operation.value,
                    effect_key,
                    destination,
                    received_at,
                    received_at,
                ),
            )
        add_audit(
            conn,
            run_id=run_id,
            step_id=None,
            event_type="event_received",
            transport="internal",
            metadata={
                "event_id": event_id,
                "delivery_id": delivery_id,
                "issue_number": facts.issue_number,
                "fault": fault,
            },
        )
        add_audit(
            conn,
            run_id=run_id,
            step_id=None,
            event_type="run_queued",
            transport="internal",
            metadata={"plan_version_id": version_id, "mode": "fixture" if settings.is_fixture else "live"},
        )
        return 202, {
            "status": "accepted",
            "event_id": event_id,
            "run_id": run_id,
            "delivery_id": delivery_id,
            "mode": "fixture" if settings.is_fixture else "live",
            "queued": True,
        }
