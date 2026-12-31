# Project memory

## Current handoff

**Stage** — T0 complete and MVP implemented through T8 in fixture/offline scope. Backend, durable worker, isolatable provider adapters, operator console, recovery flows, and sanitized standalone export are working and covered by local checks. All fixture evidence is green; live provider/model paths are implemented/mocked but **not live-verified**.

**Next action** — If explicit live authorization and dedicated test resources are supplied: copy `.env.example` to `.env`, set `APP_MODE=live` with a separate database and `OPERATOR_TOKEN`, configure dedicated GitHub/Linear/Discord (and optionally model/Produck) settings, run `POST /api/connections/check` until live connection checks pass, then perform one authorized signed GitHub `issues` delivery and compare actual Linear and Discord IDs by read-back. Keep exported live verification separate. Without those resources, the fixture deliverable is ready as documented in [README](../README.md).

**User objective** — One developer, 48 hours, small API budget. Build API-Glue with webhook recovery for Claude Code. Prioritize a working product, necessary multi-service operations and safe authentication and retries. The exact event-specific runtime requirements still need confirmation for live resources.

## Decisions in this starting pack

| ID | Choice | Rationale | Revisit if |
| --- | --- | --- | --- |
| D1 | One issue-opened event, Linear task, Discord message | Simple dependency chain with a visible partial failure | Required tools are unavailable or the brief changes |
| D2 | Python export, shared runtime, typed editable plans | Portable code without evaluating arbitrary model output | A second runtime is explicitly requested |
| D3 | SQLite and one worker | Restartable state for one demo operator | Multiple operators or distributed deployment become required |
| D4 | Model interprets impact. Code enforces authorization and delivery | Easier to test ambiguous inputs and contain mistakes | New policy has verified test cases |
| D5 | An unknown write outcome pauses | Replaying blindly can create duplicates | Provider proves safe idempotent replay for that operation |
| D6 | Offline fixtures and visibly separate live adapters | Development can proceed without exposing accounts | Live evidence has been collected, with fixtures retained for regression |

Additional implementation decisions:

- Fixture mode is network-free even when model settings exist; the deterministic fixture planner/classifier is always used. Operator auth uses a bearer token on `/api/*`; fixture loopback may bootstrap an ephemeral token unless an explicit `OPERATOR_TOKEN` disables bootstrap; live mode requires explicit `OPERATOR_TOKEN`.
- Linear always uses direct GraphQL because Produck discovery has no Linear routes. Direct GitHub read/Discord are the portable live defaults; Produck execution is selected only when `PRODUCK_EXECUTION_ENABLED=true` and a token is configured. There is no silent fallback between transports.
- Plan activation requires a successful preview, matching canonical plan hash, matching workspace, and passing live configuration/connection checks in live mode. Criteria changes create a new immutable draft.
- Recovery preserves verified receipts: known Discord rejection permits one deterministic `shorten_discord_content` repair (task URL and marker preserved); ambiguous writes/lost replies enter reconciliation with no blind POST retry; auth failures enter `auth_blocked`; rate limits persist due times and exhaust after 3 attempts.
- Export includes curated runtime modules, approved plan JSON, sanitized manifest, fixtures, `.env.example`, lockfiles, README, and offline tests; excludes operator console, database, `.env`, secrets, and local paths.

## Capability evidence

Provider documentation indicates possible operations. Installed MCP exposure, identity, authorization, paid access and live success remain unverified. Update rows independently.

