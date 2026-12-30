# Product Requirements Document (PRD) — API-Glue

## 1. Vision & Problem Statement
Developers frequently need small, reliable event-driven integrations (e.g., triaging severe GitHub issues into Linear and notifying Discord) without standing up heavyweight workflow platforms or writing brittle webhook glue from scratch. When a downstream API fails mid-run, naive scripts either drop the event or duplicate earlier writes on retry.

**API-Glue** lets a developer describe an event-driven integration in plain English, review the typed rules and destination aliases, test it against signed synthetic or live test events, approve writes, inspect delivery runs, recover from a failed destination without duplicating earlier successful writes, and export a standalone, tested Python project.

## 2. Target User
- **Primary user**: A solo developer / maintainer of a GitHub repository who uses Linear for issue tracking and Discord for team notifications.
- **Initial prompt**:
  > “When someone opens a GitHub issue describing data loss or a complete outage, create a Linear issue for the Engineering team and post its link in the bugs channel on Discord. Send ambiguous reports to me for review.”

## 3. Core Scope (MVP)
1. **Constrained Natural-Language Planner**:
   - Accepts plain-English integration descriptions within supported capabilities:
     - Trigger: `github.issues.opened`
     - Severity / impact criteria (e.g., data loss, complete outage, security breach, or custom keyword/impact rules)
     - Title template & configured destination aliases (e.g., Linear team `Engineering`, Discord channel `bugs`)
     - Ambiguity policy: route ambiguous reports to `needs_review` for human approval
   - Demonstrates at least two distinct valid prompts producing different valid workflows.
   - Rejects unsupported requests (e.g., Jira, Slack, scheduled cron, PR merges) with an exact, explicit limitation message—never silently substituting services.
2. **Typed Workflow Plan, Versioning & Approval**:
   - Plans are validated in Python (Pydantic v2) against supported triggers, fields, aliases, and policies.
   - External writes require explicit user approval scoped to the approved `plan_version`.
3. **Durable Event-to-Result Execution Engine**:
   - Receives signed GitHub webhook deliveries (`X-Hub-Signature-256`, `X-GitHub-Delivery`).
   - Enforces signature verification and delivery-ID deduplication.
   - Executes steps sequentially in SQLite-backed durable state (`create_linear_issue` -> `post_discord_message`), with read-back verification (`get_linear_issue`, `get_discord_message`).
   - Tracks per-step status, transport (`fixture`, `native_http`, `produck_mcp`), idempotency keys, and sanitized receipts.
4. **Failure Recovery & Reconciliation**:
   - **Known rejection recovery**: Simulate a known rejection before Discord sends (e.g., 400/403 or simulated channel error), restart/resume the worker, repair only the failed Discord step, and verify the Linear issue ID remains unchanged (no duplicate Linear issue created).
   - **Ambiguous lost response**: When a write request times out or loses its response with no trustworthy receipt, pause the run in `needs_reconciliation` rather than blindly retrying or claiming exactly-once delivery.
5. **Developer UI (React + TypeScript + Vite)**:
   - **Connection Check**: Shows live/fixture status and actual transport per provider (GitHub, Linear, Discord) plus Produck MCP discovery/runtime status.
   - **Workflow Builder**: Prompt input, typed plan preview, rules/aliases/limitation display, test-event runner, and approval/enable toggle.
   - **Run Detail & Recovery**: Step-by-step timeline showing what succeeded, what failed, receipts, and exact consequence of the next action (Approve, Resume Failed Step, Reconcile).
6. **Deterministic Python Project Export**:
   - Generates a downloadable `.zip` containing a standalone Python project using the validated plan and shared runtime, locked `requirements.txt`, `.env.example` (safe placeholders), `README.md`, fixtures, and `pytest` / `unittest` suite.
   - Must unzip into a clean temporary directory and pass tests offline without the original repository on `PYTHONPATH`.

## 4. Explicit Exclusions
- Universal exactly-once delivery guarantees (explicitly avoided; we use idempotency keys, read-back verification, and `needs_reconciliation` for ambiguous timeouts).
- Arbitrary code execution from LLM output.
- Production deployments, multi-tenant auth, or unapproved external writes.
- Modifying or replacing existing `quack.py` CLI behavior.

## 5. Success Conditions
- Signed valid event -> Linear issue created & verified -> Discord message posted & verified.
- Duplicate delivery ID -> deduplicated (`duplicate_ignored`), no duplicate writes.
- Invalid signature -> rejected (`401`), no run created.
- Ambiguous issue -> routed to `needs_review`, no external writes until approved.
- Failed Discord step -> resumed after worker restart -> Discord succeeds, Linear ID unchanged.
- Lost response / timeout -> paused in `needs_reconciliation`.
- Exported zip runs offline in a clean temp dir and passes all tests.
