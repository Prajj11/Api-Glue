"""Build a sanitized, standalone ZIP of an approved API-Glue workflow."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from api_glue import __version__
from api_glue.config import Settings
from api_glue.core.models import WorkflowPlan
from api_glue.core.service import DEMO_SCENARIOS, ServiceError, _load_version_row
from api_glue.core.templates import validate_plan_policy
from api_glue.storage.db import reader

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PACKAGE_ROOT.parents[1]
EXPORT_TEST_TEMPLATE = Path(__file__).resolve().parent / "export_test_template.py.txt"

# Curated runtime modules only: no operator console, live database, API secrets, or exporter internals.
RUNTIME_FILES = [
    "__init__.py",
    "__main__.py",
    "cli.py",
    "config.py",
    "export_plan.py",
    "receiver.py",
    "worker.py",
    "core/__init__.py",
    "core/classifier.py",
    "core/ingest.py",
    "core/model_client.py",
    "core/models.py",
    "core/planner.py",
    "core/security.py",
    "core/service.py",
    "core/templates.py",
    "storage/__init__.py",
    "storage/db.py",
    "storage/migrate.py",
    "providers/__init__.py",
    "providers/base.py",
    "providers/checks.py",
    "providers/direct.py",
    "providers/fixture.py",
    "providers/factory.py",
    "providers/produck.py",
]

EXPECTED_FIXTURE_STATES = {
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

FIXTURE_FAULTS = {
    "repair": "discord_reject",
    "lost_reply": "discord_lost_reply",
    "auth_blocked": "discord_auth",
    "rate_limited": "discord_rate_limit",
}

EXPORT_ENV_EXAMPLE = """# Exported API-Glue project configuration
# Never commit real credentials. Keep values in local environment variables or an untracked .env.

# Start in the offline fixture workspace. Switch to live only with a dedicated test repository,
# Linear team, Discord channel webhook, and an HTTPS receiver.
APP_MODE=fixture

# This exported app has its own execution database separate from the builder workspace.
DATABASE_PATH=./var/export.sqlite3

# Live ingress and provider settings (all blank by default)
GITHUB_REPOSITORY=
GITHUB_REPOSITORY_ID=
GITHUB_WEBHOOK_SECRET=
GITHUB_READ_TOKEN=
LINEAR_API_KEY=
LINEAR_TEAM_ID=
DISCORD_WEBHOOK_URL=

# Fixture model is the default and makes no network calls.
MODEL_PROVIDER=fixture
MODEL_ID=
MODEL_API_KEY=
MODEL_MAX_CALLS=30

ENABLE_TEST_FAULTS=false

# Produck hosted MCP (optional live transport for managed GitHub/Discord routes).
# Linear is never available through Produck and always uses the direct GraphQL adapter.
PRODUCK_MCP_URL=https://agentic.tryproduck.com/mcp
PRODUCK_MCP_TOKEN=
PRODUCK_EXECUTION_ENABLED=false
"""

EXPORT_GITIGNORE = """# Local env and secrets
.env
.env.local

# Local runtime database and logs
var/
*.sqlite3
*.sqlite3-wal
*.sqlite3-shm
*.log

# Python caches
__pycache__/
*.py[cod]
.pytest_cache/
.mypy_cache/
.ruff_cache/
.venv/
"""

EXPORT_PYPROJECT_FALLBACK = """[project]
name = "api-glue-export"
version = "0.1.0"
description = "Exported API-Glue GitHub -> Linear -> Discord workflow"
readme = "README.md"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115.0",
    "uvicorn[standard]>=0.32.0",
    "pydantic>=2.10.0",
    "pydantic-settings>=2.6.0",
    "httpx>=0.28.0",
    "python-dotenv>=1.0.0",
    "httpx-sse>=0.4.0",
]

