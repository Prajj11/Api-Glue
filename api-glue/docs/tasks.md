# Delivery checklist

One developer, 48 elapsed hours. These are planning windows with time for breaks and contingency. Complete the first working flow early. Each box requires the listed evidence. Record partial or blocked results in [memory](memory.md). All implementation tasks start open.

## T0 · Before implementation · 0–1 h ✓

- [x] Read all eight planning files and reconcile the workflow, state names, UI and permissions. Check local project instructions, tools and user edits. Record the result before writing source code.
- [x] Inspect actual Produck tools available in Claude Code and in the runtime. Search for GitHub issue retrieval, Linear issue creation and retrieval, Discord webhook execution and retrieval. Save only sanitized schema and permission evidence.
- [x] Determine whether a direct adapter is allowed by the event brief. Record missing credentials, actual runtime transports and any mandatory sponsor gap. Confirm the project time limit.
- [x] Identify dedicated test destinations and authorization boundaries. No live writes in discovery.

**Exit check** — A capability matrix distinguishes verified reads, available schemas, blocked calls and untested writes. Continue local work even if external access is blocked.

*Completed: 2026-12-30. Produck discovery found 8 connected tools (GitHub: 3, Linear: 3, Discord: 2) all requiring connect_first. GitHub signature validation must be local. Capability matrix recorded in [memory](memory.md).*

## T1 · Foundation · 1–5 h · depends on T0 review

- [ ] Create local project layout, lockfiles, environment example, ignore rules, health endpoint, fixture workspace and test runner.
- [ ] Implement typed plans, issue facts, operation receipts, effect keys and migrations. Begin with the single supported workflow.
- [ ] Verify that starting twice preserves existing database state. Confirm no secrets are printed or tracked.

**Exit check** — A clean checkout can initialize a temporary database and pass a schema validation test.

## T2 · Event receipt and durable execution · 5–11 h · depends on T1

- [ ] Verify signatures and repository allowlist. Cover ping, irrelevant action, malformed payload and duplicate event.
- [ ] Atomically record event and run. Add claim, lease recovery, per-step intent and receipts. Keep network calls outside transactions.
- [ ] Run the complete qualifying fixture through Linear and Discord adapters. Add an ambiguous case and a skipped case.
- [ ] Confirm no second external effect on concurrent duplicate delivery.

**Exit check** — Repeat one event, restart the worker and show the same two verified fixture record IDs.

## T3 · Prompt and routing · 11–15 h · depends on T1

- [ ] Build the natural-language planner with a strict result schema. Add deterministic fixture responses and a clearly labeled model adapter.
- [ ] Evaluate two different rule prompts and the three cases in the PRD. Add ambiguous language and malicious instructions as regression fixtures.
- [ ] Implement dry run, scoped approval, immutable plan versions and source evidence display.

**Exit check** — Changing the criteria changes the result for a relevant issue. Dry runs trigger zero provider writes.

## T4 · Provider adapters · 15–22 h · depends on T2 and T3

- [ ] Add Produck discovery and execution where available. Keep honest evidence for every operation. Test missing integration behavior.
- [ ] Add restricted direct providers for portability. Validate test repository, team and webhook identity. Reject an erroneous GraphQL 200.
- [ ] After authorization, receive one real signed GitHub issue and create and read back one Linear task. Post its URL to the test channel and read back the message.
- [ ] Record results by transport and redact credentials, payload text and full webhook paths.

**Exit check** — Show actual matching provider IDs or record precisely which operation remains blocked.

## T5 · Recovery · 22–28 h · depends on T2 and provider contracts

- [ ] Add a deterministic pre-dispatch rejection in test mode, one bounded formatting repair and an audit record.
- [ ] Resume only the failed operation after restart. Verify no second Linear call to create.
- [ ] Test lost responses with and without IDs. Verify no repeat POST while uncertain.
- [ ] Add bounded backoff, auth-blocked state, rate-limit handling and a visible exhausted-retry condition.

**Exit check** — Run the failure matrix including two concurrent resume attempts. Count actual write invocations.

## T6 · Operator console · 28–34 h · depends on T3 and T5

- [ ] Build connection checks, prompt builder, preview, activation and run timeline. Surface workspace mode and actual transport.
- [ ] Add recovery and reconciliation views. Verify read-only access to prior receipts while disconnected.
- [ ] Test empty, error, loading and keyboard states. Check layout at 390, 900 and 1280 pixels.

**Exit check** — A user can complete the fixture demo from the UI without database edits.

## T7 · Export · 34–39 h · depends on T4 and T5

- [ ] Bundle approved plan, runtime, configuration examples, locked dependencies, local fixtures, tests and README.
- [ ] Scan paths and archive contents for credentials, unsafe paths, local data, absolute project references and unneeded dependencies.
- [ ] Run the extracted package in a clean directory with network disabled for the fixture test. Confirm independent imports.

**Exit check** — Report the exact command and exit status. Classify offline and live success separately.

## T8 · Buffer and demonstration · 39–48 h · depends on T6 and T7

- [ ] Fix remaining defects, take breaks and repeat the critical path from fresh state.
- [ ] Run the complete test suite, type checks, production frontend build and browser tests. Save only sanitized evidence.
- [ ] Write README setup, troubleshooting, reset instructions and limitations. Record a timed rehearsal using [the script](appflow.md).
- [ ] Update memory and report real vs simulated operations, Produck trace, test counts, export status and known limitations.

## Scope cuts

If behind, cut animations, extra filters, model-generated repair prose, hosted deployment and provider-specific setup automation. Keep signed receipt, a meaningful AI decision, two service outcomes, visible approval, safe recovery, export and sponsor evidence. If forced into a shorter build, use a single page, preconfigured aliases and one validated formatting fix. Preserve honest reporting of every omitted acceptance criterion.
