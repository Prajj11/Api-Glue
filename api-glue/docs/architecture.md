# Architecture and technology choices

## Runtime model

Use a single repository, one operator and two Python processes sharing a local SQLite file. The HTTP server handles the interface and signed ingress. A worker claims durable jobs, evaluates the approved workflow and performs external calls. The exported application packages the same core and adapters. A process restart must preserve which external effects are already verified.

```mermaid
flowchart TD
    UI[React operator console] --> API[FastAPI control routes]
    API --> P[Planner and schema validator]
    P --> D[Produck discovery adapter]
    P --> DB[(SQLite)]
    GH[GitHub issues webhook] --> V[Verify signature and event type]
    V --> DB
    DB --> W[Single worker]
    W --> C[Issue classifier and policy checks]
    C --> T[Execution adapter]
    T --> L[Linear create and verify]
    L --> R[Persist issue ID and URL]
    R --> S[Discord send and verify]
    S --> DB
    API --> E[Export approved plan and runtime]
```

## Detailed stack

These are proposed targets for an empty repository. Inspect installed versions, select compatible maintained releases, lock the resolved dependencies and document deviations.

| Layer | Choice | Purpose |
| --- | --- | --- |
| Developer environment | Linux, Git, Python 3.12, uv, Node.js 22.12+ or compatible LTS, npm | Isolated Python environment and repeatable frontend builds. Keep uv.lock and package-lock.json. |
| API | FastAPI, Uvicorn, Pydantic v2, pydantic-settings | Typed control routes and webhook ingestion. Environment config validated per mode. |
| Storage | Python sqlite3, WAL, foreign keys, busy timeout, versioned SQL migrations | Atomic receipt, unique keys and a small persistent queue with inspectable state. |
| Worker | Dedicated Python process, short SQLite transactions, UTC timestamps, injectable clock | Claim one step at a time, persist attempts, retry after due time and resume after restart. |
| HTTP | HTTPX with explicit connect/read/write/pool timeouts | Provider requests, connection reuse and sanitized error mapping. Disable automatic retries on writes. |
| Produck | Actual installed MCP server or supported agent workflow tools, discovered at startup | Record tool schemas, permissions and invocation evidence. Add an MCP client library only if the installed transport needs it. |
| Model | Provider adapter, e.g. Anthropic Python SDK with user-supplied API key and configured model ID | Convert prompts to constrained plans, classify real impact and propose bounded fixes. Validate model responses with Pydantic. Claude Code login and application API billing are separate assumptions to verify. |
| UI | React, TypeScript strict mode, Vite, React Router, TanStack Query, CSS Modules, Lucide icons | Forms, signed-in operator actions, polling and a compact timeline. Local state for unsaved drafts. |
| Code export | Python importlib.resources, zipfile, JSON, pathlib | Copy a curated runtime and validated plan into a reproducible ZIP. Avoid interpolating model text as executable code. |
| Testing | pytest, pytest-asyncio if needed, respx or HTTPX MockTransport, temporary databases, Playwright | Exercise provider failures, restarts, transport parity and browser flows. |
| Quality | Ruff, mypy for core types, ESLint, TypeScript compiler | Validate changes locally before each milestone. |
| Hosting | Local operator UI, optional controlled HTTPS ingress for a dedicated GitHub test repository | Tunnel only the webhook route after authorization. A separate listener or reverse proxy keeps control routes private. |

## Repository layout to implement

```text
api-glue/
  CLAUDE.md
  CLAUDE_CODE_PROMPT.md
  docs/                    eight planning documents
  pyproject.toml
  uv.lock
  .env.example
  src/api_glue/
    api/                   control routes, authentication, webhook receiver
    core/                  plan, classifier contracts, policy, workflow engine
    providers/             Produck, Linear, Discord, GitHub, fixture adapters
    storage/               transactions and versioned migrations
    worker.py              polling and lease management
    exporter/              package manifest and portable runner
  web/                     React console and frontend lockfile
  tests/                   signed fixtures, engine, adapters, export and browser tests
  README.md
```

## Storage contract

Use UUIDs internally, provider IDs as strings and timestamps in UTC. Store only the minimum fields needed to resume. Use parameterized SQL. Each connection must enable foreign keys.

| Table | Essential fields and constraints |
| --- | --- |
| integrations | id, name, active_version_id, enabled, created_at. One approved active version per integration. |
| workflow_versions | id, integration_id, version, plan_json, plan_hash, approved_at, approval_scope. Unique integration/version. Freeze approved contents. |
| webhook_events | id, provider, delivery_id, repository_id, action, issue_id, payload_digest, normalized_json, received_at. Unique provider/delivery_id. |
| execution_runs | id, event_id, integration_id, version_id, mode, state, decision_json, lease_until, next_attempt_at. Unique event/integration for live processing. Dry runs use fresh synthetic event IDs. |
| execution_steps | id, run_id, step_key, effect_key, state, attempts, next_attempt_at, receipt_json, last_error_code. Unique run/step and unique live effect key. |
| repair_attempts | id, step_id, proposed_patch, approved_by, before_hash, after_hash, outcome, created_at. Preserve the approved plan and record any per-run override separately. |
| generated_artifacts | id, version_id, manifest_hash, runtime_version, created_at, test_status. Rebuild from safe inputs. |
| audit_log | id, run_id, step_id, event_type, transport, safe_metadata_json, created_at. Append sanitized events with correlation IDs. |

Use an effect key derived from integration, repository ID, issue ID, opened action, operation and destination alias. A second delivery ID describing the same business action must reuse the existing effect or link to the original run. Skip duplicate creation even across plan versions. Keep fixture and live namespaces separate.

## Process and deployment boundaries

1. Expose only the exact ingress path for GitHub. Serve control API and UI on loopback with operator authentication. Route the Vite development proxy only to the private API.
2. Commit the receipt and its run together before acknowledging the sender. No model or outbound API call runs inside that request.
3. Claim work using a short transaction and a lease. Persist intent before a write. Persist provider receipt immediately on success, then verify by reading it. A crash during an unconfirmed write moves it to reconciliation.
4. A browser polls the run detail while active. The database remains the source of truth if the tab closes.
5. Native export uses independent provider credentials. A hosted process must keep running to receive new events. Avoid activating the console and exported receiver on the same real repository simultaneously.

## Trade-offs

SQLite and a single worker fit a local demo. They do not supply distributed coordination or a cross-provider transaction. Some providers cannot reconcile a lost receipt automatically. The design favors an explicit unresolved state over an unsafe second side effect. A hosted multi-user version would need isolated credentials, durable hosted storage and tenant-specific access controls.
