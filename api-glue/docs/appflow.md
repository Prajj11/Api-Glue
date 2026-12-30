# User and execution flows

## 1. First launch

1. Start in fixture mode. Keep the fixture database separate. Show the current workspace and whether a live model is available.
2. Open Connections. Probe Produck discovery, GitHub repository identity, Linear team access and the configured Discord webhook where allowed. A probe has no downstream write side effects.
3. Report each capability with its actual transport. If permissions are missing, show exactly which live action is unavailable. Keep local testing usable.
4. Return to Builder. Enter a prompt, inspect the plan and run a dry test. Allow activation only after the required connections and plan checks pass for the selected mode.

## 2. Build and approve

A developer enters “Create a Linear task when a GitHub issue reports irreversible data loss. Post the task link in #bugs.” The planner resolves aliases from configured options. An unknown alias requires a selection. Unsupported connectors produce a capability error.

Run a preview with “Saving removes every line permanently.” The resulting card shows the evidence, destination, allowed fields and projected writes. No task or message is created. Approval records the version hash and authorized workspace. Changing the criteria creates a new draft. Active runs keep their original version.

## 3. Receive an event

```mermaid
flowchart TD
 A[Signed GitHub delivery] --> B{Valid and allowed?}
 B -->|No| C[Reject or ignore with safe reason]
 B -->|Yes| D{Delivery or business key already seen?}
 D -->|Yes| E[Acknowledge and reference prior run]
 D -->|No| F[Persist event and run then acknowledge]
 F --> G{Impact decision}
 G -->|Clear match| H[Execute Linear step]
 G -->|No match| I[Skipped]
 G -->|Ambiguous| J[Operator review]
 J -->|Approve| H
 J -->|Dismiss| I
 H --> K[Read and verify Linear task]
 K --> L[Post verified link to Discord]
 L --> M[Read and verify Discord message]
 M --> N[Completed]
```

The happy path uses a valid GitHub event for a configured repository. Read and verify the Linear issue before using its returned URL. If GitHub enrichment is required, get the source issue by repository and number and pause when stale or closed. Restrict the GitHub trigger to opening an issue. Ignore close, comment and label events.

## 4. Recover a failure

| Situation | Exact flow |
| --- | --- |
| Discord rejects content before creating a message | Save the known rejection. Preserve the Linear receipt. Show the proposed formatting correction. On approval, resume Discord only and verify the returned message. |
| Worker exits after persisting the Linear receipt | After restart, read the recorded ID and continue verification. Never create another task. |
| Worker exits after dispatch with no saved receipt | Expired lease enters reconciliation. Search using the stable source marker if supported. Link only a verified unique match. Otherwise require operator evidence. |
| Discord timeout with known message ID | Retrieve the existing message using that ID and webhook identity. Compare the intended Linear URL, channel and marker. If they match, mark verified without another POST. |
| Discord timeout with no ID | Display “Outcome unknown”. An incoming webhook alone may be unable to search channel history. Operator supplies a candidate message ID from the test channel. Verify it before continuing. No automatic resend. |
| Invalid credentials | Pause the affected step. Reconnect and verify the account and destination. Only resume after authorization is restored. |
| Same delivery arrives twice | Respond successfully to the duplicate using the existing record. Verify external counts have not increased. |
| User disables a workflow | Stop new processing. Hold pending work until explicit resume. Preserve verified receipts and history. |

## 5. Export and restart

Download the selected workflow version as a Python ZIP. Show included files, setup commands, required aliases and verification status. Use a fresh directory to run the fixture scenario. To connect a live exported copy, configure fresh local credentials, an HTTPS receiver and a separate test route. Explain that an exported app has its own execution database. Do not operate both receivers against the same business workflow without shared deduplication.

## 6. Ninety-second demo

| Time | On-screen action | Narration |
| --- | --- | --- |
| 0–12 s | Enter the initial prompt and show the generated plan | “Our maintainers copy serious GitHub reports into Linear, then tell Discord. A failed notification can make someone repeat the whole job.” |
| 12–25 s | Show discovery evidence and dry-run the feature request | “The word outage appears here, but the user is requesting a history tab. The preview skips it.” |
| 25–40 s | Activate the scoped test workflow and open the prepared issue | “This user says saved lines disappeared permanently. The system can act even without a severity label.” |
| 40–55 s | Open the verified Linear record. Show the pre-armed, labeled Discord test rejection | “The task exists. I am simulating a rejected Discord payload.” |
| 55–72 s | Review the formatting correction, resume only Discord and open the message | “The notification now points to the original task.” |
| 72–82 s | Redeliver the same signed test event or use the labeled duplicate fixture | “The same delivery was seen twice. The verified task and message IDs stay the same.” |
| 82–90 s | Show the exported project passing its clean-directory fixture test | “The team gets a runnable Python project, its tests and evidence of which services were verified.” |

Arm the one-shot demo fault before starting the event, or pause at a test-only barrier before Discord dispatch. Never depend on clicking faster than a background worker. If live services are slow, disclose the use of a recorded run and show its real receipts separately.
