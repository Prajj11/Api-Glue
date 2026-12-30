# Project Memory — API-Glue

## Environment Facts
- OS: Windows
- Python: 3.13.14 (`python`), `pip` 26.1.2
- Node: v24.22.3, `npm`: 11.19.1 (use `npm.cmd` in PowerShell because `npm.ps1` is blocked by execution policy)
- Existing files preserved: `quack.py`, `README.md`, `test_quack.py` (2 unit tests passing)

## Produck MCP Capability Check (Observed)
- `produck:search` (hosted discovery):
  - Works without local daemon; 55 services indexed.
  - `github` (`github:get:/repos/{owner}/{repo}/issues/{issue_number}`) and `discord` (`discord:post:/channels/{channel_id}/messages`) exist with `auth_policy: "managed"`, `auth_status: "connect_required"`.
  - `linear` is **not** in the 55-service catalog (`0` matches).
- `produck_produck` (local daemon `127.0.0.1:7457`):
  - `produck_status` returned `linked: false`, `not signed in (capture-only)`, and `ECONNREFUSED` on daemon endpoints.
  - `produck_list_connections` and `produck_find_app_tools` failed with `ECONNREFUSED`.
- **Decision**: Isolate provider calls behind `ProviderAdapter` with explicit `transport` (`fixture`, `native_http`, `produck_mcp`). Default to `fixture` for deterministic offline execution and testing; support `native_http` when live test credentials are provided. Never label `fixture` or `native_http` as Produck calls.

## Key Design Decisions
- Use FastAPI + Pydantic v2 + HTTPX + SQLite (`sqlite3` with WAL mode) for backend.
- Use React + TypeScript + Vite for frontend.
- Worker durability: SQLite `runs` and `run_steps` tables store idempotency keys, step status, `external_id`, `external_url`, `read_back_verified`, and sanitized receipts. Worker can be restarted at any time and resumes only incomplete steps.
- Ambiguous timeout during external write transitions step to `ambiguous_timeout` and run to `needs_reconciliation` rather than blindly retrying.

## Resume Instructions
- Backend: `cd backend; .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000`
- Frontend: `cd frontend; npm.cmd run dev`
- Tests: `python -m unittest -v` (root) and `cd backend; .\.venv\Scripts\python.exe -m pytest -v`
- Frontend Build: `cd frontend; npm.cmd run build`
