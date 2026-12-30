# API-Glue

Prompt-driven **GitHub issue → Linear task → Discord notification** workflow with preview and approval, durable recovery, run inspection, an operator console, and a deterministic Python project export.

This repository is a solo hackathon MVP. It starts in an offline fixture workspace. Live provider adapters and Produck discovery are included, but live calls require explicit credentials, authorization, and dedicated test resources; no live provider verification was performed in this workspace.

## What is implemented

- **Prompt planner and severity classifier** — strict validated `WorkflowPlan` schema, canonical plan hash, immutable versions, explicit criteria (`permanent_data_loss`, `complete_outage`), ambiguous/malicious input routed to review, zero-write previews, scoped approval.
- **Safe GitHub ingress** — HMAC-SHA256 signature verification over raw bytes before parsing, repository allowlist, event/action filtering, payload size cap, delivery dedupe, and business-key reuse. Test fault headers are honored only in fixture mode with `ENABLE_TEST_FAULTS=true`.
- **Durable worker and recovery** — SQLite WAL with migrations, one worker with leases, persisted intents and verified receipts, bounded read retries with backoff and jitter, rate-limit handling, auth-blocked pause/resume, deterministic Discord formatting repair that preserves the verified Linear receipt, and reconciliation for lost replies with no blind retry.
- **Isolated provider transports** — fixture adapters for offline demos; restricted direct adapters (GitHub read, Linear GraphQL, Discord webhook with read-back); Produck MCP discovery and execution adapters; explicit transport labels on every capability and step.
- **Operator console** — React + TypeScript + Vite UI for session auth, Builder, preview, activation, export download, pause/resume, Runs list, fixture event delivery with labeled faults, run timeline, repair approval, auth recheck, reconciliation, and Connections/capability inspection.
- **Portable export** — sanitized standalone Python ZIP with the approved plan, runtime modules, fixtures, offline tests, lockfiles, README, and manifest; excludes the operator console, local database, secrets, and project-local paths.

## Architecture at a glance

The backend is FastAPI + Pydantic v2 + HTTPX + SQLite. The frontend is React 18 + TypeScript + Vite. Python dependencies are locked in `uv.lock`; frontend dependencies are locked in `web/package-lock.json`.

Important paths:

- `src/api_glue/api/main.py` — local control API, auth, structured errors, `/hooks/github`, export download
- `src/api_glue/core/` — models, planner, classifier, ingest, templates, service, model client, security
- `src/api_glue/providers/` — fixture, direct, Produck, factory, capability checks
- `src/api_glue/worker.py` — durable execution and recovery
- `src/api_glue/exporter/` — sanitized export builder and exported offline test template
- `web/src/` — operator console and Vitest/RTL tests

### Transport policy

Transport labels are always explicit: `internal`, `fixture`, `direct`, or `produck`. There is no silent transport fallback.

| Operation | Fixture mode | Live mode |
| --- | --- | --- |
| GitHub issue trigger | `internal` signed synthetic ingress | `internal` signed local ingress (`POST /hooks/github`) |
| GitHub issue read | `fixture` | `direct` REST by default; `produck` only when `PRODUCK_EXECUTION_ENABLED=true` and Produck has an authorized managed route |
| Linear create and read-back | `fixture` | `direct` GraphQL always — Produck discovery has no Linear routes |
| Discord post and read-back | `fixture` | `direct` webhook with `wait=true` by default; `produck` only when explicitly enabled and connected |
| Model planning/classification | `internal` deterministic fixture planner | `internal` live model client when `MODEL_PROVIDER=anthropic` with credentials; otherwise fixture |

## Quickstart — offline fixture mode

Requirements: Python 3.12, `uv`, Node.js 20+ with `npm`.

```bash
# Optional: copy and edit local settings. Fixture defaults work without a .env file.
cp .env.example .env

# Install locked Python dependencies and initialize the database
uv sync --frozen
uv run python -m api_glue.storage.migrate

# Terminal 1: API server
uv run uvicorn api_glue.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2: durable worker (separate terminal unless EMBEDDED_WORKER=true)
uv run python -m api_glue.worker

# Terminal 3: operator console
cd web
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`.

For fault-injection demos (`discord_reject`, `discord_lost_reply`, `discord_auth`, `discord_rate_limit`), set `ENABLE_TEST_FAULTS=true` in `.env` before starting the API/worker. Synthetic fault tests are confined to fixture mode and always labeled in the UI and audit log.

### Operator authentication

- All `/api/*` control routes require `Authorization: Bearer <token>`. `GET /health` is public. `POST /hooks/github` is public but signature-verified.
- In fixture mode with no explicit `OPERATOR_TOKEN`, the API generates an ephemeral token. On loopback the console automatically calls `POST /api/session/local` to obtain it, then stores it in `sessionStorage` (not `localStorage`).
- If `OPERATOR_TOKEN` is set, local bootstrap is disabled and the console shows a token gate; enter the configured token.
- Live mode requires an explicit `OPERATOR_TOKEN` at startup. `POST /api/session/local` returns `403 fixture_only`.
- Tokens are never logged, exported, or stored in the database. Use a high-entropy token and loopback binding.

