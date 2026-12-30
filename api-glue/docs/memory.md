# Project memory

## Current handoff

**Stage** — T0 complete. Documentation preflight done, all eight files reconciled. Produck discovery executed; 8 connected tools found across GitHub, Linear, Discord (all require connect_first). GitHub signature validation and webhook handling must be implemented locally. Repository initialized with git.

**Next action** — Start T1 in [tasks](tasks.md). Create local project layout, lockfiles, environment example, ignore rules, health endpoint, fixture workspace and test runner. Implement typed plans, issue facts, operation receipts, effect keys and migrations.

**User objective** — One developer, 48 hours, small API budget. Build API-Glue with webhook recovery for Claude Code. Prioritize a working product, necessary multi-service operations and safe authentication and retries. The exact event-specific runtime requirements still need confirmation.

## Decisions in this starting pack

| ID | Choice | Rationale | Revisit if |
| --- | --- | --- | --- |
| D1 | One issue-opened event, Linear task, Discord message | Simple dependency chain with a visible partial failure | Required tools are unavailable or the brief changes |
| D2 | Python export, shared runtime, typed editable plans | Portable code without evaluating arbitrary model output | A second runtime is explicitly requested |
| D3 | SQLite and one worker | Restartable state for one demo operator | Multiple operators or distributed deployment become required |
| D4 | Model interprets impact. Code enforces authorization and delivery | Easier to test ambiguous inputs and contain mistakes | New policy has verified test cases |
| D5 | An unknown write outcome pauses | Replaying blindly can create duplicates | Provider proves safe idempotent replay for that operation |
| D6 | Offline fixtures and visibly separate live adapters | Development can proceed without exposing accounts | Live evidence has been collected, with fixtures retained for regression |

## Capability evidence

Provider documentation indicates possible operations. Installed MCP exposure, identity, authorization, paid access and live success remain unverified. Update rows independently.

| Operation | Transport observed | Status | Sanitized evidence |
| --- | --- | --- | --- |
| Produck workflow search and load | MCP | Unchecked | — |
| Produck connected-tool search and execution | MCP | Discovered | Found tools: GITHUB_GET_AN_ISSUE, GITHUB_SEARCH_ISSUES, GITHUB_LIST_ISSUE_COMMENTS, LINEAR_CREATE_LINEAR_ISSUE, LINEAR_LIST_LINEAR_TEAMS, LINEAR_LIST_LINEAR_STATES, DISCORDBOT_EXECUTE_WEBHOOK, DISCORDBOT_CREATE_WEBHOOK; all require connect_first |
| GitHub signed ingress and issue read | MCP (read) | Unchecked | GITHUB_GET_AN_ISSUE available; signature validation must be implemented locally |
| Linear team and issue reads | MCP | Unchecked | LINEAR_LIST_LINEAR_TEAMS, LINEAR_LIST_LINEAR_STATES available |
| Linear create | MCP | Unchecked | LINEAR_CREATE_LINEAR_ISSUE available |
| Discord send and message read | MCP | Unchecked | DISCORDBOT_EXECUTE_WEBHOOK with wait=true available |
| Live model prompt and classification | Unknown | Unchecked | — |
| Standalone fixture export | Local target | Unbuilt | — |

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

## Open questions to resolve from the environment

- Which tools are visible only to the authoring agent? Which are callable by a standalone process?
- Which test repository, team and Discord destination were explicitly authorized?
- What rate limits and access restrictions apply to these accounts? What is the remaining application model budget?
- What happened during the most recent dry run, live execution, restart test and clean-directory export?

## Resume rule

Read current facts before relying on old notes. If the working tree disagrees with this document, reconcile using tests, provider receipts and version control. Never turn a planned action into a completed action solely from a prior note.
