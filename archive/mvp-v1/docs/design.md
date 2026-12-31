# UI & Interaction Design — API-Glue

## 1. Visual Direction
- Clean, high-contrast developer console aesthetic (dark slate/zinc palette, crisp monospace badges for IDs/transports, clear semantic status pills).
- Responsive layout: single-column stacked cards on mobile, 2-column workspace (Builder/Connections + Runs/Detail) on desktop.

## 2. Core Views
1. **Connection Check Panel**:
   - Displays status for **GitHub Trigger**, **Linear**, **Discord**, and **Produck MCP**.
   - Each card shows: Mode (`Fixture` vs `Live Test`), Transport (`fixture` / `native_http` / `produck_mcp`), configured alias (`Engineering`, `#bugs`), and exact reason if live mode is unconfigured.
2. **Workflow Builder**:
   - Pre-populated with the initial prompt:
     *“When someone opens a GitHub issue describing data loss or a complete outage, create a Linear issue for the Engineering team and post its link in the bugs channel on Discord. Send ambiguous reports to me for review.”*
   - Quick-load buttons for:
     - **Demo Prompt 1** (Data loss / Outage -> Engineering + `#bugs`)
     - **Demo Prompt 2** (Security vulnerability / Auth bypass -> Engineering + `#bugs` with `[SECURITY]` prefix)
     - **Unsupported Prompt** (e.g., Jira / Slack -> shows exact limitation banner)
   - **Plan Preview**: Shows parsed trigger, severity keywords/criteria, title template, destination aliases, ambiguity policy, and `plan_version`.
   - **Approval & Enable**: Explicit "Approve & Enable Plan vN" button with clear summary of external write scope.
   - **Synthetic Event Tester**: Buttons to fire:
     - Valid Severe Issue (signed)
     - Ambiguous Issue (signed -> `needs_review`)
     - Duplicate Delivery (replays last `delivery_id` -> `duplicate_ignored`)
     - Invalid Signature (`401`)
     - Simulate Discord Failure (known 403/502 on Step 2 -> `failed_recoverable`)
     - Simulate Lost Response (timeout on Step 2 -> `needs_reconciliation`)
3. **Run List & Run Detail View**:
   - Lists all runs with status badge, GitHub issue title/number, delivery ID, and `plan_version`.
   - **Run Detail** shows:
     - Exact consequence banner before any action button (e.g., *"Resuming will keep Linear issue ENG-101 unchanged and only retry Discord #bugs."*).
     - Step timeline: Step 1 (`create_linear_issue`) and Step 2 (`post_discord_message`), each showing `status`, `transport`, `external_id`, `external_url`, `read_back_verified`, and sanitized receipt JSON.
     - Contextual action buttons:
       - `needs_review`: **Approve & Run** / **Dismiss**
       - `failed_recoverable`: **Repair & Resume Failed Step** (with optional simulated-failure toggle cleared)
       - `needs_reconciliation`: **Mark External Write Confirmed** / **Retry After Manual Check**
4. **Export Project Button**:
   - Downloads `api-glue-export.zip` containing the standalone Python project for the active validated plan.

## 3. Error & Empty States
- Unsupported prompts render a clear warning card explaining the exact missing capability.
- Empty run list shows a prompt to fire a signed synthetic test event.
- API errors display inline banners with HTTP status and detail—never silent failures.
