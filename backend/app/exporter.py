"""Deterministic standalone Python project exporter (.zip)."""

from __future__ import annotations

import io
import json
import zipfile

from app.models import WorkflowPlan

EXPORT_REQUIREMENTS = """fastapi>=0.115.0
httpx>=0.27.0
pydantic>=2.8.0
pytest>=8.0.0
uvicorn>=0.30.0
"""

EXPORT_ENV_EXAMPLE = """# Safe placeholders for exported API-Glue workflow
API_GLUE_LIVE_MODE=false
GITHUB_WEBHOOK_SECRET=replace-with-github-webhook-secret
LINEAR_API_KEY=replace-with-linear-api-key
LINEAR_TEAM_ID_ENGINEERING=replace-with-linear-team-id
DISCORD_BOT_TOKEN=replace-with-discord-bot-token
DISCORD_CHANNEL_ID_BUGS=replace-with-discord-channel-id
"""

EXPORT_RUNTIME = '''"""Standalone durable runtime for exported API-Glue workflow."""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def verify_signature(payload: bytes, signature: str | None, secret: str) -> bool:
    if not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def classify_issue(title: str, body: str, plan: dict[str, Any]) -> str:
    text = f"{title}\\n{body}".lower()
    severe = [k for k in plan["severity_keywords"] if k.lower() in text]
    ambiguous = [k for k in plan["ambiguous_keywords"] if k.lower() in text]
    if severe and not ambiguous:
        return "severe_match"
    if ambiguous:
        return "ambiguous"
    return "not_severe"


@dataclass
class FixtureProviders:
    linear_calls: int = 0
    discord_calls: int = 0

    def create_linear_issue(self, title: str, team_alias: str) -> dict[str, str]:
        self.linear_calls += 1
        ext_id = f"ENG-{100 + self.linear_calls}"
        return {"id": ext_id, "url": f"https://linear.app/engineering/issue/{ext_id}", "team": team_alias}

    def post_discord_message(self, channel_alias: str, content: str, fail: bool = False) -> dict[str, str]:
        if fail:
            raise RuntimeError("Simulated Discord failure")
        self.discord_calls += 1
        msg_id = f"disc-{9000 + self.discord_calls}"
        return {"id": msg_id, "url": f"https://discord.com/channels/0001/{channel_alias}/{msg_id}"}


class StandaloneRunner:
    def __init__(self, db_path: Path, plan: dict[str, Any], providers: FixtureProviders | None = None) -> None:
        self.db_path = db_path
        self.plan = plan
        self.providers = providers or FixtureProviders()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS deliveries (delivery_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS runs (
                    delivery_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    linear_id TEXT,
                    linear_url TEXT,
                    discord_id TEXT
                );
                """
            )

    def handle_delivery(self, delivery_id: str, title: str, body: str, fail_discord: bool = False) -> dict[str, Any]:
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM deliveries WHERE delivery_id = ?", (delivery_id,)).fetchone():
                return {"status": "duplicate_ignored", "delivery_id": delivery_id}
            conn.execute("INSERT INTO deliveries (delivery_id) VALUES (?)", (delivery_id,))

        classification = classify_issue(title, body, self.plan)
        if classification == "ambiguous":
            with self._connect() as conn:
                conn.execute("INSERT INTO runs (delivery_id, status) VALUES (?, ?)", (delivery_id, "needs_review"))
            return {"status": "needs_review", "delivery_id": delivery_id}
        if classification == "not_severe":
            with self._connect() as conn:
                conn.execute("INSERT INTO runs (delivery_id, status) VALUES (?, ?)", (delivery_id, "skipped_criteria"))
            return {"status": "skipped_criteria", "delivery_id": delivery_id}

        lin_title = self.plan["title_template"].format(issue_title=title)
        lin = self.providers.create_linear_issue(lin_title, self.plan["linear_team_alias"])
        try:
            disc = self.providers.post_discord_message(
                self.plan["discord_channel_alias"],
                f"{lin_title} -> {lin['url']}",
                fail=fail_discord,
            )
            status = "succeeded"
            disc_id = disc["id"]
        except RuntimeError:
            status = "failed_recoverable"
            disc_id = None

        with self._connect() as conn:
            conn.execute(
                "INSERT INTO runs (delivery_id, status, linear_id, linear_url, discord_id) VALUES (?, ?, ?, ?, ?)",
                (delivery_id, status, lin["id"], lin["url"], disc_id),
            )
        return {"status": status, "linear_id": lin["id"], "discord_id": disc_id}

    def resume(self, delivery_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE delivery_id = ?", (delivery_id,)).fetchone()
            if not row or row["status"] != "failed_recoverable":
                raise ValueError("Run not recoverable")
            disc = self.providers.post_discord_message(
                self.plan["discord_channel_alias"],
                f"Recovered link -> {row['linear_url']}",
                fail=False,
            )
            conn.execute(
                "UPDATE runs SET status = 'succeeded', discord_id = ? WHERE delivery_id = ?",
                (disc["id"], delivery_id),
            )
            return {"status": "succeeded", "linear_id": row["linear_id"], "discord_id": disc["id"]}
'''

