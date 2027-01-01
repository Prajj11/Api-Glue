# ProDuck — API-Glue

API-Glue is a prompt-driven, failure-safe workflow builder and operator console for **GitHub Issue → Linear Task → Discord Notification** integrations.

A developer describes an integration rule in plain English—for example: *"When someone opens a GitHub issue describing permanent data loss or a complete outage, create a Linear issue for Engineering and post its link in #bugs on Discord; send ambiguous reports to review."* API-Glue translates that prompt into a strict, validated `WorkflowPlan`, lets the operator run a zero-write dry test, requires explicit approval before activation, and executes incoming events through a durable background worker with step-level recovery.

> For deep-dive module, recovery-state, and troubleshooting documentation inside the application package, see [`api-glue/README.md`](api-glue/README.md) and [`api-glue/docs/`](api-glue/docs/).

---

## Key Capabilities

- **Prompt-to-Plan & Severity Classification (`api_glue.core`):**
  - Translates plain-English rules into a strict `WorkflowPlan` schema with canonical plan hashing (`plan_hash`), immutable workflow versions, explicit criteria (`permanent_data_loss`, `complete_outage`), and enforced ambiguity routing (`review`).
  - Supports zero-write preview runs (`POST /api/plans/{plan_id}/preview`) and scoped activation (`POST /api/plans/{plan_id}/activate`).
  - Routes ambiguous or prompt-injection issue reports to `review` without making provider writes.
- **Hardened GitHub Webhook Ingress (`POST /hooks/github`):**
  - Verifies `X-Hub-Signature-256` (HMAC-SHA256) over raw request bytes prior to JSON parsing.
  - Enforces repository allowlist, event/action filtering (`issues.opened`), payload size limits (`MAX_BODY_BYTES`), delivery deduplication, and business-key reuse.
  - Exposes the same ingress logic in the standalone exported receiver (`api_glue.receiver:app`).
- **Durable SQLite WAL Worker (`api_glue.worker`):**
  - Processes runs using expiring leases (`LEASE_SECONDS`), persisted step intents, and read-back verification receipts (`Linear` issue verification and `Discord` message read-back).
  - Preserves the active `lease_until` when recording a `QUALIFY` decision while the run remains in `running`, preventing a second worker from double-claiming an in-progress run.
- **Targeted Failure Recovery (No Blind Retries):**
  - **Partial failure (`repair_required`):** If Discord rejects a message after the Linear task is created, the operator previews a deterministic formatting patch (`shorten_discord_content`), inspects the diff, and resumes only the Discord step—preserving the original Linear task ID and receipt.
  - **Uncertain outcome (`reconcile`):** If a write response is lost/times out or an in-flight lease expires, execution pauses in `reconcile` so the operator can verify candidate records via read-back without risking a duplicate write.
  - **Rate limits (`retry_wait` / `retry_exhausted`):** Honors provider retry delays with persisted due times and bounded attempts (3 max).
  - **Auth & workflow controls (`auth_blocked`, `paused`):** Auth failures pause cleanly in `auth_blocked` for credential recheck/resume; pausing an integration holds pending steps at a safe boundary while preserving verified receipts.
- **Operator Console (`api-glue/web/`):**
  - Built with React 18, TypeScript, and Vite across three screens:
    1. **Builder** — natural-language prompt drafting, zero-write dry runs, approval, pause/resume, and ZIP export.
    2. **Runs** — classification verdicts, fixture fault injection, step timelines, repair diffs, and reconciliation controls.
    3. **Connections** — provider capability matrix, transport & permission visibility, safe checks, and the **Live Produck MCP Explorer**.
- **Sanitized Standalone Python Export (`api_glue.exporter`):**
  - Packages the approved plan (`approved_plan.json`), curated runtime modules, fixtures, `.env.example`, lockfiles, `manifest.json`, and offline tests into a sanitized ZIP (`GET /api/plans/{plan_id}/export`), excluding the operator UI, local databases, secrets, and absolute project paths.

---

## How We Used Produck MCP

API-Glue connects to the hosted Produck MCP router (`https://agentic.tryproduck.com/mcp`, `produck-api-router` `v0.2.0`) over Streamable HTTP JSON-RPC using its two Code Mode tools, `search` and `execute`, with `async () => { ... }` JavaScript snippets:

- **Live Router Probe (`POST /api/produck/live-probe`):**
  - Probes MCP initialization, exposed tools (`search`, `execute`), service catalog discovery, and runtime execution against a live public OpenRouter endpoint (`openrouter:get:/audio/transcriptions/models`), while keeping offline fixture capability checks (`POST /api/connections/check`) network-free.
