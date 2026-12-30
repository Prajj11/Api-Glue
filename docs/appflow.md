# Application Flow — API-Glue

## 1. Onboarding & Connection Check
1. User opens the app and views the **Connection Check** panel.
2. App queries `GET /api/connections` and displays:
   - GitHub Trigger (signature verification status & mode)
   - Linear (`Engineering` alias, `fixture` vs `native_http`)
   - Discord (`#bugs` alias, `fixture` vs `native_http`)
   - Produck MCP (documents discovery availability and local daemon status honestly)

## 2. Prompt -> Plan Preview -> Approval
1. User enters or selects a prompt in **Workflow Builder** and clicks **Generate Plan**.
2. `POST /api/workflows/plan` returns either:
   - A validated `WorkflowPlan` (draft, `plan_version=1`) with parsed trigger, severity criteria, title template, destination aliases, and ambiguity policy (`needs_review`).
   - Or an `UnsupportedRequest` error detailing the exact missing capability.
3. User clicks **Approve & Enable Plan** (`POST /api/workflows/{id}/approve`), locking `plan_version` and authorizing external writes for that version.

## 3. Event Delivery & Classification
1. A signed webhook arrives at `POST /api/webhooks/github` (via live GitHub or the UI's synthetic event tester).
2. Backend verifies `X-Hub-Signature-256` -> rejects invalid signatures (`401`).
3. Backend checks `X-GitHub-Delivery` -> ignores duplicates (`duplicate_ignored`).
4. Classifier evaluates the issue:
   - **Severe match**: creates `Run` (`queued`), executes Step 1 (`create_linear_issue` + read-back), then Step 2 (`post_discord_message` + read-back) -> `succeeded`.
   - **Ambiguous**: creates `Run` (`needs_review`), performs **zero** external writes, waits for user to click **Approve & Run** (`POST /api/runs/{id}/approve-review`) or **Dismiss**.

## 4. Failure Recovery & Reconciliation
1. **Known failure on Step 2** (e.g., Discord returns 403/502 or simulated failure):
   - Step 1 (`create_linear_issue`) is already `succeeded` with `external_id` (e.g., `ENG-101`).
   - Step 2 (`post_discord_message`) is marked `failed`; Run is `failed_recoverable`.
   - Worker restarts or user clicks **Repair & Resume Failed Step** (`POST /api/runs/{id}/resume`).
   - Engine skips Step 1 (preserving `ENG-101`), retries only Step 2, verifies via `get_message`, and marks Run `succeeded`.
2. **Lost response / timeout on Step 2**:
   - Step 2 enters `ambiguous_timeout`; Run enters `needs_reconciliation`.
   - User inspects Discord externally and either clicks **Confirm External Write** (recording manual verification) or **Retry Step** (explicitly acknowledging risk).

## 5. Project Export
1. User clicks **Export Python Project** (`GET /api/workflows/{id}/export`).
2. Backend generates `api-glue-export.zip` containing the validated `plan.json`, standalone `runtime.py`, `app.py`, `fixtures.py`, `requirements.txt`, `.env.example`, `README.md`, and `test_exported.py`.
3. User unzips anywhere and runs `pytest` offline.