| Operation | Transport observed | Status | Sanitized evidence |
| --- | --- | --- | --- |
| Produck workflow search and load | MCP (`produck-api-router` v0.2.0) | Verified (live) | `search` and `execute` verified live using a local bearer key (redacted); 55 services indexed (`github`: 1,269 routes, `discord`: 250, `asana`: 310, `notion`: 69, `openrouter`: 215); no Linear routes found in discovery |
| Produck connected-tool search and execution | MCP (`produck-api-router` v0.2.0) | Partial (runtime verified; apps unconnected) | Runtime `execute` returned `status: tested` and public route `openrouter:get:/audio/transcriptions/models` returned HTTP `200` (`148 ms`). Managed GitHub/Discord/OpenRouter chat routes remain `connect_required` until linked in Produck Dashboard → Connections |
| GitHub signed ingress and issue read | `internal` ingress / `fixture` or `direct` read | Fixture verified; live untested | Local HMAC signature verification before parsing, allowlist/event/size/dedupe tests pass; fixture source read works; direct GitHub read adapter tested against mocked HTTP with auth/error mapping; no live repository call made |
| Linear team and issue reads | `direct` GraphQL / `fixture` | Fixture verified; live untested | Fixture read-back verifies team/title/source marker; direct GraphQL read/verify tested with mocked HTTP; never routed through Produck |
| Linear create | `direct` GraphQL / `fixture` | Fixture verified; live untested | Fixture creates deterministic `ENG-*` receipts with read-back; direct adapter tests cover mutation success, GraphQL HTTP-200 errors, partial results, auth/rate limits; no live Linear key or team configured |
| Discord send and message read | `direct` webhook / `fixture` | Fixture verified; live untested | Fixture send/read-back and deterministic faults (`discord_reject`, `discord_lost_reply`, `discord_auth`, `discord_rate_limit`) tested; direct adapter uses `wait=true`, allowed-mentions disabled, URL redaction, length prevalidation and read-back, tested with mocked HTTP; no live webhook configured |
| Live model prompt and classification | `internal` client (fixture fallback) | Fixture verified; live untested | Fixture mode always uses deterministic planner/classifier with no network; live model adapter validates structured output/evidence/budget and falls back to review on errors, tested with mocked HTTP only |
| Standalone fixture export | Local ZIP | Offline verified | `/tmp/opencode/api-glue-export.zip` (44 entries, sanitized scan clean); extracted in `/tmp/opencode/export-verify`; all 9 fixture scenarios exited 0 with clean environment; extracted offline tests passed 5; live export verification not run |

## Session update protocol

At each milestone replace the current handoff with the real state. Preserve decisions and append one compact entry below. Keep the last five entries here and move older detail into ordinary project history if it grows. Omit credentials, full URLs containing tokens, unredacted issue text and private traces.

```text
Date and task
Changed paths and observed behavior
Check command, exit status, passed or failed counts
Transport and redacted evidence reference
Remaining blocker or decision
Next runnable action
```

## Session updates

