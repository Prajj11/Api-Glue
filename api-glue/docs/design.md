# Operator console design

## Main visual goal

A maintainer should be able to answer three questions in seconds. What just happened? Which external records exist? What will clicking the next action do?

Design a compact developer console with a light neutral canvas, clear typography, fine borders and one strong blue action color. Use accessible text labels alongside icons. Reserve color for state and primary actions. Skip a marketing homepage. Open directly to the builder or to the last active run.

## Visual system

| Token | Value |
| --- | --- |
| Background / panels | #F6F8FB / #FFFFFF |
| Text / secondary | #142033 / #475569 |
| Primary / danger | #1849B6 / #B42318 |
| Success / attention | #067647 / #92400E |
| Type | System sans, 16px body, 14px controls, 24px page heading, 13px monospace receipts |
| Spacing | 4px base, 16px in panels, 24px between sections, 8px corners |
| Accessibility | Visible keyboard focus, contrast checks, explicit labels, 44px interactive targets, reduced-motion support |

At 1280px use a narrow left navigation and a two-column workspace. Below 900px stack the sections in workflow order. At 390px wrap long IDs, collapse code details and keep the primary action visible without covering text. Test at all three widths.

## Screen 1 — Connections

Show GitHub, Linear, Discord, model and Produck capabilities. Each row includes account alias, requested permission, transport, last checked time, status and a safe check action. Never render a full URL containing credentials. A setup drawer shows environment variable names, expected scope and how to reconnect.

Distinguish disconnected, configured, probe passed, permission missing, unsupported and fixture only. Show “Read verified, write untested” when appropriate. An operator can always switch to the isolated fixture workspace.

## Screen 2 — Builder

```text
API-Glue      Builder   Runs   Connections              Fixture mode

Describe the integration                    Workflow preview
[When an issue reports lost work ...]         GitHub / issue opened
[Generate plan]                              Evaluate impact
                                             Linear / create issue
Criteria                                     Discord / post task link
[x] Saved records lost
[x] Complete outage                          Evidence and expected writes
[ ] Other impact                             Engineering · #bugs

[Run dry test]  [Review activation]          [Download Python project]
```

- Render the generated plan as a readable sequence. Show trigger, criteria, team, channel and fields that leave the repository. Include a collapsible JSON view.
- For unsupported aliases, show the allowed choices inline. Preserve the prompt on error. An edit invalidates previous preview and approval.
- Preview with a synthetic or sanitized issue. Show the evidence phrase and the proposed task and Discord message with an explicit placeholder for a future Linear link.
- An activation dialog lists the exact side effects, selected mode and version. Cancel returns to the unmodified draft. Disable export until the plan passes validation and a dry test. Include the actual verification level in the export.

## Screen 3 — Runs and recovery

List runs by most recent update, with source issue, time, verdict, state and pending action. Selecting a run opens a timeline. Show each step's attempt count, transport, duration, safe error code, timestamp and verified record link or receipt. Keep redacted technical details collapsible.

| State | Example copy | Primary action |
| --- | --- | --- |
| Review | “The report mentions lost work, but says the draft came back.” | Review evidence |
| Partial failure | “Linear ENG-42 exists. Discord rejected the message.” | Review message fix |
| Safe retry due | “Discord asked us to wait. Your task is saved.” | View next attempt |
| Unknown outcome | “Discord may have posted the message. Check the channel first.” | Reconcile |
| Auth blocked | “Linear denied access to Engineering.” | Recheck connection |
| Completed | “Task and notification verified.” | Open task |
| Skipped | “The report describes a feature request.” | Inspect decision |

When a task already exists, use the button label “Resume Discord only”. The repair drawer compares the old and new payload fields, identifies the approved channel and explains which operations are skipped. If a verified record ID is unavailable, keep resend disabled and explain why.

## Interface acceptance

Every enabled button must perform its advertised operation. Avoid placeholder charts, fabricated activity and permanent success badges. Include loading, empty, denied, timeout and retry states. Announce state changes via a polite live region. Ensure dialog focus returns to the invoking control and the whole demonstration works with a keyboard.