- **Interactive Produck MCP Explorer (`POST /api/produck/search`, `POST /api/produck/execute`):**
  - Operators can query Produck's indexed catalog (55 services) by keyword and provider directly from the **Connections** UI and invoke read-only `GET` endpoints via `execute`. Non-GET routes are blocked from ad-hoc explorer execution with `422 read_only_route_required`.
- **Multi-Service 3-API Chained Workflow (`POST /api/produck/chain-demo`):**
  - Dynamically searches for and chains three public APIs through Produck MCP in a single run: `open-meteo-geocoding` (city → coordinates) → `open-meteo` (forecast metadata) → `frankfurter` (live currency exchange rate).
- **OpenRouter Model Client (`MODEL_PROVIDER=produck_openrouter`):**
  - `ProduckOpenRouterModelClient` in [`api-glue/src/api_glue/core/model_client.py`](api-glue/src/api_glue/core/model_client.py) routes model planning and classification calls through Produck MCP (`openrouter:post:/chat/completions`) without requiring a separate model API key, alongside `fixture` and direct `anthropic` (`LiveModelClient`) options.
- **Honest Transport Labeling (No Silent Fallback):**
  - Produck's catalog indexes GitHub, Discord, Asana, Notion, and OpenRouter, but **not Linear**. Every capability row and execution step explicitly displays its real transport (`produck`, `direct`, `internal`, or `fixture`). In live mode, Linear always uses `DirectLinearAdapter` (GraphQL), while GitHub read and Discord send/read-back use `ProduckGitHubAdapter` / `ProduckDiscordAdapter` only when `PRODUCK_EXECUTION_ENABLED=true` and `PRODUCK_MCP_TOKEN` is set.

---

## Repository Layout

| Path | Description |
| --- | --- |
| [`api-glue/`](api-glue/) | **Primary application** — FastAPI control & webhook API, durable SQLite WAL worker, React + TypeScript operator console (`web/`), Produck MCP & direct provider adapters, standalone ZIP exporter, and test suite. |
| [`archive/mvp-v1/`](archive/mvp-v1/) | Earlier API-Glue MVP prototype (`backend/`, `frontend/`, `docs/`), including Python/Node.js codegen and initial discovery demos. |
| [`archive/quack-cli/`](archive/quack-cli/) | Initial starter zero-dependency task-note CLI (`quack.py`, `test_quack.py`). |
| [`render.yaml`](render.yaml) | Render Web Service blueprint for deploying the `api-glue` FastAPI backend (`EMBEDDED_WORKER=true` in fixture demo mode). |
| [`api-glue/web/vercel.json`](api-glue/web/vercel.json) | Vercel SPA routing and `/health`, `/api/*`, `/hooks/*` rewrite configuration for the operator console. |

---

## API & Webhook Reference (`api-glue/`)

### Public Endpoints

| Method & Path | Purpose |
| --- | --- |
| `GET /health` | Service health, active mode (`fixture` or `live`), and workspace name. |
| `POST /api/session/local` | Loopback-only ephemeral token bootstrap in `fixture` mode when `OPERATOR_TOKEN` is unset. |
| `POST /hooks/github` | Raw-body HMAC-SHA256 verified GitHub `issues.opened` webhook ingress (also served by standalone `api_glue.receiver:app`). |

### Operator & Produck Explorer Endpoints (`/api/*`)

In `live` mode, `/api/*` requires `Authorization: Bearer <OPERATOR_TOKEN>` (or `X-Operator-Token`). In `fixture` mode (`APP_MODE=fixture`), operator auth is currently bypassed for hosted demo access.

| Group | Endpoints |
| --- | --- |
| **Capabilities & Connections** | `GET /api/capabilities`, `POST /api/connections/check` |
| **Produck MCP Explorer** | `POST /api/produck/live-probe`, `POST /api/produck/search`, `POST /api/produck/execute`, `POST /api/produck/chain-demo` |
| **Plans & Export** | `POST /api/plans`, `GET /api/plans/{plan_id}`, `POST /api/plans/{plan_id}/preview`, `POST /api/plans/{plan_id}/activate`, `GET /api/plans/{plan_id}/export` |
| **Integrations** | `GET /api/integrations`, `POST /api/integrations/{integration_id}/pause`, `POST /api/integrations/{integration_id}/resume` |
| **Runs & Recovery** | `GET /api/runs`, `GET /api/runs/{run_id}`, `POST /api/runs/{run_id}/decision`, `POST /api/runs/{run_id}/repair`, `POST /api/runs/{run_id}/resume`, `POST /api/runs/{run_id}/reconcile` |
| **Fixture Demo Delivery** | `POST /api/demo/deliver` |