[project.optional-dependencies]
test = [
    "pytest>=8.3.0",
    "pytest-asyncio>=0.24.0",
]
"""


def _secret_values(settings: Settings) -> list[str]:
    values: list[str] = []
    for field_name in (
        "operator_token",
        "github_webhook_secret",
        "github_read_token",
        "linear_api_key",
        "discord_webhook_url",
        "model_api_key",
        "produck_mcp_token",
    ):
        secret = getattr(settings, field_name, None)
        if secret is not None:
            value = secret.get_secret_value()
            if value and len(value) >= 6:
                values.append(value)
    if settings.discord_webhook_parts() is not None:
        token = settings.discord_webhook_parts()[1]
        if len(token) >= 6:
            values.append(token)
    # Include the effective fixture secret only if it was explicitly configured.
    if settings.github_webhook_secret and settings.github_webhook_secret.get_secret_value():
        values.append(settings.github_webhook_secret.get_secret_value())
    return sorted(set(values))


def _read_repo_file(relative: str) -> str | None:
    path = REPO_ROOT / relative
    if path.is_file():
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return None
    return None


def _fixture_files(settings: Settings) -> dict[str, str]:
    repo_owner_repo = settings.github_owner_repo() or ("fixture", settings.repo_alias)
    files: dict[str, str] = {}
    for scenario, definition in DEMO_SCENARIOS.items():
        payload = {
            "scenario": scenario,
            "expected_state": EXPECTED_FIXTURE_STATES[scenario],
            "synthetic": True,
            "writes_performed_by_fixture_only": True,
            "action": "opened",
            "repository": {
                "id": settings.repository_id(),
                "full_name": f"{repo_owner_repo[0]}/{repo_owner_repo[1]}",
            },
            "issue": {
                "id": definition["issue_id"],
                "number": definition["issue_number"],
                "title": definition["title"],
                "body": definition["body"],
                "user": {"login": definition["author"]},
                "state": "open",
            },
            "fault": FIXTURE_FAULTS.get(scenario),
        }
        files[f"fixtures/{scenario}.json"] = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    return files


def _readme(manifest: dict[str, Any], plan: WorkflowPlan) -> str:
    checks = manifest["checks_run"]
    checks_lines = "\n".join(f"- `{name}`: {str(value).lower()}" for name, value in checks.items())
    return f"""# API-Glue exported project

This archive is a standalone Python project for one approved GitHub → Linear → Discord workflow.
It was exported from API-Glue `{manifest['package_version']}` with plan hash `{manifest['plan_hash']}`.

## Verified scope at export time

- Verification scope: **fixture/offline only**. No live provider write or live test was run during export.
{checks_lines}
- Bundled fixture cases: `fixtures/` (synthetic issues, including a pre-dispatch rejection repair case).

The live GitHub/Linear/Discord credentials were not copied into this archive, and no operator console,
builder workspace, private payloads, or builder database is included.

## Approved workflow

- Trigger: `github.issues.opened` from the configured test repository.
- Criteria: {", ".join(item.value for item in plan.criteria)}
- Ambiguous reports: operator review required before any write.
- Step 1: `linear_create` in Linear team alias `{plan.steps[0].team_alias}` with title template `{plan.steps[0].title_template}`.
- Step 2: `discord_send` to Discord channel alias `{plan.steps[1].channel_alias}` using fields {", ".join(plan.steps[1].include)}.
- Stable source marker: embedded in the Linear description and Discord notification to verify read-back.

## Quick start (offline, network-free)

```bash
# Option A: with uv available
uv sync --frozen

# Option B: use a prepared Python 3.12 environment with FastAPI, Pydantic, HTTPX, pytest installed
# then run directly from this directory (Python adds this directory to sys.path).

python -m api_glue demo --fixture critical
python -m api_glue demo --fixture repair
python -m api_glue demo --fixture lost_reply
python -m api_glue demo --fixture auth_blocked
python -m api_glue demo --fixture rate_limited
python -m api_glue demo --fixture feature_request
python -m pytest -q
```

`python -m api_glue demo --fixture critical` creates a signed synthetic delivery, verifies it with the
embedded secret path, executes through the fixture Linear and Discord adapters, and reports only fixture
receipts (`transport: "fixture"`). It makes zero outbound network requests.