EXPORT_APP = '''"""FastAPI entrypoint for exported API-Glue workflow."""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request

from runtime import StandaloneRunner, verify_signature

PLAN = json.loads((Path(__file__).parent / "plan.json").read_text(encoding="utf-8"))
SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "dev-test-webhook-secret")
runner = StandaloneRunner(Path(__file__).parent / "exported.db", PLAN)

app = FastAPI(title=f"API-Glue Export: {PLAN['name']}")


@app.post("/webhooks/github")
async def github_webhook(
    request: Request,
    x_github_delivery: str = Header(default=""),
    x_hub_signature_256: str = Header(default=""),
) -> dict:
    raw = await request.body()
    if not verify_signature(raw, x_hub_signature_256, SECRET):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    payload = json.loads(raw.decode("utf-8"))
    issue = payload.get("issue", {})
    return runner.handle_delivery(x_github_delivery, issue.get("title", ""), issue.get("body", ""))
'''

EXPORT_TESTS = '''"""Offline tests for exported API-Glue project."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

from runtime import FixtureProviders, StandaloneRunner, verify_signature


def test_exported_workflow_offline(tmp_path: Path) -> None:
    plan = json.loads((Path(__file__).parent / "plan.json").read_text(encoding="utf-8"))
    providers = FixtureProviders()
    runner = StandaloneRunner(tmp_path / "test.db", plan, providers=providers)

    # Signature check
    body = b'{"issue":{"title":"Complete outage"}}'
    sig = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert verify_signature(body, sig, "secret") is True
    assert verify_signature(body, "sha256=bad", "secret") is False

    # Valid severe issue + duplicate
    res = runner.handle_delivery("del-1", "Complete outage in prod", "Users see total outage")
    assert res["status"] == "succeeded"
    assert res["linear_id"] == "ENG-101"
    dup = runner.handle_delivery("del-1", "Complete outage in prod", "Users see total outage")
    assert dup["status"] == "duplicate_ignored"
    assert providers.linear_calls == 1

    # Failure + resume preserves Linear ID
    fail_res = runner.handle_delivery("del-2", "Data loss on save", "Corrupted records", fail_discord=True)
    assert fail_res["status"] == "failed_recoverable"
    assert fail_res["linear_id"] == "ENG-102"
    rec_res = runner.resume("del-2")
    assert rec_res["status"] == "succeeded"
    assert rec_res["linear_id"] == "ENG-102"
    assert providers.linear_calls == 2
'''


def build_export_zip(plan: WorkflowPlan) -> bytes:
    """Build a deterministic .zip archive of the standalone Python project."""
    readme = (
        f"# {plan.name}\n\n"
        f"Exported from API-Glue (Plan v{plan.version}).\n\n"
        "## Setup\n\n"
        "```bash\n"
        "python -m venv .venv\n"
        "pip install -r requirements.txt\n"
        "cp .env.example .env\n"
        "pytest -v\n"
        "uvicorn app:app --port 8001\n"
        "```\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        files = {
            "plan.json": plan.model_dump_json(indent=2),
            "requirements.txt": EXPORT_REQUIREMENTS,
            ".env.example": EXPORT_ENV_EXAMPLE,
            "README.md": readme,
            "runtime.py": EXPORT_RUNTIME,
            "app.py": EXPORT_APP,
            "test_exported.py": EXPORT_TESTS,
        }
        for filename, content in sorted(files.items()):
            info = zipfile.ZipInfo(filename, date_time=(2026, 1, 1, 0, 0, 0))
            zf.writestr(info, content.encode("utf-8"))
    return buf.getvalue()
