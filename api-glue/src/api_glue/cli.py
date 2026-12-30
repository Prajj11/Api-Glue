"""Standalone CLI for an exported API-Glue project (and repo fixture demos)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from api_glue.config import AppMode, Settings
from api_glue.core import service
from api_glue.export_plan import ensure_exported_integration
from api_glue.storage.db import init_db
from api_glue.worker import RunWorker

SCENARIO_EXPECTED_STATES = {
    "critical": "completed",
    "outage": "completed",
    "feature_request": "skipped",
    "ambiguous": "review",
    "malicious": "review",
    "repair": "completed",
    "lost_reply": "reconcile",
    "auth_blocked": "auth_blocked",
    "rate_limited": "retry_wait",
}

SCENARIO_FAULTS = {
    "repair": "discord_reject",
    "lost_reply": "discord_lost_reply",
    "auth_blocked": "discord_auth",
    "rate_limited": "discord_rate_limit",
}


def _fixture_settings(db_path: Path) -> Settings:
    return Settings(
        app_mode=AppMode.FIXTURE,
        database_path=db_path,
        model_provider="fixture",
        enable_test_faults=True,
        produck_execution_enabled=False,
        embedded_worker=False,
    )


def _summary(settings: Settings, run_id: str) -> dict[str, Any]:
    detail = service.get_run(settings, run_id)
    return {
        "run_id": detail["id"],
        "state": detail["state"],
        "mode": detail["mode"],
        "workspace": "fixture",
        "decision": detail["decision"],
        "verified_steps": detail["verified_steps"],
        "total_steps": detail["total_steps"],
        "steps": [
            {
                "key": step["key"],
                "operation": step["operation"],
                "state": step["state"],
                "transport": step["transport"],
                "provider_id": step["receipt"]["provider_id"] if step["receipt"] else None,
                "provider_url": step["receipt"]["provider_url"] if step["receipt"] else None,
                "verified": bool(step["receipt"] and step["state"] == "verified"),
            }
            for step in detail["steps"]
        ],
        "repairs": [
            {
                "repair_type": item["repair_type"],
                "generated_by": item["generated_by"],
                "outcome": item["outcome"],
                "patch_hash": item["patch_hash"],
            }
            for item in detail["repairs"]
        ],
        "timeline": [entry["event_type"] for entry in detail["audit"]],
        "verified_scope": "fixture_offline",
        "writes_performed": "fixture_adapters_only",
    }


def run_fixture_demo(scenario: str, db_path: Path) -> tuple[int, dict[str, Any]]:
    """Execute one deterministic fixture scenario using signed ingress and the durable worker."""
    if scenario not in SCENARIO_EXPECTED_STATES:
        raise SystemExit(f"Unknown fixture scenario: {scenario}")
    settings = _fixture_settings(db_path)
    init_db(db_path)
    ensure_exported_integration(settings, activate=True)
    fault = SCENARIO_FAULTS.get(scenario)
    delivery = service.deliver_demo_event(settings, scenario=scenario, fault=fault)
    run_id = delivery.get("run_id")
    if not run_id:
        return 1, {"error": "delivery_failed", "delivery": delivery}
    worker = RunWorker(settings)
    for _ in range(8):
        detail = service.get_run(settings, run_id)
        state = detail["state"]
        if state == "repair_required" and scenario == "repair":
            repair = service.preview_repair(settings, run_id)
            service.resume_run(
                settings,
                run_id,
                actor="export-demo",
                patch_hash=repair["patch_hash"],
                version=repair["version"],
            )
            worker.run_once()
            continue
        if state in {"queued", "retry_wait", "running"}:
            worker.run_once()
            continue
        break
    summary = _summary(settings, run_id)
    summary["delivery_status"] = delivery.get("status")
    expected = SCENARIO_EXPECTED_STATES[scenario]
    summary["expected_state"] = expected
    summary["ok"] = summary["state"] == expected
    return (0 if summary["ok"] else 1), summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m api_glue", description="API-Glue exported project CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="Run a deterministic offline fixture scenario")
    demo.add_argument(
        "--fixture",
        required=True,
        choices=sorted(SCENARIO_EXPECTED_STATES),
        help=(
            "Fixture scenario to run (critical, outage, repair, feature_request, ambiguous, malicious, "
            "lost_reply, auth_blocked, rate_limited)"
        ),
    )
    demo.add_argument(
        "--db",
        default=None,
        help="SQLite path for the exported app (default: DATABASE_PATH or ./var/export.sqlite3)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "demo":
        db_path = Path(args.db) if args.db else Path("./var/export.sqlite3")
        code, summary = run_fixture_demo(args.fixture, db_path)
        print(json.dumps(summary, sort_keys=True, ensure_ascii=True))
        return code
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