Available fixture scenarios: `critical`, `outage`, `repair`, `feature_request`, `ambiguous`, `malicious`,
`lost_reply`, `auth_blocked`, `rate_limited`.
Each scenario prints one sanitized JSON summary and exits non-zero if the expected state is not reached.

## Live receiving (separate, explicitly authorized setup)

1. Copy `.env.example` to `.env` and fill blank values with **new dedicated test resources**:
   GitHub webhook secret/repository, Linear team and API key, Discord channel webhook URL.
   Do not reuse the builder workspace database or another receiver's database for the same business workflow.
2. Set `APP_MODE=live` and keep `DATABASE_PATH` pointed at this project's own database.
3. Start the receiver behind an HTTPS endpoint/proxy and subscribe only to GitHub `issues` events:
   ```bash
   python -m api_glue.storage.migrate
   uvicorn api_glue.receiver:app --host 127.0.0.1 --port 8000
   ```
4. Start one durable worker in a separate terminal with the same environment:
   ```bash
   python -m api_glue.worker
   ```
5. The exported receiver exposes only `GET /health` and public signed `POST /hooks/github`.
   It does not expose builder control routes. Perform one authorized signed delivery, then verify the
   Linear issue and Discord message IDs before relying on live operation.

Live mode uses direct provider adapters for portable execution. If Produck is explicitly configured for
managed routes, the transport policy remains explicit and never falls back silently; Linear always uses
the direct GraphQL adapter. An exported copy has its own deduplication database: do not operate two
receivers against the same business workflow without shared deduplication.

## Recovery and safety notes

- Signatures are verified against raw bytes before JSON parsing; ping, irrelevant actions, foreign
  repositories, oversize bodies, and malformed payloads are rejected or ignored with safe reasons.
- Delivery IDs and per-issue business keys prevent a second task/message for the same workflow effect.
- Known Discord pre-dispatch rejections preserve the verified Linear receipt and require a reviewed
  deterministic formatting repair (`shorten_discord_content`) before resuming only Discord.
- Ambiguous write outcomes enter reconciliation and never trigger a blind retry.
- `ENABLE_TEST_FAULTS` controls labeled fault headers; keep it false outside fixture/test runs.

## Files

- `api_glue/` — runtime package (signed ingress, planner/classifier, durable worker, SQLite migrations,
  direct/fixture provider adapters, standalone receiver, fixture CLI).
