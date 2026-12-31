"""HTTP API contract: auth, structured errors, plan lifecycle, recovery, and export."""

from __future__ import annotations

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from api_glue.api.main import create_app
from api_glue.config import Settings
from api_glue.worker import RunWorker

PROMPT = (
    "When someone opens a GitHub issue describing data loss or a complete outage, "
    "create a Linear issue for the Engineering team and post its link in the bugs "
    "channel on Discord. Send ambiguous reports to me for review."
)


def _auth_headers(client: TestClient) -> dict[str, str]:
    response = client.post("/api/session/local")
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_is_public_and_control_routes_require_auth(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body == {
        "status": "ok",
        "service": "api-glue",
        "mode": "fixture",
        "workspace": "fixture",
    }
    assert "token" not in health.text.lower()
    assert health.headers["X-Correlation-ID"]

    correlation = client.get("/health", headers={"X-Correlation-ID": "corr-test-1"})
    assert correlation.headers["X-Correlation-ID"] == "corr-test-1"
    assert int(correlation.headers["X-Response-Time-Ms"]) >= 0

    protected = [
        ("GET", "/api/capabilities"),
        ("POST", "/api/connections/check"),
        ("POST", "/api/plans"),
        ("GET", "/api/plans/missing"),
        ("POST", "/api/plans/missing/preview"),
        ("POST", "/api/plans/missing/activate"),
        ("GET", "/api/plans/missing/export"),
        ("GET", "/api/integrations"),
        ("POST", "/api/integrations/missing/pause"),
        ("POST", "/api/integrations/missing/resume"),
        ("GET", "/api/runs"),
        ("GET", "/api/runs/missing"),
        ("POST", "/api/runs/missing/decision"),
        ("POST", "/api/runs/missing/repair"),
        ("POST", "/api/runs/missing/resume"),
        ("POST", "/api/runs/missing/reconcile"),
        ("POST", "/api/demo/deliver"),
    ]
    for method, path in protected:
        response = client.request(method, path, json={})
        assert response.status_code == 401, (method, path, response.text)
        error = response.json()["error"]
        assert error["code"] == "unauthorized"
        assert error["suggested_action"]
        assert error["correlation_id"]

    wrong = client.get("/api/capabilities", headers={"Authorization": "Bearer wrong"})
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "unauthorized"


def test_structured_validation_not_found_and_method_errors(client: TestClient) -> None:
    headers = _auth_headers(client)

    missing = client.get("/api/does-not-exist", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    invalid = client.post("/api/plans", headers=headers, json={"prompt": PROMPT, "unexpected": True})
    assert invalid.status_code == 422
    error = invalid.json()["error"]
    assert error["code"] == "invalid_request"
    assert error["fields"] and error["fields"][0]["location"] == "body.unexpected"

    empty = client.post("/api/plans", headers=headers, json={"prompt": "   "})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_prompt"

    invalid_criteria = client.post(
        "/api/plans", headers=headers, json={"prompt": PROMPT, "criteria": ["security_vulnerability"]}
    )
    assert invalid_criteria.status_code == 422
    error = invalid_criteria.json()["error"]
    assert error["code"] == "unsupported_criterion"
    assert error["allowed"] == ["permanent_data_loss", "complete_outage"]

    empty_criteria = client.post("/api/plans", headers=headers, json={"prompt": PROMPT, "criteria": []})
    assert empty_criteria.status_code == 422
    assert empty_criteria.json()["error"]["code"] == "missing_criteria"

    duplicate_criteria = client.post(
        "/api/plans",
        headers=headers,
        json={"prompt": PROMPT, "criteria": ["permanent_data_loss", "permanent_data_loss"]},
    )
    assert duplicate_criteria.status_code == 422
    assert duplicate_criteria.json()["error"]["code"] == "duplicate_criteria"

    bad_limit = client.get("/api/runs?limit=999", headers=headers)
    assert bad_limit.status_code == 422
    assert bad_limit.json()["error"]["code"] == "invalid_request"


def test_session_bootstrap_rules(settings: Settings) -> None:
    # Explicit token disables the local bootstrap on loopback.
    explicit = settings.model_copy(update={"operator_token": SecretStr("explicit-operator-token")})
    with TestClient(create_app(explicit)) as client:
        response = client.post("/api/session/local")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "local_bootstrap_disabled"
        assert client.get("/api/capabilities").status_code == 401
        ok = client.get("/api/capabilities", headers={"Authorization": "Bearer explicit-operator-token"})
        assert ok.status_code == 200

    # Non-loopback fixture bootstrap is rejected.
    with TestClient(create_app(settings), client=("203.0.113.5", 50000)) as remote:
        response = remote.post("/api/session/local")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "loopback_required"

    # Live mode requires explicit operator token at app construction.
    with pytest.raises(RuntimeError):
        create_app(
            Settings(
                app_mode="live",
                database_path=settings.database_path,
                operator_token=None,
                embedded_worker=False,
            )
        )

    live = Settings(
        app_mode="live",
        database_path=settings.database_path,
        operator_token=SecretStr("live-operator-token"),
        embedded_worker=False,
        model_provider="fixture",
        produck_execution_enabled=False,
    )
    with TestClient(create_app(live)) as live_client:
        assert live_client.get("/health").json()["mode"] == "live"
        assert live_client.get("/health").json()["workspace"] == "live-test"
        assert live_client.post("/api/session/local").status_code == 403
        assert live_client.post("/api/session/local").json()["error"]["code"] == "fixture_only"
        assert live_client.get("/api/capabilities").status_code == 401
        capabilities = live_client.get(
            "/api/capabilities", headers={"Authorization": "Bearer live-operator-token"}
        )
        assert capabilities.status_code == 200
        assert capabilities.json()["workspace"] == "live-test"
        assert capabilities.json()["model"]["available"] is False


def test_plan_lifecycle_criteria_override_activation_export_and_pause(client: TestClient) -> None:
    headers = _auth_headers(client)

    created = client.post(
        "/api/plans",
        headers=headers,
        json={"prompt": PROMPT, "criteria": ["permanent_data_loss"]},
    )
    assert created.status_code == 201, created.text
    plan = created.json()
    assert plan["plan"]["criteria"] == ["permanent_data_loss"]
    assert plan["version"] == 1
    assert plan["approved"] is False
    plan_id = plan["id"]
    plan_hash = plan["plan_hash"]

    # Activation before preview is rejected.
    activate_body = {"plan_hash": plan_hash, "workspace": "fixture", "actor": "api-test"}
    early = client.post(f"/api/plans/{plan_id}/activate", headers=headers, json=activate_body)
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "preview_required"

    # Export before preview and before approval are rejected with distinct errors.
    export_early = client.get(f"/api/plans/{plan_id}/export", headers=headers)
    assert export_early.status_code == 409
    assert export_early.json()["error"]["code"] == "preview_required"

    # A complete outage example is skipped because only data loss is enabled.
    outage_preview = client.post(
        f"/api/plans/{plan_id}/preview",
        headers=headers,
        json={"title": "Service completely unavailable", "body": "The entire service is completely down for all users."},
    )
    assert outage_preview.status_code == 200
    assert outage_preview.json()["decision"] == "skip"
    assert outage_preview.json()["criterion"] is None
    assert outage_preview.json()["writes_performed"] == 0

    # A data loss example qualifies while still performing zero writes.
    data_preview = client.post(
        f"/api/plans/{plan_id}/preview",
        headers=headers,
        json={
            "title": "Saving removes every line permanently",
            "body": "Saving removes every line permanently for all staff.",
        },
    )
    assert data_preview.status_code == 200
    preview = data_preview.json()
    assert preview["decision"] == "qualify"
    assert preview["criterion"] == "permanent_data_loss"
    assert preview["evidence"] == "removes every line"
    assert preview["writes_performed"] == 0
    assert preview["plan_id"] == plan_id and preview["plan_hash"] == plan_hash
    assert [step["operation"] for step in preview["projected_steps"]] == ["linear_create", "discord_send"]
    assert all(step["transport"] == "fixture" for step in preview["projected_steps"])

    export_unapproved = client.get(f"/api/plans/{plan_id}/export", headers=headers)
    assert export_unapproved.status_code == 409
    assert export_unapproved.json()["error"]["code"] == "plan_not_approved"

    # Wrong hash and wrong workspace are both conflict errors.
    stale = client.post(
        f"/api/plans/{plan_id}/activate",
        headers=headers,
        json={**activate_body, "plan_hash": "0" * 64},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_plan"
    mismatch = client.post(
        f"/api/plans/{plan_id}/activate",
        headers=headers,
        json={**activate_body, "workspace": "live-test"},
    )
    assert mismatch.status_code == 409 and mismatch.json()["error"]["code"] == "workspace_mismatch"

    activated = client.post(f"/api/plans/{plan_id}/activate", headers=headers, json=activate_body)
    assert activated.status_code == 200, activated.text
    assert activated.json()["active"] is True
    assert activated.json()["already_active"] is False
    again = client.post(f"/api/plans/{plan_id}/activate", headers=headers, json=activate_body)
    assert again.status_code == 200 and again.json()["already_active"] is True

    integrations = client.get("/api/integrations", headers=headers).json()
    item = next(row for row in integrations["items"] if row["id"] == plan_id)
    assert item["active"] is True
    assert item["paused"] is False
    assert item["enabled"] is True
    assert item["selected_version"] is True
    assert item["active_version_id"] == plan_id
    assert item["integration_name"]
    assert item["approval_scope"]["plan_hash"] == plan_hash
    assert item["approval_scope"]["workspace"] == "fixture"
    assert item["approval_scope"]["actor"] == "api-test"

    # Export is a sanitized ZIP containing the approved plan and offline runtime only.
    exported = client.get(f"/api/plans/{plan_id}/export", headers=headers)
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    assert exported.headers["X-Plan-Id"] == plan_id
    assert f'filename="api-glue-{plan_hash}.zip"' in exported.headers["content-disposition"]
    ephemeral_token = client.post("/api/session/local").json()["token"]
    assert ephemeral_token.encode() not in exported.content
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        names = set(archive.namelist())
        assert "api_glue/resources/approved_plan.json" in names
        assert "manifest.json" in names
        assert "tests/test_export_runtime.py" in names
        assert "fixtures/lost_reply.json" in names
        assert "api_glue/receiver.py" in names
        assert not any(name.startswith("web/") for name in names)
        assert not any(name.startswith("var/") for name in names)
        assert ".env" not in names and ".env.example" in names
        assert not any("operator" in name.lower() for name in names)
        assert all(not name.startswith("/") and ".." not in name.split("/") for name in names)
        manifest = archive.read("manifest.json").decode()
        assert plan_hash in manifest
        assert "fixture_offline" in manifest
        assert "secret_scan_clean" in manifest
        assert "live_provider_checks_run" in manifest

    # Pause blocks new fixture deliveries; resume re-enables.
    paused = client.post(
        f"/api/integrations/{plan['integration_id']}/pause", headers=headers, json={"actor": "api-test"}
    )
    assert paused.status_code == 200 and paused.json()["enabled"] is False
    listed = client.get("/api/integrations", headers=headers).json()["items"]
    paused_item = next(row for row in listed if row["id"] == plan_id)
    assert paused_item["paused"] is True and paused_item["active"] is False

    blocked_delivery = client.post(
        "/api/demo/deliver", headers=headers, json={"scenario": "critical", "delivery_id": "paused-1"}
    )
    assert blocked_delivery.status_code == 200
    assert blocked_delivery.json()["status"] == "ignored_no_active_workflow"

    resumed = client.post(
        f"/api/integrations/{plan['integration_id']}/resume", headers=headers, json={"actor": "api-test"}
    )
    assert resumed.status_code == 200
    assert resumed.json()["enabled"] is True
    assert resumed.json()["requeued_runs"] == 0
    listed_after = client.get("/api/integrations", headers=headers).json()["items"]
    active_item = next(row for row in listed_after if row["id"] == plan_id)
    assert active_item["active"] is True and active_item["paused"] is False

    # A second generated plan is a separate immutable draft with its own version/content.
    second = client.post(
        "/api/plans",
        headers=headers,
        json={"prompt": PROMPT, "criteria": ["complete_outage"]},
    )
    assert second.status_code == 201
    assert second.json()["id"] != plan_id
    assert second.json()["plan"]["criteria"] == ["complete_outage"]
    assert second.json()["plan_hash"] != plan_hash
    listed_two = client.get("/api/integrations", headers=headers).json()["items"]
    second_item = next(row for row in listed_two if row["id"] == second.json()["id"])
    assert second_item["active"] is False and second_item["selected_version"] is False


def test_demo_delivery_runs_api_and_repair_flow(client: TestClient, settings: Settings) -> None:
    headers = _auth_headers(client)
    created = client.post(
        "/api/plans", headers=headers, json={"prompt": PROMPT, "criteria": None}
    ).json()
    client.post(
        f"/api/plans/{created['id']}/preview",
        headers=headers,
        json={"title": "Saving removes every line permanently", "body": "Every line disappears permanently."},
    )
    client.post(
        f"/api/plans/{created['id']}/activate",
        headers=headers,
        json={"plan_hash": created["plan_hash"], "workspace": "fixture", "actor": "api-test"},
    )

    unknown = client.post("/api/demo/deliver", headers=headers, json={"scenario": "not-a-scenario"})
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "unknown_scenario"
    assert "critical" in unknown.json()["error"]["allowed"]

    invalid_fault = client.post(
        "/api/demo/deliver", headers=headers, json={"scenario": "critical", "fault": "not-a-fault"}
    )
    assert invalid_fault.status_code == 422
    assert invalid_fault.json()["error"]["code"] == "invalid_fault"

    delivered = client.post(
        "/api/demo/deliver",
        headers=headers,
        json={"scenario": "critical", "delivery_id": "api-delivery-1"},
    )
    assert delivered.status_code == 200, delivered.text
    delivery = delivered.json()
    assert delivery["http_status"] == 202
    assert delivery["status"] == "accepted"
    assert delivery["run_id"]
    run_id = delivery["run_id"]

    duplicate = client.post(
        "/api/demo/deliver",
        headers=headers,
        json={"scenario": "critical", "delivery_id": "api-delivery-1"},
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["http_status"] == 200
    assert duplicate.json()["status"] == "duplicate_ignored"
    assert duplicate.json()["run_id"] == run_id

    # A queued run can be observed before the worker processes it.
    queued_detail = client.get(f"/api/runs/{run_id}", headers=headers)
    assert queued_detail.status_code == 200
    assert queued_detail.json()["state"] == "queued"
    assert queued_detail.json()["prompt"]
    assert queued_detail.json()["plan"]["criteria"] == ["permanent_data_loss", "complete_outage"]

    worker = RunWorker(settings)
    assert worker.run_once() is True

    listing = client.get("/api/runs", headers=headers).json()
    assert listing["total"] == 1
    assert listing["workspace"] == "fixture"
    assert listing["items"][0]["id"] == run_id
    assert listing["items"][0]["state"] == "completed"
    assert listing["items"][0]["verified_steps"] == 2
    assert listing["items"][0]["decision"]["decision"] == "qualify"
    assert client.get("/api/runs?state=skipped", headers=headers).json()["total"] == 0
    page = client.get("/api/runs?limit=1&offset=0", headers=headers).json()
    assert page["limit"] == 1 and len(page["items"]) == 1

    detail = client.get(f"/api/runs/{run_id}", headers=headers).json()
    assert detail["state"] == "completed"
    assert len(detail["steps"]) == 2
    assert all(step["transport"] == "fixture" for step in detail["steps"])
    assert all(step["receipt"]["provider_id"] for step in detail["steps"])
    assert detail["repairs"] == []
    assert any(entry["event_type"] == "run_completed" for entry in detail["audit"])
    # No secrets or full webhook URLs are returned in run detail.
    assert "discord.com/api/webhooks" not in client.get(f"/api/runs/{run_id}", headers=headers).text

    # Invalid transitions and missing resources.
    assert client.get("/api/runs/does-not-exist", headers=headers).status_code == 404
    conflict = client.post(
        f"/api/runs/{run_id}/decision",
        headers=headers,
        json={"decision": "accept", "actor": "api-test", "version": detail["version"]},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "invalid_transition"
    repair_conflict = client.post(f"/api/runs/{run_id}/repair", headers=headers, json={})
    assert repair_conflict.status_code == 409
    assert repair_conflict.json()["error"]["code"] == "invalid_transition"
    resume_conflict = client.post(
        f"/api/runs/{run_id}/resume",
        headers=headers,
        json={"actor": "api-test", "version": detail["version"]},
    )
    assert resume_conflict.status_code == 409

    # Repair recovery via HTTP: Linear receipt preserved, only Discord resumes.
    repair_delivery = client.post(
        "/api/demo/deliver",
        headers=headers,
        json={"scenario": "repair", "delivery_id": "api-repair-1", "fault": "discord_reject"},
    )
    assert repair_delivery.status_code == 200
    assert repair_delivery.json()["http_status"] == 202
    repair_run_id = repair_delivery.json()["run_id"]
    assert worker.run_once() is True
    failed = client.get(f"/api/runs/{repair_run_id}", headers=headers).json()
    assert failed["state"] == "repair_required"
    assert failed["partial_completed"] is True
    linear_step = next(step for step in failed["steps"] if step["operation"] == "linear_create")
    assert linear_step["state"] == "verified"
    assert linear_step["receipt"]["provider_id"].startswith("ENG-")

    proposal = client.post(f"/api/runs/{repair_run_id}/repair", headers=headers, json={})
    assert proposal.status_code == 200
    proposal_body = proposal.json()
    assert proposal_body["writes_performed"] == 0
    assert proposal_body["repair_type"] == "shorten_discord_content"
    assert proposal_body["patch_hash"] == proposal_body["after_hash"]
    assert any(line.startswith("-") for line in proposal_body["diff"])
    assert any(line.startswith("+") for line in proposal_body["diff"])

    wrong_patch = client.post(
        f"/api/runs/{repair_run_id}/resume",
        headers=headers,
        json={"actor": "api-test", "version": proposal_body["version"], "patch_hash": "wrong"},
    )
    assert wrong_patch.status_code == 409
    assert wrong_patch.json()["error"]["code"] == "patch_hash_mismatch"

    resumed = client.post(
        f"/api/runs/{repair_run_id}/resume",
        headers=headers,
        json={
            "actor": "api-test",
            "version": proposal_body["version"],
            "patch_hash": proposal_body["patch_hash"],
        },
    )
    assert resumed.status_code == 200
    assert worker.run_once() is True
    completed = client.get(f"/api/runs/{repair_run_id}", headers=headers).json()
    assert completed["state"] == "completed"
    assert completed["verified_steps"] == 2
    repair_step = next(step for step in completed["steps"] if step["operation"] == "discord_send")
    assert repair_step["receipt"]["provider_id"].startswith("msg-fixture-")
    assert completed["repairs"][0]["outcome"] == "applied"


def test_reconcile_and_decision_routes(client: TestClient, settings: Settings) -> None:
    headers = _auth_headers(client)
    created = client.post("/api/plans", headers=headers, json={"prompt": PROMPT}).json()
    client.post(
        f"/api/plans/{created['id']}/preview",
        headers=headers,
        json={"title": "Saving removes every line permanently", "body": "Every line disappears permanently."},
    )
    client.post(
        f"/api/plans/{created['id']}/activate",
        headers=headers,
        json={"plan_hash": created["plan_hash"], "workspace": "fixture", "actor": "api-test"},
    )
    worker = RunWorker(settings)

    lost = client.post(
        "/api/demo/deliver",
        headers=headers,
        json={"scenario": "lost_reply", "fault": "discord_lost_reply"},
    )
    assert lost.status_code == 200
    assert lost.json()["http_status"] == 202
    lost_id = lost.json()["run_id"]
    assert worker.run_once() is True
    reconcile_run = client.get(f"/api/runs/{lost_id}", headers=headers).json()
    assert reconcile_run["state"] == "reconcile"
    candidate_id = reconcile_run["reconcile_candidates"][0]["id"]

    wrong_candidate = client.post(
        f"/api/runs/{lost_id}/reconcile",
        headers=headers,
        json={"candidate_id": "missing", "actor": "api-test", "version": reconcile_run["version"]},
    )
    assert wrong_candidate.status_code == 422
    assert wrong_candidate.json()["error"]["code"] == "verification_failed"

    reconciled = client.post(
        f"/api/runs/{lost_id}/reconcile",
        headers=headers,
        json={"candidate_id": candidate_id, "actor": "api-test", "version": reconcile_run["version"]},
    )
    assert reconciled.status_code == 200
    assert reconciled.json()["state"] == "completed"
    final = client.get(f"/api/runs/{lost_id}", headers=headers).json()
    assert final["state"] == "completed"

    # Review decision through the API: validation, stale version, then dismissal.
    review_delivery = client.post("/api/demo/deliver", headers=headers, json={"scenario": "ambiguous"})
    assert review_delivery.status_code == 200
    assert review_delivery.json()["http_status"] == 202
    review_id = review_delivery.json()["run_id"]
    assert worker.run_once() is True
    review = client.get(f"/api/runs/{review_id}", headers=headers).json()
    assert review["state"] == "review"

    invalid_decision = client.post(
        f"/api/runs/{review_id}/decision",
        headers=headers,
        json={"decision": "maybe", "actor": "api-test", "version": review["version"]},
    )
    assert invalid_decision.status_code == 422
    assert invalid_decision.json()["error"]["code"] == "invalid_decision"

    stale_decision = client.post(
        f"/api/runs/{review_id}/decision",
        headers=headers,
        json={"decision": "dismiss", "actor": "api-test", "version": review["version"] + 3},
    )
    assert stale_decision.status_code == 409
    assert stale_decision.json()["error"]["code"] == "stale_version"

    dismissed = client.post(
        f"/api/runs/{review_id}/decision",
        headers=headers,
        json={"decision": "dismiss", "actor": "api-test", "version": review["version"]},
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["state"] == "skipped"
    assert dismissed.json()["review_resolution"] == "dismissed"


def test_produck_live_probe_requires_auth_and_handles_unconfigured(client: TestClient) -> None:
    unauth = client.post("/api/produck/live-probe")
    assert unauth.status_code == 401

    headers = _auth_headers(client)
    resp = client.post("/api/produck/live-probe", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False
    assert body["reachable"] is False
    assert body["execution"]["status"] == "not_configured"
    assert "live_route_demo" not in body


def test_produck_explorer_routes_auth_validation_and_unconfigured(client: TestClient) -> None:
    assert client.post("/api/produck/search", json={"query": "weather"}).status_code == 401
    assert client.post("/api/produck/execute", json={"route_id": "frankfurter:get:/rates"}).status_code == 401
    assert client.post("/api/produck/chain-demo", json={}).status_code == 401

    headers = _auth_headers(client)

    search_resp = client.post(
        "/api/produck/search", headers=headers, json={"query": "exchange rate", "provider": "frankfurter", "limit": 5}
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["configured"] is False

    bad_exec = client.post(
        "/api/produck/execute", headers=headers, json={"route_id": "discord:post:/webhooks/1/2"}
    )
    assert bad_exec.status_code == 422
    assert bad_exec.json()["error"]["code"] == "read_only_route_required"

    ok_exec = client.post("/api/produck/execute", headers=headers, json={"route_id": "frankfurter:get:/rates"})
    assert ok_exec.status_code == 200
    assert ok_exec.json()["configured"] is False

    chain_resp = client.post(
        "/api/produck/chain-demo", headers=headers, json={"city": "Bengaluru", "base": "USD", "quote": "INR"}
    )
    assert chain_resp.status_code == 200
    assert chain_resp.json()["configured"] is False