### Fixture demo walkthrough

1. **Builder** — click *Use example prompt*, generate a plan, run the synthetic dry test (zero writes), review and activate it.
2. **Runs** — under *Fixture demo events*, choose *Critical data loss* and click *Deliver fixture event*. With the worker running, open the run to see verified Linear and Discord receipts (`transport: fixture`).
3. **Repair recovery** — choose *Discord rejection after Linear success* (fault `discord_reject`), deliver, open the partial-failure run, click *Preview repair*, inspect the unified diff, and click *Resume Discord only*. The Linear receipt stays verified; only Discord is retried and read back.
4. **Other scenarios** — complete outage, feature request (skip), ambiguous report (review), prompt-injection report (review), lost reply (reconcile with candidate ID), auth blocked (recheck and resume), rate limited (bounded retry/backoff, eventually `retry_wait` or failed with `retry_exhausted`).
5. **Connections** — inspect transport labels, required permissions, next actions, and run a safe connection check. Fixture probes make zero network requests.

You can also drive fixture scenarios from the exported/standalone CLI:

```bash
uv run python -m api_glue demo --fixture critical --db ./var/demo.sqlite3
uv run python -m api_glue demo --fixture repair --db ./var/demo-repair.sqlite3
```

## Live mode setup (requires explicit authorization and dedicated test resources)

Do not point live mode at personal accounts, shared destinations, or production resources. Obtain permission before creating external records or sending messages.

1. Copy `.env.example` to an untracked `.env` and fill values:
   - `APP_MODE=live`, a separate `DATABASE_PATH=./var/live.sqlite3`, and a high-entropy `OPERATOR_TOKEN`
   - `GITHUB_REPOSITORY` (`owner/repo`), `GITHUB_REPOSITORY_ID`, `GITHUB_WEBHOOK_SECRET`, optional `GITHUB_READ_TOKEN`
   - `LINEAR_API_KEY`, `LINEAR_TEAM_ID`
   - `DISCORD_WEBHOOK_URL` for a dedicated test channel
   - optional model settings: `MODEL_PROVIDER=anthropic`, `MODEL_ID`, `MODEL_API_KEY`
   - optional Produck managed transport: `PRODUCK_MCP_TOKEN`, `PRODUCK_EXECUTION_ENABLED=true` (only if managed GitHub/Discord routes are connected in Produck; Linear always remains direct GraphQL)
2. Start the API on loopback behind an HTTPS endpoint/reverse proxy for GitHub webhooks; keep control routes private.
3. Start one worker with the same environment.
4. Run the Connections check in the console (or `POST /api/connections/check`). Capabilities report actual transport, required permission, status, and a safe next action. Live plan activation additionally requires the live configuration and passing connection checks.
5. Subscribe a dedicated test repository to GitHub `issues` events (or make one authorized signed delivery), then verify real Linear and Discord IDs by read-back before relying on live operation.

### Produck evidence and limitation

Runtime discovery against `produck-api-router` `v0.2.0` (`https://agentic.tryproduck.com/mcp`) exposed `search` and `execute`. `search` was reachable; `execute` returned HTTP `401 access denied, not authenticated` in this environment. Discovery found no Linear routes; managed GitHub/Discord execution requires authorized Produck Connections. Therefore live managed Produck execution is **not verified** here. The Produck adapter path is covered only with mocked HTTP tests. Direct adapters remain available for the portable export and are selected in live mode unless Produck execution is explicitly enabled with a configured token.

## Portable Python export

After a plan has a successful preview and is activated, click **Download Python project** in Builder or call:

```bash
curl -H "Authorization: Bearer $OPERATOR_TOKEN" \
  -o api-glue-export.zip \
  http://127.0.0.1:8000/api/plans/<plan_id>/export
```

The ZIP contains curated runtime modules, `api_glue/resources/approved_plan.json`, `manifest.json`, fixture inputs, offline tests (`tests/test_export_runtime.py`), `.env.example`, README, and lockfiles when present. It excludes `web/`, local databases, `.env`, secrets, and absolute project paths. Export scans reject unsafe paths, secret values, and local absolute path references.

Standalone verification in a fresh directory with provider variables and `PYTHONPATH` cleared:

```bash
mkdir -p /tmp/api-glue-export && cd /tmp/api-glue-export
unzip /path/to/api-glue-export.zip
python -m api_glue demo --fixture critical --db ./var/critical.sqlite3
python -m api_glue demo --fixture repair --db ./var/repair.sqlite3
python -m api_glue demo --fixture lost_reply --db ./var/lost-reply.sqlite3
python -m api_glue demo --fixture auth_blocked --db ./var/auth-blocked.sqlite3
python -m api_glue demo --fixture rate_limited --db ./var/rate-limited.sqlite3
python -m pytest -q
```

