"""Signed webhook ingestion, allowlist, deduplication, and concurrency tests."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from api_glue.config import Settings
from api_glue.core.ingest import ingest_github_delivery
from api_glue.core.security import sign_github_body
from api_glue.storage.db import reader, rows_dict

SECRET = "fixture-webhook-secret"


def _payload(
    *,
    action: str = "opened",
    repository_id: int = 123456789,
    issue_id: int = 7001,
    issue_number: int = 101,
    title: str = "Invoices vanish after saving",
    body: str = "After saving, every invoice line disappears permanently for all staff.",
    pull_request: bool = False,
) -> bytes:
    issue = {
        "id": issue_id,
        "number": issue_number,
        "title": title,
        "body": body,
        "html_url": f"https://github.com/fixture/demo/issues/{issue_number}",
        "state": "open",
        "created_at": "2026-01-01T00:00:00Z",
        "user": {"login": "reporter"},
    }
    if pull_request:
        issue["pull_request"] = {"url": "https://api.github.com/repos/fixture/demo/pulls/1"}
    return json.dumps(
        {
            "action": action,
            "issue": issue,
            "repository": {"id": repository_id, "full_name": "fixture/demo", "private": True},
        },
        sort_keys=True,
    ).encode()


def _headers(body: bytes, *, delivery_id: str | None = "delivery-1", event: str = "issues", secret: str = SECRET) -> dict[str, str]:
    headers = {
        "X-GitHub-Delivery": delivery_id or "",
        "X-GitHub-Event": event,
        "Content-Type": "application/json",
    }
    if secret:
        headers["X-Hub-Signature-256"] = sign_github_body(body, secret)
    return headers


def _counts(db_path: object) -> tuple[int, int]:
    with reader(db_path) as conn:  # type: ignore[arg-type]
        runs = conn.execute("SELECT COUNT(*) AS n FROM execution_runs").fetchone()["n"]
        events = conn.execute("SELECT COUNT(*) AS n FROM webhook_events").fetchone()["n"]
    return int(runs), int(events)


def test_invalid_signature_and_tampered_body_rejected_before_queue(settings: Settings, active_workflow: object) -> None:
    body = _payload()
    status, result = ingest_github_delivery(
        settings.database_path,
        settings,
        raw_body=body,
        headers=_headers(body, secret="wrong-secret"),
    )
    assert status == 401
    assert result["code"] == "invalid_signature"

    valid_headers = _headers(body, delivery_id="delivery-2")
    status2, result2 = ingest_github_delivery(
        settings.database_path,
        settings,
        raw_body=body + b" ",
        headers=valid_headers,
    )
    assert status2 == 401
    assert result2["code"] == "invalid_signature"
    assert _counts(settings.database_path) == (0, 2)


def test_foreign_repository_oversize_and_missing_delivery_rejected(settings: Settings, active_workflow: object) -> None:
    foreign = _payload(repository_id=999)
    status, result = ingest_github_delivery(
        settings.database_path, settings, raw_body=foreign, headers=_headers(foreign, delivery_id="d-foreign")
    )
    assert status == 403
    assert result["code"] == "repository_not_allowed"

    missing = _payload(issue_id=1001, issue_number=11)
    status2, result2 = ingest_github_delivery(
        settings.database_path, settings, raw_body=missing, headers=_headers(missing, delivery_id="")
    )
    assert status2 == 400
    assert result2["code"] == "missing_delivery_id"

    tiny = settings.model_copy(update={"max_body_bytes": 1024})
    large = _payload(issue_id=1002, issue_number=12, body="x" * 2000)
    status3, result3 = ingest_github_delivery(
        tiny.database_path, tiny, raw_body=large, headers=_headers(large, delivery_id="d-large")
    )
    assert status3 == 413
    assert result3["code"] == "payload_too_large"
    assert _counts(settings.database_path)[0] == 0


def test_signed_ping_and_irrelevant_events_are_acknowledged_without_runs(
    settings: Settings, active_workflow: object
) -> None:
    ping_body = b'{"zen":"Keep it logically awesome.","hook_id":1}'
    status, result = ingest_github_delivery(
        settings.database_path,
        settings,
        raw_body=ping_body,
        headers=_headers(ping_body, delivery_id="ping-1", event="ping"),
    )
    assert status == 200 and result["status"] == "ignored_ping"

    for name, payload, delivery in [
        ("closed action", _payload(action="closed", issue_id=2001, issue_number=21), "closed-1"),
        ("pull request", _payload(issue_id=2002, issue_number=22, pull_request=True), "pr-1"),
    ]:
        status2, result2 = ingest_github_delivery(
            settings.database_path, settings, raw_body=payload, headers=_headers(payload, delivery_id=delivery)
        )
        assert status2 == 200, name
        assert result2["status"] in {"ignored_action", "ignored_pull_request"}

    other = b'{"action":"created"}'
    status3, result3 = ingest_github_delivery(
        settings.database_path,
        settings,
        raw_body=other,
        headers=_headers(other, delivery_id="push-1", event="push"),
    )
    assert status3 == 200 and result3["status"] == "ignored_event"

    assert _counts(settings.database_path)[0] == 0


def test_malformed_json_and_payload_rejected(settings: Settings, active_workflow: object) -> None:
    bad = b"{not json"
    status, result = ingest_github_delivery(
        settings.database_path, settings, raw_body=bad, headers=_headers(bad, delivery_id="bad-json")
    )
    assert status == 400 and result["code"] == "invalid_json"

    no_issue = json.dumps({"action": "opened", "repository": {"id": 123456789}}).encode()
    status2, result2 = ingest_github_delivery(
        settings.database_path, settings, raw_body=no_issue, headers=_headers(no_issue, delivery_id="no-issue")
    )
    assert status2 == 422 and result2["code"] == "invalid_issue_payload"
    assert _counts(settings.database_path)[0] == 0


def test_no_active_workflow_acknowledges_without_run(settings: Settings) -> None:
    body = _payload(issue_id=3001, issue_number=31)
    status, result = ingest_github_delivery(
        settings.database_path, settings, raw_body=body, headers=_headers(body, delivery_id="no-workflow")
    )
    assert status == 200
    assert result["status"] == "ignored_no_active_workflow"
    assert _counts(settings.database_path)[0] == 0


def test_duplicate_delivery_and_duplicate_business_event_reuse_original_run(
    settings: Settings, active_workflow: object
) -> None:
    body = _payload(issue_id=4001, issue_number=41)
    status, first = ingest_github_delivery(
        settings.database_path, settings, raw_body=body, headers=_headers(body, delivery_id="same-delivery")
    )
    assert status == 202
    assert first["status"] == "accepted" and first["queued"] is True
    run_id = first["run_id"]

    status2, duplicate = ingest_github_delivery(
        settings.database_path, settings, raw_body=body, headers=_headers(body, delivery_id="same-delivery")
    )
    assert status2 == 200
    assert duplicate["status"] == "duplicate_ignored"
    assert duplicate["run_id"] == run_id
    assert duplicate["event_id"] == first["event_id"]

    status3, business_dup = ingest_github_delivery(
        settings.database_path,
        settings,
        raw_body=body,
        headers=_headers(body, delivery_id="different-delivery"),
    )
    assert status3 == 200
    assert business_dup["status"] == "duplicate_business_event"
    assert business_dup["run_id"] == run_id
    assert business_dup["duplicate"] is True
    assert business_dup["event_id"] != first["event_id"]

    with reader(settings.database_path) as conn:
        runs = conn.execute("SELECT id FROM execution_runs").fetchall()
        steps = conn.execute("SELECT COUNT(*) AS n FROM execution_steps").fetchone()["n"]
        audits = rows_dict(conn.execute("SELECT event_type FROM audit_log WHERE run_id = ?", (run_id,)).fetchall())
    assert [row["id"] for row in runs] == [run_id]
    assert steps == 2
    assert any(item["event_type"] == "duplicate_business_event" for item in audits)
    assert _counts(settings.database_path)[0] == 1


def test_concurrent_duplicate_deliveries_create_one_run(settings: Settings, active_workflow: object) -> None:
    body = _payload(issue_id=5001, issue_number=51)
    headers = _headers(body, delivery_id="concurrent-delivery")

    def deliver() -> tuple[int, dict[str, object]]:
        return ingest_github_delivery(settings.database_path, settings, raw_body=body, headers=headers)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: deliver(), range(4)))
    statuses = sorted(item[0] for item in results)
    assert statuses == [200, 200, 200, 202]
    run_ids = {item[1].get("run_id") for item in results}
    assert len(run_ids) == 1
    assert None not in run_ids
    assert _counts(settings.database_path)[0] == 1


def test_test_fault_header_requires_fixture_mode_and_enable_flag(tmp_path: Path) -> None:
    from api_glue.core import service
    from api_glue.storage.db import init_db

    base = tmp_path
    db = base / "faults.sqlite3"
    init_db(db)
    settings = Settings(app_mode="fixture", database_path=db, enable_test_faults=False, embedded_worker=False)
    prompt = (
        "When someone opens a GitHub issue describing data loss or a complete outage, "
        "create a Linear issue for the Engineering team and post its link in the bugs "
        "channel on Discord. Send ambiguous reports to me for review."
    )
    plan = service.create_plan(settings, prompt)
    service.preview_plan(settings, plan["id"], title="x", body="Saving removes every line permanently.")
    service.activate_plan(settings, plan["id"], plan_hash=plan["plan_hash"], workspace="fixture", actor="pytest")
    body = _payload(issue_id=6001, issue_number=61)
    headers = _headers(body, delivery_id="fault-disabled")
    headers["X-API-Glue-Test-Fault"] = "discord_reject"
    status, result = ingest_github_delivery(settings.database_path, settings, raw_body=body, headers=headers)
    assert status == 202
    with reader(settings.database_path) as conn:
        row = conn.execute("SELECT fault FROM execution_runs WHERE id = ?", (result["run_id"],)).fetchone()
    assert row["fault"] is None
