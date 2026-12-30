# API-Glue product requirements

## The job

A maintainer receives bug reports in GitHub. Some require urgent engineering attention. The team plans work in Linear and responds to alerts in Discord. Today the maintainer reads reports, copies evidence, posts links and checks two applications after every delivery failure. API-Glue creates a reviewable rule from plain language, runs it on future events and preserves evidence of what happened.

The weekly-use hypothesis is ongoing triage and recovery on active repositories. Demand, measured time savings and willingness to pay remain unverified. Test this with three maintainers who have recent failed or duplicate handoffs. Ask each for a sanitized example and permission to replay it locally. Track whether at least two choose to reuse the workflow for a second example.

## First release

One operator, one configured repository, one GitHub event type (`issues.opened`), one approved Linear team and one Discord text channel. A plan is editable before activation. Each edit creates a new immutable version. The downloadable target is Python. The demo uses synthetic bug reports in a test repository.

| ID | Requirement | Acceptance evidence |
| --- | --- | --- |
| P1 | Convert a prompt into a typed workflow | Two distinct prompts produce visibly different filters. An unknown service produces a useful unsupported-service error. |
| P2 | Discover and validate operations | Show operation, permission, transport and last probe. Record real Produck discovery and execution separately when available. |
| P3 | Route by meaning | An explicit data-loss report qualifies. A feature request containing the word outage does not. Uncertain impact enters review. Each decision cites the source text. |
| P4 | Review and authorize | Display the trigger, criteria, team, channel, exported fields and expected side effects. Dry run creates zero external resources. |
| P5 | Deliver the workflow | A signed issue opens one run. Linear returns a verified task link. Discord receives that link and the app verifies the saved message. |
| P6 | Recover one step | A confirmed Discord rejection leaves Linear intact. After repair and resume there is one Linear task and one Discord message. |
| P7 | Survive interruptions | Repeated deliveries and worker restarts preserve completed steps. An uncertain write with no proof remains blocked until reconciled. |
| P8 | Export a portable project | Unpack the ZIP outside the original repository and run its fixture and tests without sponsor credentials. Clearly state any remaining live dependencies. |
| P9 | Support honest evaluation | Every screenshot and receipt identifies its mode. Distinguish simulated faults, externally verified records and blocked checks. |

## Three example inputs

| Issue wording | Expected result | Why |
| --- | --- | --- |
| “After I save, every invoice line disappears permanently for all staff.” | Qualify | Explicit loss of saved records despite no phrase “data loss”. |
| “Could we add an outage history tab? Everything works today.” | Skip | The user asks for a feature. |
| “The invoice page is blank sometimes. Refresh seems to help.” | Review | Data loss and scope are unclear. |

A proposed second rule routes only complete outages. Replaying the first report as a dry run should now skip it. Run test cases with a controlled classifier, then record separate evaluation results for a live model if available.

## Judging and measurement

- **Working product** — Count completed runs, verified task IDs, verified message IDs and manual interventions. Show the exported Python package working in a fresh folder.
- **Multi-service workflow** — GitHub supplies the source evidence. Linear owns the actionable record. Discord delivers the link to responders. Show actual Produck searches, executions and any uncovered operations.
- **Reliability** — Show duplicate suppression, authentication errors, bounded retries, state after a crash and a refused unsafe resend. Record actual attempts, elapsed time and final status.
- **Budget** — Target a USD 5 model spend cap for development. Set a hard application call limit as a second guard. External billing, tokens, sponsor access and entitlements are unverified. Keep fixture mode network-free.

## Release boundaries

Exclude arbitrary API discovery across the public internet, executing arbitrary submitted Python, payment flows, automatic production deployment, multi-tenant identity, multiple output languages and a drag-and-drop editor. An approval-bound repair can change allowed formatting fields or a validated mapping. It cannot expand permissions or redirect destinations.

A successful demo includes both a real approved test run and the isolated export check. If credentials are unavailable, ship the working offline build with exact gaps. A simulated run demonstrates application behavior only.