- `api_glue/resources/approved_plan.json` — frozen approved plan used by the CLI and receiver.
- `fixtures/` — synthetic issue fixtures used by demos/tests.
- `tests/` — offline tests for standalone imports, fixture demo, repair recovery, and subprocess CLI.
- `manifest.json` — sanitized plan hash, runtime version, checks actually run at export time.
- `pyproject.toml` / `uv.lock` — locked Python dependencies for reproducible setup.
- `.env.example` — blank live configuration template.
"""


def _plan_policy_errors(plan: WorkflowPlan) -> list[str]:
    return validate_plan_policy(
        plan,
        repo_alias=plan.source.repo_alias,
        team_alias=plan.steps[0].team_alias or "",
        channel_alias=plan.steps[1].channel_alias or "",
    )


def _scan_files(files: dict[str, str], secrets: list[str]) -> None:
    forbidden_roots = [str(REPO_ROOT), str(Path.home())]
    for name, content in files.items():
        if name.startswith("/") or ".." in Path(name).parts:
            raise ServiceError(
                "export_unsafe_path",
                f"Refusing to export unsafe archive path: {name}",
                status_code=500,
            )
        for secret in secrets:
            if secret and secret in content:
                raise ServiceError(
                    "export_secret_detected",
                    "Export aborted because a configured secret value appeared in generated content.",
                    status_code=500,
                    suggested_action="Remove the secret from source/templates and retry export.",
                )
        for root in forbidden_roots:
            if root and root in content:
                raise ServiceError(
                    "export_absolute_path",
                    "Export aborted because generated content contains a local absolute path.",
                    status_code=500,
                    suggested_action="Remove the local path from templates or runtime files.",
                )


def build_export_archive(settings: Settings, plan_id: str) -> tuple[bytes, str]:
    """Return (zip_bytes, filename) for a previewed, approved immutable plan."""
    with reader(settings.database_path) as conn:
        row = _load_version_row(conn, plan_id)
    if row is None:
        raise ServiceError("plan_not_found", "Plan draft was not found.", status_code=404)
    if not row.get("previewed_at") or not row.get("preview_json"):
        raise ServiceError(
            "preview_required",
            "A successful preview is required before exporting this plan.",
            status_code=409,
            suggested_action="Run a synthetic dry-run preview, activate the plan, and retry export.",
        )
    if not row.get("approved_at"):
        raise ServiceError(
            "plan_not_approved",
            "Only an approved immutable workflow version can be exported.",
            status_code=409,
            suggested_action="Review the preview, activate the plan, and retry export.",
        )
    plan = WorkflowPlan.model_validate_json(row["plan_json"])
    actual_hash = plan.plan_hash()
    if actual_hash != row["plan_hash"]:
        raise ServiceError(
            "stale_plan",
            "Stored plan hash no longer matches its canonical content.",
            status_code=409,
            suggested_action="Create a new draft and approve it again before exporting.",
        )
    policy_errors = _plan_policy_errors(plan)
    if policy_errors:
        raise ServiceError(
            "plan_policy_violation",
            "; ".join(policy_errors),
            status_code=409,
            suggested_action="Only validated policy-compliant plans can be exported.",
        )

    created_at = datetime.now(UTC).isoformat()
    checks_run = {
        "plan_schema_valid": True,
        "plan_policy_valid": True,
        "archive_entries_safe": True,
        "secret_scan_clean": True,
        "fixture_cases_included": True,
        "tests_run_at_export": False,
        "live_provider_checks_run": False,
    }
    manifest: dict[str, Any] = {
        "plan_hash": actual_hash,
        "package_version": __version__,
        "runtime_version": __version__,
        "python_requires": ">=3.12",
        "created_at": created_at,
        "verified_scope": "fixture_offline",
        "checks_run": checks_run,
        "live_dependencies": [
            "github.live_webhook_ingress",
            "linear.graphql_direct",
            "discord.webhook_direct",
        ],
        "operator_console_included": False,
        "live_credentials_included": False,
        "database_included": False,
    }

    files: dict[str, str] = {}
    for relative in RUNTIME_FILES:
        source_path = PACKAGE_ROOT / relative
        if not source_path.is_file():
            raise ServiceError(
                "export_source_missing",
                f"Required runtime module is missing: {relative}",
                status_code=500,
            )
        files[f"api_glue/{relative}"] = source_path.read_text(encoding="utf-8")

    files["api_glue/resources/approved_plan.json"] = (
        json.dumps(
            {"plan": plan.model_dump(mode="json"), "plan_hash": actual_hash},
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    files["api_glue/resources/manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    files["manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    pyproject = _read_repo_file("pyproject.toml") or EXPORT_PYPROJECT_FALLBACK
    files["pyproject.toml"] = pyproject
    uv_lock = _read_repo_file("uv.lock")
    if uv_lock is not None:
        files["uv.lock"] = uv_lock
    files["README.md"] = _readme(manifest, plan)
    files[".env.example"] = EXPORT_ENV_EXAMPLE
    files[".gitignore"] = EXPORT_GITIGNORE
    files.update(_fixture_files(settings))
    if not EXPORT_TEST_TEMPLATE.is_file():
        raise ServiceError("export_template_missing", "Export test template is missing.", status_code=500)
    files["tests/test_export_runtime.py"] = EXPORT_TEST_TEMPLATE.read_text(encoding="utf-8")

    # We validate the file map before building the ZIP; any unsafe path or secret aborts export.
    _scan_files(files, _secret_values(settings))
    for name in files:
        if name.startswith("/") or ".." in Path(name).parts:
            raise ServiceError("export_unsafe_path", f"Refusing to export unsafe path: {name}", status_code=500)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name].encode("utf-8"))
    return buffer.getvalue(), f"api-glue-{actual_hash}.zip"