---

## Quickstart (`api-glue/`)

Requirements: **Python 3.12**, **`uv`** (or `pip`), and **Node.js 20+** with **`npm`**.

### 1. Local Offline Fixture Mode

```bash
cd api-glue

# Install locked Python dependencies and initialize SQLite WAL schema
uv sync --frozen
uv run python -m api_glue.storage.migrate

# Terminal 1: FastAPI server
uv run uvicorn api_glue.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2: Durable background worker (skip if EMBEDDED_WORKER=true)
uv run python -m api_glue.worker

# Terminal 3: React + Vite operator console
cd web
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`. Set `ENABLE_TEST_FAULTS=true` in `api-glue/.env` to exercise labeled failure-injection scenarios (`discord_reject`, `discord_lost_reply`, `discord_auth`, `discord_rate_limit`) from the **Runs** screen or CLI. Set `VITE_API_TARGET` (defaults to `http://127.0.0.1:8000`) to proxy the Vite dev server to another backend URL.

### 2. Standalone CLI & Portable Export Verification

Run fixture scenarios directly from `api-glue/` or inside an unzipped export:

```bash
python -m api_glue demo --fixture critical --db ./var/demo.sqlite3
python -m api_glue demo --fixture repair --db ./var/demo-repair.sqlite3
python -m api_glue demo --fixture lost_reply --db ./var/demo-lost.sqlite3
```

After previewing and activating a plan in **Builder**, click **Download Python project** (or call `GET /api/plans/{plan_id}/export`), unzip into a clean directory, and run `python -m pytest -q` offline.

### 3. Live Mode & Produck Configuration

Copy [`api-glue/.env.example`](api-glue/.env.example) to an untracked `api-glue/.env` and configure dedicated test resources:

- **Core live settings:** `APP_MODE=live`, `DATABASE_PATH=./var/live.sqlite3`, and a high-entropy `OPERATOR_TOKEN`.
- **Providers:** `GITHUB_REPOSITORY` (`owner/repo`), `GITHUB_REPOSITORY_ID`, `GITHUB_WEBHOOK_SECRET`, optional `GITHUB_READ_TOKEN`; `LINEAR_API_KEY`, `LINEAR_TEAM_ID`; `DISCORD_WEBHOOK_URL`.
- **Produck MCP & Models:** `PRODUCK_MCP_URL=https://agentic.tryproduck.com/mcp`, `PRODUCK_MCP_TOKEN`, `PRODUCK_EXECUTION_ENABLED=true` (for managed GitHub/Discord routes), and optionally `MODEL_PROVIDER=produck_openrouter` (or `MODEL_PROVIDER=anthropic` with `MODEL_ID` and `MODEL_API_KEY`).

---

## Verification & Current Project Status

Commands and results observed on the current `main` branch (`f3ca629`):

- **Frontend (`api-glue/web`):**
  - `npm run lint` (`eslint .`) — **passed**
  - `npm run build` (`tsc -b && vite build`) — **passed** (1,635 modules transformed)
  - `npm run test` (`vitest run`) — **20 passed across 4 files** (`App.test.tsx`, `ConnectionsPage.test.tsx`, `RunDetailPage.test.tsx`, `RunsPage.test.tsx`)
- **Backend tests (`api-glue/tests`):**
  - `pytest -q` (run without a conflicting `.env` in CWD) — **78 passed, 4 failed** (82 total). The 4 failures in [`tests/integration/test_api.py`](api-glue/tests/integration/test_api.py) assert `401` on unauthenticated `/api/*` requests in fixture mode, whereas commit `f3ca629` intentionally disabled fixture-mode operator auth (`operator_auth_disabled = resolved.is_fixture`) for hosted demos.
- **Python static checks (`api-glue/`):**
  - `ruff check src tests` — 1 import-sorting warning (`I001` in `src/api_glue/config.py`).
  - `mypy src` — 4 type errors across `src/api_glue/worker.py` and `src/api_glue/core/service.py` (related to the `ModelClient` union signature and an optional list iteration).
- **Starter CLI (`archive/quack-cli/`):**
  - `python -m unittest discover -s archive/quack-cli -v`
