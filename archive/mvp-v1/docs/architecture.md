# Architecture — API-Glue

## 1. Stack
- **Backend**: Python 3.13 (compatible with 3.12+ target), FastAPI, Pydantic v2, HTTPX, SQLite (stdlib `sqlite3` with WAL mode).
- **Worker**: Single in-process / background durable worker loop polling SQLite `runs` and `run_steps` tables (can also be triggered synchronously in tests or restarted cleanly).
- **Frontend**: React 18+, TypeScript, Vite.
- **Existing Repo**: `quack.py`, `README.md`, `test_quack.py` remain untouched and passing.

## 2. Directory Layout
```
d:\QUACK\
├── backend\
│   ├── app\
│   │   ├── main.py              # FastAPI entrypoint & lifespan
│   │   ├── config.py            # Settings & destination aliases
│   │   ├── db.py                # SQLite schema, migrations, durable store
│   │   ├── models.py            # Pydantic v2 contracts (Plan, Run, Step, Receipt)
│   │   ├── planner.py           # Constrained NL planner & impact classifier
│   │   ├── security.py          # HMAC-SHA256 webhook signature verification
│   │   ├── engine.py            # Durable step runner, retry/resume, reconciliation
│   │   ├── adapters\
│   │   │   ├── base.py          # ProviderAdapter protocol & transport enum
│   │   │   ├── fixtures.py      # Deterministic fake adapters (Linear, Discord, GitHub)
│   │   │   └── live_http.py     # Native HTTPX adapters (GitHub, Linear GraphQL, Discord REST)
│   │   └── exporter.py          # Deterministic standalone Python project .zip generator
│   ├── tests\
│   │   └── test_api_glue.py     # Full backend & export test matrix
│   └── requirements.txt         # Locked Python dependencies
├── frontend\
│   ├── src\
│   │   ├── App.tsx
│   │   ├── api.ts               # Typed API client
│   │   └── components\          # ConnectionCheck, WorkflowBuilder, RunDetail
│   ├── package.json
│   └── vite.config.ts
└── docs\                        # Phase Zero planning & memory docs
```

## 3. Data Flow
1. **Plan & Approve**:
   - User submits prompt -> `POST /api/workflows/plan` -> `planner.py` produces a `WorkflowPlan` (or `UnsupportedRequestError` with exact limitation).
   - User reviews plan, previews writes, and calls `POST /api/workflows/{id}/approve` to lock `plan_version` and enable the workflow.
2. **Ingest**:
   - GitHub (or synthetic test harness) sends `POST /api/webhooks/github` with `X-GitHub-Delivery`, `X-GitHub-Event: issues`, and `X-Hub-Signature-256`.
   - `security.py` verifies HMAC-SHA256 against the configured webhook secret. Invalid signature -> `401 Unauthorized` (logged in `webhook_deliveries` as `rejected_signature`).
   - `db.py` checks `delivery_id` uniqueness. Duplicate -> `200 OK` with `status: "duplicate_ignored"`.
3. **Classify & Run**:
   - Valid `opened` issue creates a `Run` bound to `plan_version`.
   - `classifier` evaluates issue title/body against plan criteria:
     - `severe_match` -> `queued` (or `awaiting_write_approval` if per-run approval is required)
     - `ambiguous` -> `needs_review` (pauses before any external write)
     - `not_severe` -> `skipped_criteria`
4. **Durable Step Execution**:
   - Step 1 (`create_linear_issue`): Checks if step already has `status == "succeeded"` and a verified `receipt.external_id`. If so, skips re-execution! Otherwise executes adapter `create_issue` + `get_issue` read-back verification.
   - Step 2 (`post_discord_message`): Uses `receipt.external_url` from Step 1. Executes `send_message` + `get_message` read-back verification.
   - **Known Failure**: Marks Step 2 `failed` with error code/detail; Run becomes `failed_recoverable`. Resuming repairs only Step 2; Step 1 is preserved untouched.
   - **Ambiguous Lost Response** (timeout / connection drop during write before receipt): Marks step `ambiguous_timeout` and Run `needs_reconciliation`. No automatic retry. User must inspect/reconcile.

## 4. Trust Boundaries & Capability Check Findings
- **LLM / Planner Boundary**: Model or heuristic planner outputs only structured JSON (`WorkflowPlan` / `ImpactAssessment`). Code validates all enums, destination aliases, and templates. No `eval`, `exec`, or dynamic imports.
- **Produck MCP Capability Finding**:
  - `produck:search` (hosted discovery) is available and covers `github` and `discord` OpenAPI routes, but **does not include Linear** (`0` matches in 55 services).
  - `produck_produck` local daemon (`127.0.0.1:7457`) is not running/linked in this session (`ECONNREFUSED`), so `produck_list_connections`, `produck_find_app_tools`, and `produck_run_app_tool` are unavailable at runtime.
  - Therefore, runtime execution uses `fixture` (default) and `native_http` (optional live test mode when env vars are set), with `transport` explicitly recorded on every step receipt.
