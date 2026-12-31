# ProDuck — API-Glue

Prompt-driven **GitHub Issue → Linear Task → Discord Notification** workflow with preview and approval, durable SQLite recovery, an operator console, and a deterministic standalone Python project export.

## Repository Layout

| Path | Description |
| --- | --- |
| [`api-glue/`](api-glue/) | **Primary application** — FastAPI control & webhook API, durable SQLite worker, React + TypeScript operator console (`web/`), Produck MCP & direct provider adapters, standalone ZIP exporter, and full test suite (78 Python tests, 18 frontend tests). See [`api-glue/README.md`](api-glue/README.md) and [`api-glue/docs/`](api-glue/docs/). |
| [`archive/mvp-v1/`](archive/mvp-v1/) | Earlier API-Glue MVP prototype (`backend/`, `frontend/`, `docs/`), including Python/Node.js codegen and public API discovery demos. |
| [`archive/quack-cli/`](archive/quack-cli/) | Initial starter zero-dependency task-note CLI (`quack.py`, `test_quack.py`). |

## Webhook & API Hook Overview

Both **webhooks** and **API hooks** are implemented in [`api-glue/`](api-glue/):

- **Inbound Webhook**: `POST /hooks/github` (also exposed in standalone `api_glue.receiver:app`) with raw-body HMAC-SHA256 verification, repository allowlist, event/action filtering, payload size cap, delivery deduplication, and business-key reuse.
- **Outbound Webhook**: Discord Incoming Webhook (`POST https://discord.com/api/v10/webhooks/{id}/{token}?wait=true`) with read-back verification (`GET .../messages/{id}`) and probe.
- **Operator Control REST API**: `/health`, `/api/session/local`, `/api/capabilities`, `/api/connections/check`, `/api/plans/*`, `/api/integrations/*`, `/api/runs/*`, and `/api/demo/deliver` (bearer-token protected in `/api/*`).
- **Outbound Provider API Hooks**: Direct Linear GraphQL (`https://api.linear.app/graphql`), GitHub REST (`https://api.github.com/repos/...`), Anthropic model client (`api_glue/core/model_client.py`), and Produck MCP JSON-RPC (`https://agentic.tryproduck.com/mcp` `search`/`execute`).

> **Note:** Fixture/offline mode is verified; live provider calls require explicit credentials in `.env` with `APP_MODE=live`.

## Quickstart (`api-glue/`)

### With `uv` (recommended)

```bash
cd api-glue
uv sync --frozen
uv run python -m api_glue.storage.migrate

# Terminal 1: API server
uv run uvicorn api_glue.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2: durable worker
uv run python -m api_glue.worker

# Terminal 3: operator console
cd web
npm ci
npm run dev
```

### Running Tests

**Primary app (`api-glue/`):**

```powershell
# PowerShell
$env:PYTHONPATH="api-glue/src"
python -m pytest api-glue/tests -q

# Frontend (from api-glue/web)
cd api-glue/web
npm run test
```

```bash
# With uv (from api-glue/)
uv run pytest -q
```

**Starter CLI (`archive/quack-cli/`):**

```bash
python -m unittest discover -s archive/quack-cli -v
```

## Quackathon Submission Write-Up

- **What API-Glue does:** Turns a plain-English rule into a typed, versioned, previewable workflow (`GitHub Issue → Linear Task → Discord Notification`) backed by raw-body HMAC-SHA256 webhook verification, a durable SQLite worker with leases, step-level repair/reconciliation, an operator console, and a standalone sanitized Python ZIP export.
- **How we used Produck MCP:** Connected directly to `https://agentic.tryproduck.com/mcp` (`produck-api-router v0.2.0`) using official `async () => { ... }` Code Mode for both `search` (discovering 55 services including GitHub, Discord, Asana, Notion, and OpenRouter) and `execute` (live-verified `status: tested` and public `openrouter:get:/audio/transcriptions/models` HTTP `200`, `39` models). Added:
  - Interactive **Live Produck MCP Explorer** in the **Connections** UI (`POST /api/produck/search`, read-only GET `POST /api/produck/execute`, and a live 3-API chained workflow `POST /api/produck/chain-demo`: `open-meteo-geocoding` → `open-meteo` → `frankfurter`).
  - `MODEL_PROVIDER=produck_openrouter` (`ProduckOpenRouterModelClient`) so model calls route through Produck MCP `openrouter:post:/chat/completions`.
  - Authenticated `POST /api/produck/live-probe` button while keeping offline fixture checks network-free.
  - Configurable `VITE_API_TARGET` in `api-glue/web/vite.config.ts` (defaults to `http://127.0.0.1:8000`).
- **Reliability highlights:** HMAC-SHA256 verification before JSON parsing, delivery deduplication and business-key reuse, persisted intents and read-back receipts, deterministic Discord formatting repair that preserves the verified Linear receipt (zero duplicate tasks), explicit `reconcile` state on lost replies (no blind retry), bounded rate-limit retries, and `auth_blocked` pause/resume.
- **Verified standalone export (Windows):** Generated `api-glue-1548edb01cc47f2e.zip` (44 entries, 165,698 bytes), extracted cleanly with `PYTHONPATH` and provider tokens stripped, ran `python -m api_glue demo --fixture critical` (`exit 0`), and passed `python -m pytest -q` (**5 passed**).
- **3-minute demo flow:**
  1. **Connections (`0:00–0:40`):** Click **Test live Produck MCP**, then **Run 3-API Produck chain** and **Search Produck routes** to show live multi-service Produck MCP `search` + `execute`.
  2. **Builder (`0:40–1:15`):** Load example prompt → generate typed plan → zero-write dry test → activate.
  3. **Runs & recovery (`1:15–1:55`):** Deliver critical issue → deliver **Discord rejection** fault (`ENABLE_TEST_FAULTS=true`) → **Preview repair** → **Resume Discord only** (Linear ID preserved).
  4. **Safety states (`1:55–2:20`):** Ambiguous issue → `review`; lost reply → `reconcile`.
  5. **Portable export (`2:20–2:50`):** Download Python project ZIP, unzip in a clean directory, and run `pytest` offline.

See [`api-glue/README.md`](api-glue/README.md) for live mode setup, recovery states, portable export verification, and troubleshooting.
