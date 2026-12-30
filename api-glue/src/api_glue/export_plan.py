"""Load and activate the approved plan embedded in an exported project."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from api_glue import __version__
from api_glue.config import Settings
from api_glue.core.models import Criterion, Operation, PlanSchemaVersion, SourceConfig, StepConfig, WorkflowPlan
from api_glue.storage.db import add_audit, init_db, reader, transaction, utc_now

RESOURCE_DIR = Path(__file__).resolve().parent / "resources"
PLAN_RESOURCE = RESOURCE_DIR / "approved_plan.json"
MANIFEST_RESOURCE = RESOURCE_DIR / "manifest.json"


def _default_plan() -> WorkflowPlan:
    return WorkflowPlan(
        schema_version=PlanSchemaVersion.V1,
        source=SourceConfig(repo_alias="demo"),
        criteria=[Criterion.PERMANENT_DATA_LOSS, Criterion.COMPLETE_OUTAGE],
        steps=[
            StepConfig(
                key="task",
                operation=Operation.LINEAR_CREATE,
                team_alias="engineering",
                title_template="[GitHub #{number}] {title}",
            ),
            StepConfig(
                key="notify",
                operation=Operation.DISCORD_SEND,
                channel_alias="bugs",
                depends_on="task",
                include=["title", "task_url", "marker"],
            ),
        ],
    )


def load_exported_plan() -> tuple[WorkflowPlan, dict[str, Any]]:
    """Return the embedded approved plan and its sanitized manifest metadata."""
    manifest: dict[str, Any] = {
        "package_version": __version__,
        "runtime_version": __version__,
        "verified_scope": "fixture_offline",
    }
    if MANIFEST_RESOURCE.is_file():
        try:
            loaded = json.loads(MANIFEST_RESOURCE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest.update(loaded)
        except (OSError, ValueError):
            pass
    if PLAN_RESOURCE.is_file():
        data = json.loads(PLAN_RESOURCE.read_text(encoding="utf-8"))
        plan_data = data.get("plan") if isinstance(data, dict) else data
        plan = WorkflowPlan.model_validate(plan_data)
        expected_hash = manifest.get("plan_hash") or (
            data.get("plan_hash") if isinstance(data, dict) else None
        )
        if expected_hash and plan.plan_hash() != expected_hash:
            raise RuntimeError("Embedded approved plan hash does not match the manifest.")
        manifest.setdefault("plan_hash", plan.plan_hash())
        return plan, manifest
    plan = _default_plan()
    manifest.setdefault("plan_hash", plan.plan_hash())
    return plan, manifest


def ensure_exported_integration(settings: Settings, *, activate: bool = True) -> dict[str, Any]:
    """Idempotently seed the embedded plan as the exported app's approved version."""
    plan, manifest = load_exported_plan()
    plan_json = plan.model_dump_json()
    plan_hash = plan.plan_hash()
    init_db(settings.database_path)
    integration_id = str(uuid5(NAMESPACE_URL, f"api-glue-export/{plan_hash}/integration"))
    version_id = str(uuid5(NAMESPACE_URL, f"api-glue-export/{plan_hash}/version"))
    with reader(settings.database_path) as conn:
        existing = conn.execute(
            "SELECT id, active_version_id FROM integrations WHERE id = ?", (integration_id,)
        ).fetchone()
        existing_version = conn.execute(
            "SELECT id FROM workflow_versions WHERE id = ?", (version_id,)
        ).fetchone()
    now = utc_now()
    with transaction(settings.database_path) as conn:
        if existing is None:
            conn.execute(
                "INSERT INTO integrations(id, name, active_version_id, enabled, created_at) "
                "VALUES (?, ?, ?, 0, ?)",
                (integration_id, "Exported API-Glue workflow", None, now),
            )
            add_audit(
                conn,
                run_id=None,
                step_id=None,
                event_type="export_plan_loaded",
                transport="internal",
                metadata={"plan_hash": plan_hash, "package_version": manifest.get("package_version")},
            )
        if existing_version is None:
            scope = {
                "workspace": "exported-fixture" if settings.is_fixture else "exported-live",
                "plan_hash": plan_hash,
                "actor": "export-bundle",
                "approved_at": now,
            }
            conn.execute(
                "INSERT INTO workflow_versions(id, integration_id, version, prompt, plan_json, plan_hash, "
                "approved_at, approval_scope_json, previewed_at, preview_json, created_at) "
                "VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    version_id,
                    integration_id,
                    "Approved plan embedded in exported project.",
                    plan_json,
                    plan_hash,
                    now,
                    json.dumps(scope, sort_keys=True),
                    now,
                    json.dumps({"embedded": True, "writes_performed": 0}, sort_keys=True),
                    now,
                ),
            )
        if activate:
            conn.execute(
                "UPDATE integrations SET enabled = 1, active_version_id = ? WHERE id = ?",
                (version_id, integration_id),
            )
    return {
        "integration_id": integration_id,
        "plan_id": version_id,
        "plan_hash": plan_hash,
        "active": activate,
        "plan": plan.model_dump(mode="json"),
        "manifest": manifest,
    }
