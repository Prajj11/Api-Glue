# Implementation Specification — API-Glue

## 1. Typed Contracts (`backend/app/models.py`)
- `TransportType`: `"fixture" | "native_http" | "produck_mcp"`
- `WorkflowPlan`:
  - `id: str`, `version: int`, `name: str`, `prompt: str`
  - `trigger: Literal["github.issues.opened"]`
  - `severity_keywords: list[str]`
  - `ambiguous_keywords: list[str]`
  - `title_template: str` (e.g. `"[OUTAGE] {issue_title}"` or `"[SECURITY] {issue_title}"`)
  - `linear_team_alias: Literal["Engineering"]`
  - `discord_channel_alias: Literal["bugs"]`
  - `ambiguity_policy: Literal["needs_review"]`
  - `approved: bool`, `enabled: bool`, `created_at: str`
- `StepReceipt`:
  - `step_name: Literal["create_linear_issue", "post_discord_message"]`
  - `transport: TransportType`
  - `idempotency_key: str`
  - `external_id: str | None`
  - `external_url: str | None`
  - `read_back_verified: bool`
  - `raw_summary: dict[str, Any]`
- `RunStatus`: `"queued" | "running" | "needs_review" | "skipped_criteria" | "succeeded" | "failed_recoverable" | "needs_reconciliation" | "dismissed"`
- `StepStatus`: `"pending" | "succeeded" | "failed" | "ambiguous_timeout"`

## 2. Endpoints (`backend/app/main.py`)
- `GET /api/health` -> service & worker status
- `GET /api/connections` -> provider status, transport, aliases, Produck MCP capability report
- `POST /api/workflows/plan` -> `{ prompt }` -> `200 WorkflowPlan` or `422 { supported: false, limitation, supported_capabilities }`
- `GET /api/workflows` -> list workflows
- `POST /api/workflows/{id}/approve` -> approves & enables current `plan_version`
- `POST /api/webhooks/github` -> real/synthetic signed webhook receiver (`X-Hub-Signature-256`, `X-GitHub-Delivery`, `X-GitHub-Event`)
- `POST /api/test/deliver` -> convenience endpoint that signs a synthetic GitHub payload using the configured test secret and dispatches it through the exact same webhook handler (supports `scenario`: `valid_severe | ambiguous | duplicate | invalid_signature | discord_fail | discord_timeout`)
- `GET /api/runs` -> list runs with steps
- `GET /api/runs/{id}` -> run detail with steps, receipts, and next-action consequence text
- `POST /api/runs/{id}/approve-review` -> approves `needs_review` run and executes steps
- `POST /api/runs/{id}/dismiss` -> marks `needs_review` run `dismissed`
- `POST /api/runs/{id}/resume` -> repairs/resumes `failed_recoverable` run (skips `succeeded` steps)
- `POST /api/runs/{id}/reconcile` -> `{ action: "confirm" | "retry", external_id?, external_url? }` for `needs_reconciliation`
- `POST /api/worker/restart` -> simulates clean worker restart (re-initializes worker state from SQLite)
- `GET /api/workflows/{id}/export` -> returns `application/zip` standalone Python project

## 3. Test Matrix (`backend/tests/test_api_glue.py`)
1. Valid signed GitHub issue -> Linear issue created & read-back verified -> Discord message posted & read-back verified.
2. Duplicate `X-GitHub-Delivery` -> `duplicate_ignored`, Linear/Discord call counts unchanged.
3. Invalid `X-Hub-Signature-256` -> `401`, recorded as `rejected_signature`, no run created.
4. Ambiguous issue -> `needs_review`, zero external writes; `approve-review` -> executes and succeeds.
5. Second distinct prompt (e.g. security vulnerability) -> distinct `title_template` and `severity_keywords` -> works end-to-end.
6. Unsupported prompt (e.g. Jira/Slack) -> `422` with explicit limitation, no silent fallback.
7. Step 2 known failure -> `failed_recoverable` -> worker restart + `resume` -> Step 2 succeeds, Step 1 `external_id` unchanged (only 1 Linear create call total).
8. Step 2 lost response (timeout) -> `needs_reconciliation` -> no auto-retry -> manual reconcile completes run.
9. Export `.zip` -> extract to `tempfile.TemporaryDirectory()` -> run `pytest` in subprocess with clean `PYTHONPATH` -> passes offline.
