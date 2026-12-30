"""Capability checks, transport labeling, and standalone export archive tests."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from api_glue.config import Settings
from api_glue.core.service import ServiceError
from api_glue.exporter.package import REPO_ROOT, _scan_files, build_export_archive


def _auth_headers(client: TestClient) -> dict[str, str]:
    token = client.post("/api/session/local").json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_fixture_connection_check_persists_transport_permissions_and_next_action(
    client: TestClient,
) -> None:
    headers = _auth_headers(client)
    before = client.get("/api/capabilities", headers=headers)
    assert before.status_code == 200
    initial = before.json()
    assert initial["checked"] is False
    assert initial["latest_probes"] == []
    assert initial["mode"] == "fixture"
    assert initial["workspace"] == "fixture"
    assert initial["produck_configured"] is False
    assert initial["model"]["available"] is False
    assert initial["model"]["fixture_planner"] is True
    assert "network-free" in initial["model"]["live_model_note"]
    assert initial["transport_policy"]["github_trigger"] == "internal"
    assert initial["transport_policy"]["linear"] == "fixture"
    assert initial["transport_policy"]["discord"] == "fixture"
    assert "no Linear routes" in initial["transport_policy"]["note"]

    checked = client.post("/api/connections/check", headers=headers)
    assert checked.status_code == 200, checked.text
    report = checked.json()
    assert report["mode"] == "fixture"
    assert report["workspace"] == "fixture"
    assert report["checked_at"]
    assert len(report["providers"]) == 9
    rows = {row["operation"]: row for row in report["providers"]}
    assert rows["github.issues.opened"]["transport"] == "internal"
    assert rows["github.issues.opened"]["status"] == "fixture_only"
    assert rows["github.read_issue"]["transport"] == "fixture"
    assert rows["linear.create_issue"]["transport"] == "fixture"
    assert rows["linear.read_issue"]["transport"] == "fixture"
    assert rows["discord.send_message"]["transport"] == "fixture"
    assert rows["discord.read_message"]["transport"] == "fixture"
    assert rows["model.plan_and_classify"]["transport"] == "internal"
    assert rows["produck.search"]["transport"] == "produck"
    assert rows["produck.execute"]["transport"] == "produck"
    assert all(row["required_permission"] for row in report["providers"])
    assert all("next_action" in row for row in report["providers"])
    assert rows["linear.create_issue"]["allowed_account_alias"] == "engineering"
    assert rows["discord.send_message"]["allowed_account_alias"] == "bugs"
    assert report["produck_mcp"]["configured"] is False
    assert report["produck_mcp"]["execution"]["status"] == "not_tested_fixture_mode"
    assert "does not expose Linear routes" in report["transport_policy"]["note"]

    after = client.get("/api/capabilities", headers=headers).json()
    assert after["checked"] is True
    assert len(after["latest_probes"]) == 9
    persisted = {row["operation"]: row for row in after["latest_probes"]}
    for operation, row in persisted.items():
        assert row["required_permission"], operation
        assert row["transport"], operation
        assert row["last_probe_at"], operation
        assert row["sanitized_receipt"] is not None
        assert row.get("label") is None
    assert persisted["linear.create_issue"]["required_permission"] == "Create issues in the configured team"
    assert persisted["discord.send_message"]["required_permission"] == "Send messages to the configured webhook channel"

    # A second check replaces each operation's latest persisted row rather than duplicating it.
    second = client.post("/api/connections/check", headers=headers)
    assert second.status_code == 200
    after_second = client.get("/api/capabilities", headers=headers).json()
    assert len(after_second["latest_probes"]) == 9


def _live_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_mode": "live",
        "database_path": tmp_path / "live.sqlite3",
        "operator_token": SecretStr("live-operator-token"),
        "embedded_worker": False,
        "model_provider": "fixture",
        "produck_execution_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_live_transport_policy_is_explicit_and_linear_never_uses_produck(tmp_path: Path) -> None:
    direct = _live_settings(tmp_path)
    from api_glue.core import service
    from api_glue.storage.db import init_db

    init_db(direct.database_path)
    capabilities = service.capabilities(direct)
    assert capabilities["transport_policy"]["github_trigger"] == "internal"
    assert capabilities["transport_policy"]["github_read"] == "direct"
    assert capabilities["transport_policy"]["linear"] == "direct"
    assert capabilities["transport_policy"]["discord"] == "direct"
    assert capabilities["workspace"] == "live-test"
    assert capabilities["produck_configured"] is False

    produck = _live_settings(
        tmp_path,
        database_path=tmp_path / "live-produck.sqlite3",
        produck_mcp_token=SecretStr("test-produck-token"),
        produck_execution_enabled=True,
    )
    init_db(produck.database_path)
    produck_caps = service.capabilities(produck)
    assert produck_caps["transport_policy"]["github_read"] == "produck"
    assert produck_caps["transport_policy"]["discord"] == "produck"
    assert produck_caps["transport_policy"]["linear"] == "direct"
    assert produck_caps["produck_configured"] is True

    # Live checks with blank credentials must not require network access and must stay honest.
    blank = _live_settings(tmp_path, database_path=tmp_path / "live-blank.sqlite3")
    init_db(blank.database_path)
    report = service.check_connections(blank)
    rows = {row["operation"]: row for row in report["providers"]}
    assert rows["github.issues.opened"]["status"] == "not_configured"
    assert rows["github.read_issue"]["transport"] == "direct"
    assert rows["github.read_issue"]["status"] in {"unavailable", "not_configured", "permission_missing"}
    assert rows["linear.create_issue"]["transport"] == "direct"
    assert rows["linear.create_issue"]["status"] == "not_configured"
    assert rows["discord.send_message"]["transport"] == "direct"
    assert rows["discord.send_message"]["status"] == "not_configured"
    assert rows["model.plan_and_classify"]["status"] == "fixture_only"
    assert rows["produck.search"]["status"] == "not_configured"
    assert rows["produck.execute"]["status"] == "not_configured"
    assert report["produck_mcp"]["execution"]["status"] == "not_configured"
    assert rows["linear.create_issue"]["next_action"]
    assert rows["github.issues.opened"]["next_action"]
    from api_glue.providers.checks import latest_capabilities

    persisted_live = {row["operation"]: row for row in latest_capabilities(blank.database_path)}
    assert persisted_live["linear.create_issue"]["required_permission"]
    assert persisted_live["linear.create_issue"]["next_action"]
    assert persisted_live["discord.send_message"]["transport"] == "direct"


def test_export_archive_is_standalone_and_sanitized(settings: Settings, active_workflow: dict) -> None:
    plan_id = active_workflow["id"]
    archive_bytes, filename = build_export_archive(settings, plan_id)
    assert filename == f"api-glue-{active_workflow['plan_hash']}.zip"
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        names = set(archive.namelist())
        required = {
            "manifest.json",
            "README.md",
            ".env.example",
            ".gitignore",
            "pyproject.toml",
            "uv.lock",
            "api_glue/__main__.py",
            "api_glue/cli.py",
            "api_glue/receiver.py",
            "api_glue/worker.py",
            "api_glue/resources/approved_plan.json",
            "api_glue/resources/manifest.json",
            "tests/test_export_runtime.py",
            "fixtures/critical.json",
            "fixtures/repair.json",
            "fixtures/lost_reply.json",
            "fixtures/auth_blocked.json",
            "fixtures/rate_limited.json",
        }
        assert required.issubset(names)
        assert not any(name.startswith("web/") for name in names)
        assert not any(name.startswith("var/") for name in names)
        assert ".env" not in names
        assert not any(name.endswith((".sqlite3", ".db", ".pyc")) for name in names)
        assert not any(name.startswith("/") or ".." in name.split("/") for name in names)

        approved = json.loads(archive.read("api_glue/resources/approved_plan.json"))
        assert approved["plan_hash"] == active_workflow["plan_hash"]
        assert approved["plan"]["criteria"] == ["permanent_data_loss", "complete_outage"]

        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["plan_hash"] == active_workflow["plan_hash"]
        assert manifest["verified_scope"] == "fixture_offline"
        assert manifest["operator_console_included"] is False
        assert manifest["live_credentials_included"] is False
        assert manifest["database_included"] is False
        assert manifest["checks_run"]["live_provider_checks_run"] is False
        assert manifest["checks_run"]["secret_scan_clean"] is True
        assert manifest["checks_run"]["archive_entries_safe"] is True

        env_example = archive.read(".env.example").decode()
        assert "LINEAR_API_KEY=\n" in env_example
        assert "DISCORD_WEBHOOK_URL=\n" in env_example
        assert "PRODUCK_MCP_TOKEN=\n" in env_example
        assert "APP_MODE=fixture" in env_example
        assert "operator" not in env_example.lower()

        readme = archive.read("README.md").decode()
        for scenario in ["critical", "repair", "lost_reply", "auth_blocked", "rate_limited"]:
            assert scenario in readme
        assert "fixture/offline only" in readme
        assert "Python" in readme

        fixtures = json.loads(archive.read("fixtures/rate_limited.json"))
        assert fixtures["expected_state"] == "retry_wait"
        assert fixtures["fault"] == "discord_rate_limit"
        assert fixtures["synthetic"] is True


def test_export_guards_and_content_scans(settings: Settings) -> None:
    from api_glue.core import service

    draft = service.create_plan(settings, "When a GitHub issue is opened describing data loss, create a Linear issue for Engineering and post in #bugs on Discord.")
    with pytest.raises(ServiceError) as preview_error:
        build_export_archive(settings, draft["id"])
    assert preview_error.value.code == "preview_required"

    service.preview_plan(
        settings,
        draft["id"],
        title="Saving removes every line permanently",
        body="Saving removes every line permanently.",
    )
    with pytest.raises(ServiceError) as approval_error:
        build_export_archive(settings, draft["id"])
    assert approval_error.value.code == "plan_not_approved"

    with pytest.raises(ServiceError) as unsafe_path:
        _scan_files({"../escape.txt": "value"}, [])
    assert unsafe_path.value.code == "export_unsafe_path"

    with pytest.raises(ServiceError) as secret_error:
        _scan_files({"README.md": "contains super-secret-value here"}, ["super-secret-value"])
    assert secret_error.value.code == "export_secret_detected"

    with pytest.raises(ServiceError) as absolute_error:
        _scan_files({"README.md": f"path {REPO_ROOT}/src/api_glue"}, [])
    assert absolute_error.value.code == "export_absolute_path"

    with pytest.raises(ServiceError) as missing_plan:
        build_export_archive(settings, "missing-plan")
    assert missing_plan.value.code == "plan_not_found"
