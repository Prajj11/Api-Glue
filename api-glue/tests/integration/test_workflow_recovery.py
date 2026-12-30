"""End-to-end fixture workflow, recovery matrix, and concurrency tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from api_glue.config import Settings
from api_glue.core import service
from api_glue.core.service import ServiceError
from api_glue.providers.factory import build_adapters
from api_glue.providers.fixture import (
    FixtureLinearAdapter,
    fixture_call_count,
    fixture_records,
)
from api_glue.storage.db import reader, transaction
from api_glue.worker import RunWorker


def _deliver(settings: Settings, scenario: str, fault: str | None = None) -> str:
    result = service.deliver_demo_event(settings, scenario=scenario, fault=fault)
    assert result["status"] == "accepted", result
    return str(result["run_id"])


def _force_due(db_path: object, run_id: str) -> None:
    with transaction(db_path) as conn:  # type: ignore[arg-type]
        conn.execute("UPDATE execution_runs SET next_attempt_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (run_id,))
        conn.execute("UPDATE execution_steps SET next_attempt_at = '2000-01-01T00:00:00+00:00' WHERE run_id = ?", (run_id,))


def test_happy_path_end_to_end_fixture(settings: Settings, worker: RunWorker, active_workflow: object) -> None:
    run_id = _deliver(settings, "critical")
    assert worker.run_once() is True
    detail = service.get_run(settings, run_id)
    assert detail["state"] == "completed"
    assert detail["mode"] == "fixture"
    assert detail["workspace"] == "fixture"
    assert detail["verified_steps"] == 2 and detail["total_steps"] == 2
    assert detail["partial_completed"] is False
    assert detail["decision"]["decision"] == "qualify"
    assert detail["decision"]["criterion"] == "permanent_data_loss"
    assert detail["decision"]["evidence"] in "Invoices vanish after saving\nAfter saving, every invoice line disappears permanently for all staff."
    steps = {step["key"]: step for step in detail["steps"]}
    assert steps["task"]["state"] == "verified"
    assert steps["notify"]["state"] == "verified"
    assert steps["task"]["transport"] == "fixture"
    assert steps["notify"]["transport"] == "fixture"
    assert steps["task"]["receipt"]["provider_id"] == "ENG-101"
    assert steps["notify"]["receipt"]["provider_id"] == "msg-fixture-1"
    assert steps["task"]["receipt"]["raw_response"]["read_back_verified"] is True
    assert steps["notify"]["receipt"]["raw_response"]["read_back_verified"] is True
    assert "ENG-101" in steps["notify"]["intent"]["content"]
    event_types = [entry["event_type"] for entry in detail["audit"]]
    for expected in [
        "event_received",
        "run_queued",
        "run_claimed",
        "decision_recorded",
        "step_started",
        "step_received",
        "step_verified",
        "run_completed",
    ]:
        assert expected in event_types
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", operation="discord_send", outcome="sent") == 1
    # A completed run cannot be claimed or replayed.
    assert worker.run_once() is False
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert service.list_runs(settings)["total"] == 1


def test_skipped_and_review_paths_make_zero_writes(settings: Settings, worker: RunWorker, active_workflow: object) -> None:
    skipped_id = _deliver(settings, "feature_request")
    assert worker.run_once() is True
    skipped = service.get_run(settings, skipped_id)
    assert skipped["state"] == "skipped"
    assert skipped["decision"]["decision"] == "skip"
    assert all(step["receipt"] is None for step in skipped["steps"])
    assert fixture_call_count(settings.database_path) == 0

    review_id = _deliver(settings, "ambiguous")
    assert worker.run_once() is True
    review = service.get_run(settings, review_id)
    assert review["state"] == "review"
    assert review["decision"]["decision"] == "review"
    assert fixture_call_count(settings.database_path) == 0

    # Stale version and invalid criterion are rejected without writes.
    try:
        service.decide_review(settings, review_id, decision="accept", actor="op", version=review["version"] + 5)
        raise AssertionError("expected stale_version")
    except ServiceError as exc:
        assert exc.code == "stale_version" and exc.status_code == 409
    try:
        service.decide_review(
            settings,
            review_id,
            decision="accept",
            actor="op",
            version=review["version"],
            criterion="not_an_enabled_criterion",
        )
        raise AssertionError("expected criterion_not_enabled")
    except ServiceError as exc:
        assert exc.code == "criterion_not_enabled" and exc.status_code == 422
    assert fixture_call_count(settings.database_path) == 0

    accepted = service.decide_review(
        settings, review_id, decision="accept", actor="operator", version=review["version"]
    )
    assert accepted["state"] == "queued" and accepted["criterion"] == "permanent_data_loss"
    assert worker.run_once() is True
    completed = service.get_run(settings, review_id)
    assert completed["state"] == "completed"
    assert completed["review_resolution"] == "accepted"
    assert completed["verified_steps"] == 2

    # Concurrent decision on the same version only lets one action win.
    dismiss_id = _deliver(settings, "malicious")
    assert worker.run_once() is True
    dismiss_run = service.get_run(settings, dismiss_id)
    assert dismiss_run["state"] == "review"
    assert "cannot change workflow policy" in dismiss_run["decision"]["explanation"]
    first = service.decide_review(settings, dismiss_id, decision="dismiss", actor="op", version=dismiss_run["version"])
    assert first["state"] == "skipped"
    try:
        service.decide_review(settings, dismiss_id, decision="accept", actor="op", version=dismiss_run["version"])
        raise AssertionError("expected invalid_transition")
    except ServiceError as exc:
        assert exc.code == "invalid_transition"
    assert worker.run_once() is False
    assert fixture_call_count(settings.database_path, provider="linear") == 1
    assert fixture_call_count(settings.database_path, provider="discord") == 1


def test_pause_and_resume_holds_pending_work_and_preserves_verified_receipt(
    settings: Settings, active_workflow: dict[str, Any], worker: RunWorker
) -> None:
    integration_id = active_workflow["integration_id"]

    # New events while paused are ignored.
    service.pause_integration(settings, integration_id, actor="op")
    paused_delivery = service.deliver_demo_event(settings, scenario="feature_request")
    assert paused_delivery["status"] == "ignored_no_active_workflow"
    service.resume_integration(settings, integration_id, actor="op")

    # Pause mid-run after the Linear step is verified and before Discord.
    run_id = _deliver(settings, "outage")
    base_adapters = build_adapters(settings)

    class PausingLinear(FixtureLinearAdapter):
        def create_issue(self, **kwargs: Any):  # type: ignore[no-untyped-def]
            receipt = super().create_issue(**kwargs)
            service.pause_integration(settings, integration_id, actor="op")
            return receipt

    wrapped = replace(base_adapters, linear=PausingLinear(settings.database_path))
    worker_with_hook = RunWorker(settings, adapters=wrapped)
    assert worker_with_hook.run_once() is True
    paused = service.get_run(settings, run_id)
    assert paused["state"] == "paused"
    steps = {step["key"]: step for step in paused["steps"]}
    assert steps["task"]["state"] == "verified"
    assert steps["notify"]["state"] == "pending"
    assert steps["notify"]["receipt"] is None
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord") == 0
    assert "run_paused" in [entry["event_type"] for entry in paused["audit"]]

    resumed = service.resume_integration(settings, integration_id, actor="op")
    assert resumed["enabled"] is True and resumed["requeued_runs"] == 1
    assert worker.run_once() is True
    completed = service.get_run(settings, run_id)
    assert completed["state"] == "completed"
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", operation="discord_send", outcome="sent") == 1


def test_discord_rejection_repair_preserves_linear_and_concurrent_resume_is_safe(
    settings: Settings, worker: RunWorker, active_workflow: object
) -> None:
    run_id = _deliver(settings, "repair", fault="discord_reject")
    assert worker.run_once() is True
    failed = service.get_run(settings, run_id)
    assert failed["state"] == "repair_required"
    assert failed["partial_completed"] is True
    steps = {step["key"]: step for step in failed["steps"]}
    assert steps["task"]["state"] == "verified"
    assert steps["task"]["receipt"]["provider_id"] == "ENG-101"
    assert steps["notify"]["state"] == "blocked"
    assert steps["notify"]["last_error_code"] == "discord_content_rejected"
    assert failed["fault"] == "discord_reject"
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="rejected") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 0

    proposal = service.preview_repair(settings, run_id)
    assert proposal["generated_by"] == "deterministic_rule"
    assert proposal["model_generated"] is False
    assert proposal["writes_performed"] == 0
    assert proposal["before_hash"] != proposal["after_hash"]
    assert proposal["repair_type"] == "shorten_discord_content"
    assert any(line.startswith("-") for line in proposal["diff"])
    assert any(line.startswith("+") for line in proposal["diff"])
    after = proposal["after"]["content"]
    assert "https://linear.app/fixture/issue/ENG-101" in after
    assert "api-glue/github/123456789/issue/7101/opened" in after
    applied_hash = proposal["patch_hash"]
    assert fixture_call_count(settings.database_path) == 2  # no writes from preview

    # Wrong patch hash and stale version are rejected.
    try:
        service.resume_run(settings, run_id, actor="op", patch_hash="0" * 64, version=proposal["version"])
        raise AssertionError("expected patch_hash_mismatch")
    except ServiceError as exc:
        assert exc.code == "patch_hash_mismatch" and exc.status_code == 409
    try:
        service.resume_run(settings, run_id, actor="op", patch_hash=applied_hash, version=0)
        raise AssertionError("expected stale_version")
    except ServiceError as exc:
        assert exc.code == "stale_version" and exc.status_code == 409
    assert fixture_call_count(settings.database_path) == 2

    # Two concurrent resume clicks with the same reviewed version: exactly one wins.
    def click(actor: str) -> tuple[bool, str]:
        try:
            result = service.resume_run(
                settings, run_id, actor=actor, patch_hash=applied_hash, version=proposal["version"]
            )
            return True, str(result["state"])
        except ServiceError as exc:
            return False, exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(click, ["alice", "bob"]))
    assert sum(1 for ok, _ in outcomes if ok) == 1
    assert any(not ok and code == "stale_version" for ok, code in outcomes)

    assert worker.run_once() is True
    completed = service.get_run(settings, run_id)
    assert completed["state"] == "completed"
    final_steps = {step["key"]: step for step in completed["steps"]}
    assert final_steps["task"]["receipt"]["provider_id"] == "ENG-101"
    assert final_steps["notify"]["state"] == "verified"
    assert final_steps["notify"]["receipt"]["provider_id"].startswith("msg-fixture-")
    assert final_steps["notify"]["receipt"]["raw_response"]["content"] == after
    # Exactly one Linear create and one successful Discord POST; first Discord attempt was rejected pre-dispatch.
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", operation="discord_send") == 2
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 1
    repairs = completed["repairs"]
    assert len(repairs) == 1 and repairs[0]["outcome"] == "applied"
    assert repairs[0]["approved_by"] in {"alice", "bob"}
    assert "repair_approved" in [item["event_type"] for item in completed["audit"]]
    assert "run_resumed" in [item["event_type"] for item in completed["audit"]]


def test_lost_reply_requires_reconciliation_and_never_blind_retries(
    settings: Settings, worker: RunWorker, active_workflow: object
) -> None:
    run_id = _deliver(settings, "lost_reply", fault="discord_lost_reply")
    assert worker.run_once() is True
    run = service.get_run(settings, run_id)
    assert run["state"] == "reconcile"
    assert run["partial_completed"] is True
    steps = {step["key"]: step for step in run["steps"]}
    assert steps["task"]["state"] == "verified"
    assert steps["task"]["receipt"]["provider_id"] == "ENG-101"
    assert steps["notify"]["state"] == "unknown"
    assert steps["notify"]["last_error_code"] == "discord_lost_reply"
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="lost_reply") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 0

    # Worker cannot pick up reconcile runs or repeat the write.
    assert worker.run_once() is False
    assert fixture_call_count(settings.database_path, provider="discord") == 1

    candidates = run["reconcile_candidates"]
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["id"] == "msg-fixture-1"
    assert candidate["marker"] == "api-glue/github/123456789/issue/7201/opened"
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 0

    # Wrong candidate and stale version fail safely and keep the run in reconcile.
    try:
        service.reconcile_run(settings, run_id, candidate_id="msg-does-not-exist", actor="op", version=run["version"])
        raise AssertionError("expected verification failure")
    except ServiceError as exc:
        assert exc.code == "verification_failed" and exc.status_code == 422
    try:
        service.reconcile_run(settings, run_id, candidate_id=candidate["id"], actor="op", version=0)
        raise AssertionError("expected stale_version")
    except ServiceError as exc:
        assert exc.code == "stale_version" and exc.status_code == 409
    still = service.get_run(settings, run_id)
    assert still["state"] == "reconcile" and still["version"] == run["version"]

    reconciled = service.reconcile_run(
        settings, run_id, candidate_id=candidate["id"], actor="operator", version=run["version"]
    )
    assert reconciled["state"] == "completed"
    assert reconciled["transport"] == "fixture"
    assert reconciled["read_back_verified"] is True
    assert reconciled["write_performed"] is False
    final = service.get_run(settings, run_id)
    assert final["state"] == "completed" and final["verified_steps"] == 2
    final_steps = {step["key"]: step for step in final["steps"]}
    assert final_steps["notify"]["receipt"]["provider_id"] == "msg-fixture-1"
    assert final_steps["notify"]["transport"] == "fixture"
    # Reconcile performed zero writes; only the original lost-reply dispatch exists.
    assert fixture_call_count(settings.database_path, provider="discord") == 1
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert "reconcile_verified" in [entry["event_type"] for entry in final["audit"]]
    # Already completed; second reconcile returns conflict.
    try:
        service.reconcile_run(settings, run_id, candidate_id=candidate["id"], actor="op", version=reconciled["version"])
        raise AssertionError("expected invalid_transition")
    except ServiceError as exc:
        assert exc.code == "invalid_transition"


def test_auth_blocked_stops_and_resume_preserves_linear_receipt(
    settings: Settings, worker: RunWorker, active_workflow: object
) -> None:
    run_id = _deliver(settings, "auth_blocked", fault="discord_auth")
    assert worker.run_once() is True
    blocked = service.get_run(settings, run_id)
    assert blocked["state"] == "auth_blocked"
    assert blocked["error_code"] == "auth_blocked"
    steps = {step["key"]: step for step in blocked["steps"]}
    assert steps["task"]["state"] == "verified"
    assert steps["notify"]["state"] == "blocked"
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="auth_blocked") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 0

    assert worker.run_once() is False
    try:
        service.resume_run(settings, run_id, actor="op", version=blocked["version"] + 2)
        raise AssertionError("expected stale_version")
    except ServiceError as exc:
        assert exc.code == "stale_version"

    resumed = service.resume_run(settings, run_id, actor="operator", version=blocked["version"])
    assert resumed["state"] == "queued"
    assert worker.run_once() is True
    completed = service.get_run(settings, run_id)
    assert completed["state"] == "completed"
    assert completed["fault"] is None
    final_steps = {step["key"]: step for step in completed["steps"]}
    assert final_steps["task"]["receipt"]["provider_id"] == "ENG-101"
    assert final_steps["notify"]["state"] == "verified"
    # Linear was not created twice.
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 1
    assert "auth_resumed" in [entry["event_type"] for entry in completed["audit"]]


def test_rate_limit_backoff_prevents_early_retry_and_exhausts_bounded_attempts(
    settings: Settings, worker: RunWorker, active_workflow: object
) -> None:
    run_id = _deliver(settings, "rate_limited", fault="discord_rate_limit")
    assert worker.run_once() is True
    waiting = service.get_run(settings, run_id)
    assert waiting["state"] == "retry_wait"
    assert waiting["error_code"] == "rate_limited"
    assert waiting["next_attempt_at"] and waiting["next_attempt_at"] > datetime.now(UTC).isoformat()
    steps = {step["key"]: step for step in waiting["steps"]}
    assert steps["task"]["state"] == "verified"
    assert steps["notify"]["state"] == "retry_wait"
    assert fixture_call_count(settings.database_path, provider="discord", outcome="rate_limited") == 1
    # Not due yet: no early retry.
    assert worker.run_once() is False
    assert fixture_call_count(settings.database_path, provider="discord", outcome="rate_limited") == 1

    _force_due(settings.database_path, run_id)
    assert worker.run_once() is True
    assert fixture_call_count(settings.database_path, provider="discord", outcome="rate_limited") == 2
    _force_due(settings.database_path, run_id)
    assert worker.run_once() is True
    exhausted = service.get_run(settings, run_id)
    assert exhausted["state"] == "failed"
    assert exhausted["error_code"] == "retry_exhausted"
    final_steps = {step["key"]: step for step in exhausted["steps"]}
    assert final_steps["task"]["state"] == "verified"
    assert final_steps["notify"]["state"] == "failed"
    assert final_steps["notify"]["attempts"] == 3
    assert fixture_call_count(settings.database_path, provider="discord", outcome="rate_limited") == 3
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert worker.run_once() is False


def test_restart_after_saved_receipt_verifies_without_repeating_create(
    settings: Settings, active_workflow: object
) -> None:
    class DropFirstVerifyWorker(RunWorker):
        drop = True

        def _verify_step(self, run_id: str, step_id: str) -> bool:
            if self.drop:
                self.drop = False
                return False
            return super()._verify_step(run_id, step_id)

    run_id = _deliver(settings, "critical")
    crashed = DropFirstVerifyWorker(settings)
    assert crashed.run_once() is True
    mid = service.get_run(settings, run_id)
    assert mid["state"] == "running"
    assert mid["steps"][0]["state"] == "received"
    assert mid["steps"][0]["receipt"]["provider_id"] == "ENG-101"
    assert mid["steps"][1]["state"] == "pending"
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    # Expire the lease to simulate a worker that died before read-back verification.
    with transaction(settings.database_path) as conn:
        conn.execute("UPDATE execution_runs SET lease_until = '2000-01-01T00:00:00+00:00' WHERE id = ?", (run_id,))

    restarted = RunWorker(settings)
    assert restarted.run_once() is True
    completed = service.get_run(settings, run_id)
    assert completed["state"] == "completed"
    assert completed["steps"][0]["receipt"]["provider_id"] == "ENG-101"
    assert completed["steps"][1]["receipt"]["provider_id"] == "msg-fixture-1"
    # The saved Linear receipt was verified by read-back; no second Linear create occurred.
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 1
    assert fixture_records(settings.database_path, provider="linear")[0]["id"] == "ENG-101"


def test_expired_lease_during_inflight_step_enters_reconcile_without_retry(
    settings: Settings, active_workflow: object
) -> None:
    run_id = _deliver(settings, "critical")
    with transaction(settings.database_path) as conn:
        conn.execute(
            "UPDATE execution_runs SET state = 'running', lease_until = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (run_id,),
        )
        conn.execute(
            "UPDATE execution_steps SET state = 'in_flight', attempts = 1, last_error_code = NULL WHERE run_id = ? AND step_key = 'task'",
            (run_id,),
        )
    restarted = RunWorker(settings)
    assert restarted.run_once() is False
    run = service.get_run(settings, run_id)
    assert run["state"] == "reconcile"
    assert run["error_code"] == "lease_expired"
    steps = {step["key"]: step for step in run["steps"]}
    assert steps["task"]["state"] == "unknown"
    assert steps["task"]["last_error_code"] == "lease_expired"
    assert steps["notify"]["state"] == "pending"
    assert fixture_call_count(settings.database_path) == 0
    # Even if the worker runs again, it does not retry the unknown write.
    assert restarted.run_once() is False
    assert fixture_call_count(settings.database_path) == 0


def test_two_workers_cannot_double_claim_or_double_write(
    settings: Settings, active_workflow: object
) -> None:
    run_id = _deliver(settings, "critical")
    workers = [RunWorker(settings, worker_id=f"worker-{index}") for index in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda w: w.run_once(), workers))
    assert sorted(results) == [False, True]
    run = service.get_run(settings, run_id)
    assert run["state"] == "completed"
    assert fixture_call_count(settings.database_path, provider="linear", operation="linear_create") == 1
    assert fixture_call_count(settings.database_path, provider="discord", outcome="sent") == 1
    with reader(settings.database_path) as conn:
        claims = conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log WHERE run_id = ? AND event_type = 'run_claimed'", (run_id,)
        ).fetchone()["n"]
    assert claims == 1
