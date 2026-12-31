# Delivery checklist

One developer, 48 elapsed hours. These are planning windows with time for breaks and contingency. Complete the first working flow early. Each box requires the listed evidence. Record partial or blocked results in [memory](memory.md). All implementation tasks start open.

## T0 · Before implementation · 0–1 h ✓

- [x] Read all eight planning files and reconcile the workflow, state names, UI and permissions. Check local project instructions, tools and user edits. Record the result before writing source code.
- [x] Inspect actual Produck tools available in Claude Code and in the runtime. Search for GitHub issue retrieval, Linear issue creation and retrieval, Discord webhook execution and retrieval. Save only sanitized schema and permission evidence.
- [x] Determine whether a direct adapter is allowed by the event brief. Record missing credentials, actual runtime transports and any mandatory sponsor gap. Confirm the project time limit.
- [x] Identify dedicated test destinations and authorization boundaries. No live writes in discovery.

**Exit check** — A capability matrix distinguishes verified reads, available schemas, blocked calls and untested writes. Continue local work even if external access is blocked.

*Completed: 2026-12-30. Initial Produck connected-tool discovery listed managed GitHub/Linear/Discord tools requiring connect_first; runtime MCP follow-up (`produck-api-router` v0.2.0) found `search` reachable and `execute` blocked with HTTP 401 `access denied, not authenticated`, with no Linear routes in discovery. GitHub signature validation is local. Capability matrix recorded in [memory](memory.md).*

## T1 · Foundation · 1–5 h · depends on T0 review

- [x] Create local project layout, lockfiles, environment example, ignore rules, health endpoint, fixture workspace and test runner.
- [x] Implement typed plans, issue facts, operation receipts, effect keys and migrations. Begin with the single supported workflow.
- [x] Verify that starting twice preserves existing database state. Confirm no secrets are printed or tracked.

**Exit check** — A clean checkout can initialize a temporary database and pass a schema validation test.

*Evidence: `uv.lock`, `web/package-lock.json`, `.env.example`, `.gitignore`, `/health` test, migrations 1–3, idempotent `init_db` state-preservation test, plan schema tests, secret/redaction assertions and export secret scan.*

## T2 · Event receipt and durable execution · 5–11 h · depends on T1

- [x] Verify signatures and repository allowlist. Cover ping, irrelevant action, malformed payload and duplicate event.
- [x] Atomically record event and run. Add claim, lease recovery, per-step intent and receipts. Keep network calls outside transactions.
- [x] Run the complete qualifying fixture through Linear and Discord adapters. Add an ambiguous case and a skipped case.
- [x] Confirm no second external effect on concurrent duplicate delivery.

**Exit check** — Repeat one event, restart the worker and show the same two verified fixture record IDs.

*Evidence: `test_ingest.py` signature/allowlist/event/malformed/concurrent delivery tests; `test_workflow_recovery.py` happy path, skipped/review, restart with saved receipt, and two-worker single-claim tests.*

## T3 · Prompt and routing · 11–15 h · depends on T1

- [x] Build the natural-language planner with a strict result schema. Add deterministic fixture responses and a clearly labeled model adapter.
- [x] Evaluate two different rule prompts and the three cases in the PRD. Add ambiguous language and malicious instructions as regression fixtures.
- [x] Implement dry run, scoped approval, immutable plan versions and source evidence display.

**Exit check** — Changing the criteria changes the result for a relevant issue. Dry runs trigger zero provider writes.

*Evidence: `test_planner_classifier.py` prompt/rule/criteria/hash/schema/model adapter tests and `test_api.py` plan lifecycle with preview writes = 0 and explicit criteria override.*

## T4 · Provider adapters · 15–22 h · depends on T2 and T3

- [x] Add Produck discovery and execution where available. Keep honest evidence for every operation. Test missing integration behavior.
- [ ] Add restricted direct providers for portability. Validate test repository, team and webhook identity. Reject an erroneous GraphQL 200.
- [ ] After authorization, receive one real signed GitHub issue and create and read back one Linear task. Post its URL to the test channel and read back the message.
- [x] Record results by transport and redact credentials, payload text and full webhook paths.

**Exit check** — Show actual matching provider IDs or record precisely which operation remains blocked.