```text
2026-12-31 UTC — Added interactive Produck MCP search/execute explorer, 3-API live chain, Vite proxy env, and export re-verification
Changed paths: api-glue/src/api_glue/worker.py, api-glue/src/api_glue/core/service.py, api-glue/src/api_glue/api/main.py, api-glue/web/src/types.ts, api-glue/web/src/pages/ConnectionsPage.tsx, api-glue/web/vite.config.ts, api-glue/tests/integration/test_api.py, api-glue/web/src/ConnectionsPage.test.tsx, README.md, api-glue/docs/memory.md.
Observed behavior: moved `utc_now()` inside SQLite BEGIN IMMEDIATE lock in `RunWorker.claim_next()` (10/10 stress passes on `test_two_workers_cannot_double_claim_or_double_write`); added authenticated `POST /api/produck/search`, read-only GET `POST /api/produck/execute`, and `POST /api/produck/chain-demo` (open-meteo-geocoding -> open-meteo -> frankfurter with string lat/lon); added interactive Live Produck MCP Explorer panel in `ConnectionsPage`; added `VITE_API_TARGET` support in `vite.config.ts` (default `http://127.0.0.1:8000`).
Export verification (Windows, clean env without PYTHONPATH/tokens): `api-glue-1548edb01cc47f2e.zip` (44 entries, 165,698 bytes) ran `python -m api_glue demo --fixture critical` (exit 0) and `python -m pytest -q` (5 passed, 1 warning).
Remaining blocker: connect GitHub, Discord, and OpenRouter in Produck Dashboard -> Connections for live end-to-end issue triage; record <3 min demo video.
```

```text
2026-12-31 UTC — Verified live Produck MCP search/execute, added OpenRouter MCP model client & UI probe
Changed paths: api-glue/src/api_glue/config.py, api-glue/src/api_glue/core/model_client.py, api-glue/src/api_glue/providers/produck.py, api-glue/src/api_glue/worker.py, api-glue/src/api_glue/core/service.py, api-glue/src/api_glue/api/main.py, api-glue/web/src/types.ts, api-glue/web/src/pages/ConnectionsPage.tsx, unit/integration/frontend tests, docs/memory.md, docs/tasks.md, README.md.
Observed behavior: updated ProduckMCPClient and _execute_js to official async arrow-function Code Mode; fixed pydantic-settings parsing for comma-separated ALLOWED_ORIGINS and blank GITHUB_REPOSITORY_ID; added ProduckOpenRouterModelClient (MODEL_PROVIDER=produck_openrouter) calling openrouter:post:/chat/completions via Produck MCP; added authenticated POST /api/produck/live-probe and "Test live Produck MCP" UI panel in ConnectionsPage without altering fixture-offline POST /api/connections/check.
Transport and redacted evidence: live probe against produck-api-router v0.2.0 succeeded (tools: search, execute; 55 services; execution.status=tested; public openrouter:get:/audio/transcriptions/models HTTP 200 in 148 ms). Managed GitHub/Discord/OpenRouter chat routes remain connect_required until linked in Produck Dashboard -> Connections. No API keys recorded.
Remaining blocker: connect GitHub, Discord, and OpenRouter in Produck Dashboard -> Connections for live end-to-end issue triage; record <3 min demo video.
```

```text
2026-12-30 UTC — Implemented API-Glue MVP through fixture/offline T8 scope
Changed paths: src/api_glue/** (api, core, providers, storage, worker, exporter, cli), web/** (React console + Vitest/RTL tests), tests/** (unit/integration, 78 tests), README.md, .env.example, pyproject.toml, docs/tasks.md, docs/memory.md. Preserved seeded files and unrelated work.
Observed behavior: fixture prompt -> plan -> zero-write preview -> activation; signed fixture delivery -> review/qualify/skip; Linear fixture receipt -> Discord post/read-back; deterministic Discord rejection repair/resume preserving verified Linear receipt; lost-reply reconciliation; auth-blocked resume; rate-limit backoff/exhaustion; duplicate delivery/business-key reuse; pause/resume; live disabled behavior and structured auth/validation errors; sanitized export download. Real local browser walkthrough completed the fixture flow and repair recovery without database edits; headless Chromium layout checks at 390/900/1280 px on Builder/Runs/Connections showed no horizontal overflow and 44 px nav targets.
Checks (exit status 0 unless noted): `.venv/bin/pytest -q` -> 78 passed, 1 warning (StarletteDeprecationWarning from test client dependency); `.venv/bin/ruff check src tests` -> All checks passed; `.venv/bin/python -m compileall -q src` -> 0; `.venv/bin/mypy src` -> Success: no issues found in 30 source files; `cd web && npm run lint` -> clean; `npm run build` -> succeeded (1635 modules); `npm run test` -> 18 passed across 4 files. Defects fixed during verification: missing `active_version_id` in activation row query and mypy/ruff findings.
Transport and redacted evidence: fixture mode uses `internal` trigger/model and `fixture` adapters; live defaults are `internal` signed ingress, `direct` GitHub read, `direct` Linear GraphQL, `direct` Discord webhook; Produck `execute` was HTTP 401 unauthenticated and discovery had no Linear routes, so managed live transport is blocked/untested. No live GitHub/Linear/Discord/model calls were made; no tokens, private payloads or full webhook URLs recorded.
Remaining blocker: live resources/authorization absent; Produck execute unauthenticated; live identity validation, live export receiver run and timed live rehearsal not performed.
Next runnable action: with explicit live authorization, configure dedicated test resources and `OPERATOR_TOKEN` in live mode, run connection checks until passing, execute one signed test delivery and verify actual provider IDs; otherwise use fixture/offline deliverable.
```

## Open questions to resolve from the environment

- Which test repository, team and Discord destination are explicitly authorized for live work? None are configured/authorized yet, so all live writes remain blocked.
- Can Produck `execute` be authenticated and managed GitHub/Discord routes connected? Currently `execute` returns HTTP 401 and no Linear routes exist, so Linear stays direct GraphQL.
- What rate limits and access restrictions apply to live accounts? What is the remaining application model budget? Unverified; fixture checks reserve zero live model calls.
- Most recent fixture dry run, recovery and export outcomes are recorded in the session update above; live dry run/execution/restart evidence remains pending authorization.

## Resume rule

Read current facts before relying on old notes. If the working tree disagrees with this document, reconcile using tests, provider receipts and version control. Never turn a planned action into a completed action solely from a prior note.
