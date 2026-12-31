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

See [`api-glue/README.md`](api-glue/README.md) for live mode setup, recovery states, portable export verification, and troubleshooting.