*Partial: Live Produck MCP `produck-api-router v0.2.0` `search` (55 services) and `execute` (`status: tested`, public `openrouter:get:/audio/transcriptions/models` HTTP 200) are now verified, and `ProduckOpenRouterModelClient` + `POST /api/produck/live-probe` are implemented. Managed GitHub/Discord/OpenRouter chat routes still return `connect_required` until linked in Produck Dashboard → Connections, and discovery has no Linear routes. Direct adapters, GraphQL HTTP-200 error rejection, Discord read-back, GitHub read, and redaction are covered by mocked HTTP tests. Live identity validation and one authorized live GitHub→Linear→Discord run remain pending account connections/authorization.*

## T5 · Recovery · 22–28 h · depends on T2 and provider contracts

- [x] Add a deterministic pre-dispatch rejection in test mode, one bounded formatting repair and an audit record.
- [x] Resume only the failed operation after restart. Verify no second Linear call to create.
- [x] Test lost responses with and without IDs. Verify no repeat POST while uncertain.
- [x] Add bounded backoff, auth-blocked state, rate-limit handling and a visible exhausted-retry condition.

**Exit check** — Run the failure matrix including two concurrent resume attempts. Count actual write invocations.

*Evidence: `test_workflow_recovery.py` repair with concurrent resume (exactly one claim, one Linear create, one sent Discord), lost reply reconciliation, auth blocked/resume, rate-limit due times/exhaustion, expired lease/restart recovery, and two-worker claim tests; manual/API flows covered in `test_api.py`.*

## T6 · Operator console · 28–34 h · depends on T3 and T5

- [x] Build connection checks, prompt builder, preview, activation and run timeline. Surface workspace mode and actual transport.
- [x] Add recovery and reconciliation views. Verify read-only access to prior receipts while disconnected.
- [x] Test empty, error, loading and keyboard states. Check layout at 390, 900 and 1280 pixels.

**Exit check** — A user can complete the fixture demo from the UI without database edits.

*Evidence: `web/src/*.test.tsx` (18 Vitest/RTL tests) cover session/token gate, Builder preview/export/activation gating, edit invalidation, Runs states/empty/duplicate/fault delivery, RunDetail repair/reconcile/auth-blocked/error states, Connections capabilities/errors/drawer Escape; production build clean. Live browser walkthrough at 390/900/1280 px in headless Chromium showed no horizontal overflow and 44 px nav targets. Real local browser session completed the fixture flow from prompt to activation, critical delivery, Discord-rejection repair/resume preserving the verified task receipt, and safe Connections check without database edits.*

## T7 · Export · 34–39 h · depends on T4 and T5

- [x] Bundle approved plan, runtime, configuration examples, locked dependencies, local fixtures, tests and README.
- [x] Scan paths and archive contents for credentials, unsafe paths, local data, absolute project references and unneeded dependencies.
- [x] Run the extracted package in a clean directory with network disabled for the fixture test. Confirm independent imports.

**Exit check** — Report the exact command and exit status. Classify offline and live success separately.

*Offline evidence: `/tmp/opencode/api-glue-export.zip` (plan hash `1548edb01cc47f2e`, 44 entries, 167518 bytes). Extracted under `/tmp/opencode/export-verify`; with `env -i` clearing provider variables and `PYTHONPATH`, `python -m api_glue demo --fixture <scenario> --db ...` exited 0 for all 9 scenarios; `python -m pytest -q` passed 5 tests in 0.47s; import resolved inside the export; scan found no local project paths, webhook URLs, token prefixes, operator console, database, or `.env`. Live success: not run — blocked by missing live authorization/credentials.*

## T8 · Buffer and demonstration · 39–48 h · depends on T6 and T7

- [x] Fix remaining defects, take breaks and repeat the critical path from fresh state.
- [x] Run the complete test suite, type checks, production frontend build and browser tests. Save only sanitized evidence.
- [ ] Write README setup, troubleshooting, reset instructions and limitations. Record a timed rehearsal using [the script](appflow.md).
- [x] Update memory and report real vs simulated operations, Produck trace, test counts, export status and known limitations.

**Partial:** README setup/troubleshooting/reset/limitations, Quackathon write-up, and live Produck MCP probe evidence are in place; the fixture path was repeated from fresh state in a clean export and fresh local UI database. A timed <3 min demo video recording and live provider writes remain pending account connections/authorization; no Playwright suite was committed (browser checks used the OpenCode browser and headless Chromium metrics).

## Scope cuts

If behind, cut animations, extra filters, model-generated repair prose, hosted deployment and provider-specific setup automation. Keep signed receipt, a meaningful AI decision, two service outcomes, visible approval, safe recovery, export and sponsor evidence. If forced into a shorter build, use a single page, preconfigured aliases and one validated formatting fix. Preserve honest reporting of every omitted acceptance criterion.
