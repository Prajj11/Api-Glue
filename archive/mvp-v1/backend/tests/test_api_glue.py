"""Comprehensive test matrix for API-Glue backend and standalone export."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from app.adapters.produck_mcp import ProduckDiscordAdapter, ProduckMcpClient
from app.config import Settings
from app.main import INITIAL_PROMPT, create_app
from app.security import sign_github_payload


def _make_client(tmp_path: Path) -> TestClient:
    settings = Settings(db_path=tmp_path / "test_api_glue.db", github_webhook_secret="test-secret")
    app = create_app(settings)
    return TestClient(app)


def _signed_headers(payload: bytes, delivery_id: str, secret: str = "test-secret", sig_override: str | None = None) -> dict[str, str]:
    return {
        "X-GitHub-Delivery": delivery_id,
        "X-GitHub-Event": "issues",
        "X-Hub-Signature-256": sig_override or sign_github_payload(payload, secret),
        "Content-Type": "application/json",
    }


def test_valid_duplicate_and_bad_signature(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    workflows = client.get("/api/workflows").json()
    assert len(workflows) == 1
    wf_id = workflows[0]["id"]
    assert client.post(f"/api/workflows/{wf_id}/approve").status_code == 200

    payload = json.dumps(
        {
            "action": "opened",
            "issue": {
                "number": 42,
                "title": "Complete outage on checkout",
                "body": "Users report data loss in production.",
                "html_url": "https://github.com/acme/repo/issues/42",
            },
        }
    ).encode("utf-8")

    # 1. Invalid signature -> 401
    bad_res = client.post(
        "/api/webhooks/github",
        content=payload,
        headers=_signed_headers(payload, "del-bad", sig_override="sha256=deadbeef"),
    )
    assert bad_res.status_code == 401

    # 2. Valid signed event -> Linear + Discord succeeded & read-back verified
    ok_res = client.post(
        "/api/webhooks/github",
        content=payload,
        headers=_signed_headers(payload, "del-valid-1"),
    )
    assert ok_res.status_code == 200
    body = ok_res.json()
    assert body["status"] == "succeeded"
    steps = body["run"]["steps"]
    assert steps[0]["status"] == "succeeded"
    assert steps[0]["external_id"] == "ENG-101"
    assert steps[0]["read_back_verified"] is True
    assert steps[0]["transport"] == "fixture"
    assert steps[1]["status"] == "succeeded"
    assert steps[1]["read_back_verified"] is True

    # 3. Duplicate delivery -> ignored, no duplicate Linear issue
    dup_res = client.post(
        "/api/webhooks/github",
        content=payload,
        headers=_signed_headers(payload, "del-valid-1"),
    )
    assert dup_res.status_code == 200
    assert dup_res.json()["status"] == "duplicate_ignored"
    assert client.app.state.container.fixture_linear.create_calls == 1  # type: ignore[attr-defined]


def test_ambiguous_issue_and_human_review(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    wf_id = client.get("/api/workflows").json()[0]["id"]
    client.post(f"/api/workflows/{wf_id}/approve")

    res = client.post("/api/test/deliver", json={"scenario": "ambiguous", "workflow_id": wf_id})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "needs_review"
    assert client.app.state.container.fixture_linear.create_calls == 0  # type: ignore[attr-defined]

    run_id = data["run"]["id"]
    approved = client.post(f"/api/runs/{run_id}/approve-review")
    assert approved.status_code == 200
    assert approved.json()["status"] == "succeeded"
    assert client.app.state.container.fixture_linear.create_calls == 1  # type: ignore[attr-defined]


def test_second_prompt_and_unsupported_prompt(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # Unsupported service -> 422 with exact limitation
    bad = client.post(
        "/api/workflows/plan",
        json={"prompt": "When a GitHub issue opens, create a Jira ticket and post to Slack."},
    )
    assert bad.status_code == 422
    detail = bad.json()["detail"]
    assert detail["supported"] is False
    assert "jira" in detail["limitation"].lower()

    # Second distinct valid prompt -> security criteria + [SECURITY] template
    good = client.post(
        "/api/workflows/plan",
        json={
            "prompt": (
                "When someone opens a GitHub issue about a security vulnerability or auth bypass, "
                "create a Linear issue for Engineering and post its link to Discord bugs."
            )
        },
    )
    assert good.status_code == 200
    plan = good.json()
    assert plan["title_template"] == "[SECURITY] {issue_title}"
    assert "security" in plan["severity_keywords"]
    assert plan["prompt"] != INITIAL_PROMPT


def test_discord_failure_worker_restart_and_resume_preserves_linear_id(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    wf_id = client.get("/api/workflows").json()[0]["id"]
    client.post(f"/api/workflows/{wf_id}/approve")

    fail_res = client.post("/api/test/deliver", json={"scenario": "discord_fail", "workflow_id": wf_id})
    assert fail_res.status_code == 200
    run = fail_res.json()["run"]
    assert run["status"] == "failed_recoverable"
    linear_id = run["steps"][0]["external_id"]
    assert linear_id == "ENG-101"
    assert run["steps"][1]["status"] == "failed"

    # Restart worker
    restart = client.post("/api/worker/restart")
    assert restart.status_code == 200
    assert restart.json()["worker_generation"] == 2

    # Resume only failed step
    resumed = client.post(f"/api/runs/{run['id']}/resume")
    assert resumed.status_code == 200
    resumed_run = resumed.json()
    assert resumed_run["status"] == "succeeded"
    assert resumed_run["steps"][0]["external_id"] == linear_id
    assert resumed_run["steps"][1]["status"] == "succeeded"
    assert client.app.state.container.fixture_linear.create_calls == 1  # type: ignore[attr-defined]


def test_lost_response_timeout_requires_reconciliation(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    wf_id = client.get("/api/workflows").json()[0]["id"]
    client.post(f"/api/workflows/{wf_id}/approve")

    res = client.post("/api/test/deliver", json={"scenario": "discord_timeout", "workflow_id": wf_id})
    assert res.status_code == 200
    run = res.json()["run"]
    assert run["status"] == "needs_reconciliation"
    assert run["steps"][1]["status"] == "ambiguous_timeout"

    # Confirm external write manually
    rec = client.post(
        f"/api/runs/{run['id']}/reconcile",
        json={"action": "confirm", "external_id": "disc-manual-1"},
    )
    assert rec.status_code == 200
    assert rec.json()["status"] == "succeeded"
    assert rec.json()["steps"][1]["external_id"] == "disc-manual-1"


def test_export_zip_runs_offline_in_clean_temp_dir(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    wf_id = client.get("/api/workflows").json()[0]["id"]
    client.post(f"/api/workflows/{wf_id}/approve")

    resp = client.get(f"/api/workflows/{wf_id}/export")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"

    export_dir = tmp_path / "clean_export"
    export_dir.mkdir()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        zf.extractall(export_dir)

    assert (export_dir / "plan.json").exists()
    assert (export_dir / "requirements.txt").exists()
    assert (export_dir / ".env.example").exists()
    assert (export_dir / "test_exported.py").exists()

    # Run pytest in a clean subprocess with PYTHONPATH removed
    clean_env = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONPATH"}
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-v"],
        cwd=str(export_dir),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Exported tests failed:\n{proc.stdout}\n{proc.stderr}"


def test_produck_mcp_http_adapter_search_and_execute() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-produck-key"
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        tool = body["params"]["name"]
        if tool == "search":
            payload = {"result": {"mode": "routes", "candidates": [{"routeId": "discord:post:/channels/{channel_id}/messages"}]}}
        else:
            payload = {"result": {"sent": {"id": "disc-pdk-777", "guild_id": "g1"}, "verified": True}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(payload)}]}})

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    client = ProduckMcpClient(api_key="test-produck-key", http_client=mock_http)

    search_res = client.search('async () => await produck.search("discord", { provider: "discord" })')
    assert search_res["result"]["candidates"][0]["routeId"] == "discord:post:/channels/{channel_id}/messages"

    adapter = ProduckDiscordAdapter(client)
    res = adapter.send_and_verify_message(channel_id="12345", content="Alert", idempotency_key="k1")
    assert res.transport == "produck_mcp"
    assert res.external_id == "disc-pdk-777"
    assert res.read_back_verified is True
    assert len(calls) == 2


def test_discovery_endpoint_testing_demos_and_codegen(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # Discovery
    disc = client.post("/api/discover", json={"query": "weather linear"}).json()
    assert len(disc["routes"]) >= 1
    assert any("Linear" in n for n in disc["unsupported_notes"])

    # Endpoint testing: missing param -> 400, valid -> 200 & history recorded
    bad = client.post("/api/test/endpoint", json={"route_id": "open-meteo-geocoding:get:/v1/search", "params": {}}).json()
    assert bad["status_code"] == 400
    good = client.post("/api/test/endpoint", json={"route_id": "open-meteo-geocoding:get:/v1/search", "params": {"name": "Tokyo"}}).json()
    assert good["status_code"] == 200
    assert len(client.get("/api/test/history").json()) == 2

    # Demo 1 & Demo 2
    d1 = client.post("/api/demos/run", json={"demo": "weather_fahrenheit", "city": "San Francisco"}).json()
    assert d1["steps"][2]["output"]["temp_f"] > d1["steps"][2]["output"]["temp_c"]
    d2 = client.post("/api/demos/run", json={"demo": "product_price_currency", "target_currency": "EUR"}).json()
    assert d2["steps"][2]["output"]["target_currency"] == "EUR"

    # Python & Node.js codegen
    py_gen = client.post("/api/codegen", json={"language": "python", "template": "weather_fahrenheit"}).json()
    assert any(f["path"] == "main.py" for f in py_gen["files"])
    js_gen = client.post("/api/codegen", json={"language": "nodejs", "template": "product_price_currency"}).json()
    assert any(f["path"] == "package.json" for f in js_gen["files"])