The manifest records the plan hash, package/runtime version, and `verified_scope: fixture_offline`; `live_provider_checks_run` is `false` until a separate authorized live test is run. The exported app has its own database and receiver (`api_glue.receiver:app`, `GET /health` and signed `POST /hooks/github`) and does not expose operator control routes. Do not run an exported receiver and the builder against the same business workflow without shared deduplication.

## Recovery states and guarantees

Run states: `queued`, `running`, `review`, `retry_wait`, `auth_blocked`, `repair_required`, `reconcile`, `paused`, `skipped`, `completed`, `failed`.

- A verified step receipt is reused; a later failure never repeats an earlier verified create.
- Known pre-dispatch Discord rejection allows one deterministic `shorten_discord_content` repair preserving the task URL and source marker, approved by patch hash.
- Ambiguous writes (lost reply, expired in-flight lease) enter `reconcile`; read-back verification is required before continuing, and no blind POST retry occurs.
- Rate limits honor server delay, persist due times, and bound attempts (3 total); exhaustion is visible as `failed` with `retry_exhausted`.
- Auth failures pause in `auth_blocked`; reconnect/recheck and explicit resume are required.
- Pausing a workflow holds new work and pending steps at a safe boundary while preserving verified receipts and history.
- This implementation does **not** claim universal exactly-once delivery; it provides local effect reservation, provider read-back verification, and explicit reconciliation when an outcome is unknown.

## Verification commands and status

Run from the repository root unless noted:

```bash
uv run pytest -q
uv run ruff check src tests
uv run python -m compileall -q src
uv run mypy src

cd web
npm run lint
npm run build
npm run test
```

Recorded results for this workspace (2026-12-30 UTC):

- Python tests: **78 passed, 1 warning** (`StarletteDeprecationWarning` from the test client dependency)
- `ruff check src tests`: **All checks passed**
- `python -m compileall -q src`: exit `0`
- `mypy src`: **Success: no issues found in 30 source files**
- Frontend: `eslint .` clean, production `tsc -b && vite build` succeeded (1635 modules), Vitest **18 passed across 4 files**
- Real fixture UI walkthrough in a local browser: prompt → plan → zero-write preview → activation → critical event completion → repair scenario with preserved Linear receipt → Connections check; all passed
- Responsive headless Chromium check at 390, 900, and 1280 px on Builder, Runs, and Connections: no horizontal overflow, 44 px navigation targets
- Standalone export: 44 entries, sanitized scan clean, all 9 fixture demo scenarios exited `0` in a clean environment with provider variables/PYTHONPATH cleared, and extracted offline pytest passed **5 tests**

These checks are fixture/offline evidence except where mocked provider HTTP responses are used. No live GitHub, Linear, Discord, Produck execution, or paid model call was performed.

## Troubleshooting

- **`API-Glue` import or command not found** — run commands through `uv run ...` or activate the project `.venv`; use `uv sync --frozen`.
- **Console shows a token gate** — `OPERATOR_TOKEN` is configured on the server, or you are in live mode. Enter the configured token; fixture loopback auto-bootstrap is intentionally disabled when an explicit token exists.
- **Demo event stays queued** — start the worker in a separate terminal (default `EMBEDDED_WORKER=false`) or set `EMBEDDED_WORKER=true`. The default SQLite path is `./var/fixture.sqlite3`; ensure the worker and API share the same environment.
- **Repair fault scenario completes without failing** — set `ENABLE_TEST_FAULTS=true` and use the matching fault in fixture mode.
- **Login / session errors in live mode** — check the API log correlation ID and structured error code (`unauthorized`, `local_bootstrap_disabled`, `connections_required`, `stale_plan`, `workspace_mismatch`). Do not put tokens in query strings.
- **CORS or origin failure** — the default allowed origins are `http://localhost:5173` and `http://127.0.0.1:5173`; update `ALLOWED_ORIGINS` for another local Vite origin.
- **Export refused** — activation and a successful preview are required first; stale plan hash, workspace mismatch, missing live checks, or export content scan failures return distinct `409`/`422` errors with suggested actions.

## Reset instructions

- Fixture workspace: stop the API/worker, then delete `var/fixture.sqlite3*` (or your configured fixture `DATABASE_PATH`). Re-run `uv run python -m api_glue.storage.migrate`. Do not delete a live database or exports unless you intend to lose that state.
- Frontend: `rm -rf web/node_modules web/dist` and reinstall with `cd web && npm ci` if dependencies are corrupted.
- Exported project: each exported folder has its own `var/export.sqlite3`; delete that file to reset only the exported fixture database.

## Limitations

- No live provider or live model verification was possible here: no live credentials/authorization were present, Produck `execute` was unauthenticated (`401`), and Produck discovery found no Linear routes.
- The operator console is a separate Vite app; the API does not serve the built frontend bundle or provide a hosted deployment.
- Fixture mode intentionally never calls live models or providers.
- The repair path supports one bounded deterministic formatting repair (`shorten_discord_content`); arbitrary AI-proposed repairs are out of MVP scope.
- Browser verification used the OpenCode in-app browser and a headless Chromium metrics check rather than a committed Playwright test suite.
- Do not treat any fixture receipt or manifest flag as live provider evidence.
