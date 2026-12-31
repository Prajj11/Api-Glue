# Tasks & Schedule — API-Glue

Target budget: 48 elapsed hours (solo hackathon MVP).

| ID | Task | Dependency | Acceptance Check | Status |
|---|---|---|---|---|
| T0 | Phase Zero docs & Produck capability check | None | All 8 `docs/*.md` exist & agree; Produck MCP status recorded | `done` |
| T1 | Backend scaffold & locked `requirements.txt` | T0 | FastAPI app boots; `pip` packages locked | `done` |
| T2 | SQLite schema, webhook HMAC security, deduplication | T1 | Valid signed, duplicate, and invalid signature tests pass | `done` |
| T3 | ProviderAdapter interface + Fixture & Live HTTP adapters | T1 | `create_linear_issue` + read-back & `post_discord_message` + read-back work | `done` |
| T4 | Durable engine: step resume & lost-response reconciliation | T2, T3 | Step 2 failure -> resume preserves Linear ID; timeout -> `needs_reconciliation` | `done` |
| T5 | Constrained NL planner, classifier & approval versioning | T2 | 2 valid prompts produce distinct plans; unsupported prompt returns limitation; ambiguous -> `needs_review` | `done` |
| T6 | React + TypeScript + Vite UI (Connections, Builder, Run Detail) | T4, T5 | `npm.cmd run build` succeeds; all views wired to backend | `done` |
| T7 | Deterministic Python project exporter & offline test | T4, T5 | Exported `.zip` unzips to clean temp dir and passes tests offline | `done` |
| T8 | Full test matrix, demo script & docs update | T6, T7 | All backend + frontend + export + `test_quack.py` checks pass | `done` |
