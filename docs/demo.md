# API-Glue Setup, Demo Script & Evidence Checklist

## 1. Setup Instructions
```powershell
# 1. Backend
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000

# 2. Frontend (separate terminal)
cd frontend
npm.cmd run dev
```
Open `http://localhost:5173`. All operations run safely on local deterministic fixtures by default (`API_GLUE_LIVE_MODE=false`).

## 2. 90-Second Demonstration Script
1. **0:00–0:15 — Connection Check**: Point out the Connection Check panel showing `fixture` transport for GitHub Trigger, Linear (`Engineering`), and Discord (`#bugs`), plus the honest Produck MCP capability report.
2. **0:15–0:30 — Plan & Approval**: Show the pre-loaded initial prompt, click **Generate Plan** (or show **Prompt 2: Security** and **Unsupported (Jira/Slack)** limitation), then click **Approve & Enable Plan v1**.
3. **0:30–0:45 — Happy Path & Deduplication**: Click **1. Valid Severe Issue** -> inspect `ENG-101` and Discord read-back verification. Click **3. Replay Duplicate** -> show `duplicate_ignored`.
4. **0:45–1:05 — Failure Recovery**: Click **5. Simulate Discord Failure** -> run enters `failed_recoverable` while `ENG-101` succeeded. Click **Restart Worker**, then **Repair & Resume Failed Step** -> Discord succeeds while Linear ID `ENG-101` remains unchanged.
5. **1:05–1:20 — Ambiguity & Lost Response**: Click **2. Ambiguous Issue** (`needs_review`) and **6. Lost Response (Timeout)** (`needs_reconciliation`) to show safe pauses without blind retries.
6. **1:20–1:30 — Export**: Click **Export Python Project (.zip)**, unzip into a clean directory, and run `pytest -v` offline.

## 3. Recorded-Evidence Checklist
- [x] `python -m unittest -v` (existing `test_quack.py` passes)
- [x] `backend/.venv/Scripts/python.exe -m pytest -v` (6/6 tests pass, including clean-dir offline export test)
- [x] `frontend`: `npm.cmd run build` (`tsc -b && vite build` passes)
- [ ] Optional live test mode: requires `API_GLUE_LIVE_MODE=true` + `LINEAR_API_KEY` + `LINEAR_TEAM_ID_ENGINEERING` + `DISCORD_BOT_TOKEN` + `DISCORD_CHANNEL_ID_BUGS`

## 4. What Produck Contributed
- `produck:search` (hosted discovery) verified 55 indexed services, including `github` (`github:get:/repos/{owner}/{repo}/issues/{issue_number}`) and `discord` (`discord:post:/channels/{channel_id}/messages`), both marked `auth_policy: "managed"`, `auth_status: "connect_required"`.
- `produck:search` confirmed `linear` is not in the 55-service catalog (`0` matches).
- `produck_produck` local daemon (`127.0.0.1:7457`) was not running/linked (`ECONNREFUSED`), so `produck_list_connections`, `produck_find_app_tools`, and `produck_run_app_tool` were unavailable at runtime.
- All runtime execution in this MVP ran via `fixture` (and `native_http` when live env vars are configured), never mislabeled as Produck calls.
