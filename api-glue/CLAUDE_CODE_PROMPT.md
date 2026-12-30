# Build API-Glue in Claude Code

Implement a working solo hackathon MVP in the current repository. A developer describes an event-driven integration, reviews its rules, tests it, enables it and downloads the tested Python project. The demonstration must recover one failed destination while preserving the successful earlier write. Aim for 48 elapsed hours with a small model budget. If an event-specific time limit is supplied, use it and cut optional work first.

<product>
The first user maintains a GitHub project. They want newly opened issues describing serious user impact to become Linear tasks. The Discord team should receive a concise notification containing the verified Linear link. The developer needs to inspect past deliveries and resume interrupted runs without guessing what already happened.

Use this initial prompt in the interface:
“When someone opens a GitHub issue describing data loss or a complete outage, create a Linear issue for the Engineering team and post its link in the bugs channel on Discord. Send ambiguous reports to me for review.”

Accept variations within the supported trigger, severity criteria, title template and configured destination aliases. Demonstrate a second prompt that changes the criteria and produces a different valid workflow. For unsupported requests show the exact limitation. Never replace missing services silently.
</product>

<phase_zero>
Before writing application code, installing packages or scaffolding, inspect the repository, local instructions and available tooling. Read CLAUDE.md and all eight files under docs. Preserve existing user work.

If any planning file is missing, write the missing file first using the scope here and the existing contracts. Reconcile contradictions across all eight. Verify that each file exists, has substantive content and agrees on the demo, scope, states, approval boundaries and test plan. Do not overwrite completed work or reset existing task status.

- prd.md defines users, scope, success conditions and exclusions.
- architecture.md defines stack, data flow, schema, trust boundaries and deployment.
- rules.md governs model permissions, external effects, code execution and tests.
- design.md defines the actual UI, states, errors and responsive behavior.
- tasks.md sequences work by dependency with acceptance checks and time limits.
- memory.md stores decisions, known gaps, environment facts and resume instructions.
- appflow.md covers onboarding, preview, approval, event delivery, recovery and export.
- implementation.md defines endpoints, typed contracts, adapters, setup and test cases.

Report the documentation check briefly, then proceed directly into implementation unless the user has requested a planning-only run.
</phase_zero>

<capability_check>
In the first hour inspect the actual Produck MCP tools available in this Claude Code session. Confirm which tools the application itself can use at runtime. Search using real tool schemas. Try safe reads only with authorized test accounts. Capture sanitized evidence of discovery, authentication, permissions, operation schema and returned fields. Separately verify whether Produck supports runtime execution for each operation and whether it issues a trace. Never invent tool names, SDK methods, endpoints or credentials.

Prefer Produck discovery and execution for supported operations. Where only workflow search and load are available, document exactly what Produck did. Isolate native provider adapters behind the same interface for development and standalone export. Display the actual transport per step. If sponsor execution is mandatory and unavailable, explicitly flag the judging gap. Keep building the runnable fixture path and other independent work. Do not describe native calls as Produck calls.
</capability_check>

<implementation>
For a new repository use Python 3.12, FastAPI, Pydantic v2, HTTPX, SQLite and a single durable worker. Use React with TypeScript and Vite for the interface. Resolve compatible package releases and lock them. Follow docs/architecture.md for detailed choices. Prefer the repository's existing compatible toolchain if present.

1. Implement the smallest event-to-result path with signed synthetic deliveries, SQLite and fake provider adapters. Include one valid event, one duplicate and one rejected signature. Build the core engine before UI polish.
2. Add a constrained natural-language planner and classifier. Let a model propose typed mappings and interpret impact. Validate supported fields, aliases, source evidence and policy in code. Require human review for ambiguity. Keep model output away from arbitrary execution.
3. Implement a real GitHub issue trigger, a Linear create-and-read step and a Discord send-and-read step. Use dedicated test resources. Preview external writes, obtain authorization and keep each write scoped to the approved plan version. Where possible capture sanitized operation receipts.
4. Make every step resumable. Simulate a known rejection before Discord sends. Restart the worker, repair only that step and verify that the Linear ID remains unchanged. Separately demonstrate an ambiguous lost response. With no trustworthy receipt, pause for reconciliation. Never promise universal exactly-once delivery.
5. Build the connection check, workflow builder and run detail views. A user must see what failed, what already succeeded and the exact consequence of the next button.
6. Export a deterministic Python project using the validated plan and shared runtime. Include setup instructions, locked dependencies, safe environment placeholders, fixtures and automated tests. Unzip into a clean temporary directory and run offline without the original project on the import path. Keep live-provider verification separate.
7. Run the test matrix. Add setup instructions, a short recorded-evidence checklist, a 90-second demonstration script and a concise account of what Produck contributed. Keep going through verification and repair of defects you find.
</implementation>

<permissions>
Work inside this repository and disposable test directories. Use fixtures by default. Keep secrets in local environment variables. Never request pasted secrets in chat. Ask for authorization before creating external resources, posting real messages, publishing code or exposing a local endpoint. Never alter production data, push changes, deploy or start paid services without permission. A missing credential blocks only the corresponding live step. Respect checks and permissions already granted for identified test resources. Keep production and test modes separate.
</permissions>

<completion>
Show a compact summary of changed files, setup commands, checks with actual outcomes and unresolved blockers. Include an operation-by-operation list of what ran through Produck, direct provider APIs and fixtures. State whether the exported code ran independently. Provide one actionable next step for each remaining live authorization gap. Do not mark incomplete tests as successful. Update docs/tasks.md and docs/memory.md before ending.
</completion>
