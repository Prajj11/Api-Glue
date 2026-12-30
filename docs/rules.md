# Engineering & Safety Rules — API-Glue

## 1. Model & Execution Boundaries
- **No arbitrary code execution**: Natural-language planner output must be parsed into strict Pydantic v2 schemas (`WorkflowPlan`, `ImpactClassification`). Never execute model-generated code, shell commands, or dynamic URLs.
- **Explicit limitations**: If a user prompt requests an unsupported trigger, provider, or action (e.g., Slack, Jira, PR review, scheduled cron), return a structured `supported: false` response listing the exact unsupported capability. Never silently substitute a supported service.
- **Ambiguity requires human review**: When issue severity is ambiguous (low confidence or conflicting signals), pause the run in `needs_review`. Never auto-create external issues for ambiguous reports.

## 2. External Effects & Credentials
- **Fixtures by default**: All tests, demos, and default runs use deterministic local `fixture` adapters.
- **Authorization before live writes**: Live HTTP adapters (`native_http`) only activate when explicitly enabled in test mode with environment variables (`GITHUB_WEBHOOK_SECRET`, `LINEAR_API_KEY`, `DISCORD_BOT_TOKEN`) AND after user approval of the `plan_version`.
- **No secrets in repo or chat**: Never hardcode tokens, never commit `.env`, and never ask the user to paste secrets in chat. Exported projects use `.env.example` with safe placeholders.
- **Honest transport reporting**: Every step receipt must record the actual transport (`fixture`, `native_http`, or `produck_mcp`). Never label native HTTP or fixture calls as Produck calls.

## 3. Idempotency & Recovery Guarantees
- **Never promise universal exactly-once delivery**: State clearly that API-Glue provides at-least-once step execution with idempotency keys, read-back verification, and manual reconciliation on ambiguous timeouts.
- **Preserve earlier writes**: On resume after a downstream failure, never re-run a step whose status is `succeeded` and has a verified external ID.
- **Pause on lost responses**: If a write times out or drops after dispatch without a trustworthy receipt, transition the step to `ambiguous_timeout` and the run to `needs_reconciliation`.

## 4. Testing & Code Quality
- Keep `quack.py` and `test_quack.py` passing at all times.
- Every core state transition (valid, duplicate, bad signature, ambiguous, Step 2 failure + resume, lost response reconciliation, export offline test) must have automated test coverage.
- Only report tests as passing after running them on the final code.
