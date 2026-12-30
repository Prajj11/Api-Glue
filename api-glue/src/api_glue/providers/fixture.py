"""Deterministic offline provider adapters persisted in SQLite."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from api_glue.core.models import Operation, ProviderReceipt, Transport
from api_glue.providers.base import (
    AmbiguousOutcome,
    AuthBlocked,
    DiscordAdapter,
    GitHubAdapter,
    KnownRejection,
    LinearAdapter,
    RateLimited,
    VerificationFailed,
)
from api_glue.storage.db import reader, transaction, utc_now


def _record_call(
    db_path: Path | str,
    *,
    provider: str,
    operation: str,
    run_id: str,
    step_id: str,
    outcome: str,
) -> None:
    with transaction(db_path) as conn:
        conn.execute(
            "INSERT INTO fixture_calls(provider, operation, run_id, step_id, outcome, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (provider, operation, run_id, step_id, outcome, utc_now()),
        )


def _record_create(
    db_path: Path | str,
    *,
    provider: str,
    kind: str,
    record_id: str,
    marker: str,
    payload: dict[str, Any],
    url: str,
) -> None:
    with transaction(db_path) as conn:
        conn.execute(
            "INSERT INTO fixture_records(id, provider, kind, marker, payload_json, url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (record_id, provider, kind, marker, json.dumps(payload, sort_keys=True), url, utc_now()),
        )


def fixture_call_count(
    db_path: Path | str,
    *,
    provider: str | None = None,
    operation: str | None = None,
    outcome: str | None = None,
) -> int:
    """Count fixture provider invocations for tests and UI evidence."""
    clauses: list[str] = []
    params: list[Any] = []
    if provider is not None:
        clauses.append("provider = ?")
        params.append(provider)
    if operation is not None:
        clauses.append("operation = ?")
        params.append(operation)
    if outcome is not None:
        clauses.append("outcome = ?")
        params.append(outcome)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with reader(db_path) as conn:
        row = conn.execute(f"SELECT COUNT(*) AS count FROM fixture_calls{where}", params).fetchone()
        return int(row["count"])


def fixture_records(db_path: Path | str, *, provider: str | None = None, marker: str | None = None) -> list[dict[str, Any]]:
    """Return sanitized fixture records, optionally filtered by provider and marker."""
    clauses: list[str] = []
    params: list[Any] = []
    if provider is not None:
        clauses.append("provider = ?")
        params.append(provider)
    if marker is not None:
        clauses.append("marker = ?")
        params.append(marker)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with reader(db_path) as conn:
        rows = conn.execute(f"SELECT * FROM fixture_records{where} ORDER BY created_at, id", params).fetchall()
    results: list[dict[str, Any]] = []
    for row in rows:
        results.append(
            {
                "id": row["id"],
                "provider": row["provider"],
                "kind": row["kind"],
                "marker": row["marker"],
                "url": row["url"],
                "payload": json.loads(row["payload_json"]),
                "created_at": row["created_at"],
            }
        )
    return results


class FixtureLinearAdapter(LinearAdapter):
    """In-DB fixture Linear adapter with create and read-back verification."""

    transport = Transport.FIXTURE

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = db_path

    def create_issue(
        self,
        *,
        effect_key: str,
        team_alias: str,
        title: str,
        description: str,
        marker: str,
        run_id: str,
        step_id: str,
    ) -> ProviderReceipt:
        with transaction(self.db_path) as conn:
            count = int(conn.execute("SELECT COUNT(*) AS count FROM fixture_records WHERE provider='linear'").fetchone()["count"])
            number = count + 101
            provider_id = f"ENG-{number}"
            internal_id = f"fixture-linear-{number}"
            url = f"https://linear.app/fixture/issue/{provider_id}"
            payload = {
                "id": internal_id,
                "identifier": provider_id,
                "title": title,
                "description": description,
                "marker": marker,
                "team_alias": team_alias,
                "team_name": "Engineering" if team_alias == "engineering" else team_alias,
                "url": url,
                "effect_key": effect_key,
            }
            conn.execute(
                "INSERT INTO fixture_records(id, provider, kind, marker, payload_json, url, created_at) "
                "VALUES (?, 'linear', 'issue', ?, ?, ?, ?)",
                (provider_id, marker, json.dumps(payload, sort_keys=True), url, utc_now()),
            )
            conn.execute(
                "INSERT INTO fixture_calls(provider, operation, run_id, step_id, outcome, created_at) "
                "VALUES ('linear', 'linear_create', ?, ?, 'created', ?)",
                (run_id, step_id, utc_now()),
            )
        return ProviderReceipt(
            operation=Operation.LINEAR_CREATE,
            transport=Transport.FIXTURE,
            provider_id=provider_id,
            provider_url=url,
            raw_response={
                "id": internal_id,
                "identifier": provider_id,
                "identifier_display": provider_id,
                "title": title,
                "team_alias": team_alias,
                "marker": marker,
                "url": url,
            },
            verified_at=datetime.now(UTC),
        )

    def get_issue(
        self,
        provider_id: str,
        *,
        expected_marker: str,
        expected_team_alias: str,
        expected_title: str | None = None,
    ) -> ProviderReceipt:
        with reader(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM fixture_records WHERE provider='linear' AND id = ?",
                (provider_id,),
            ).fetchone()
        if row is None:
            raise VerificationFailed("Linear issue was not found in the fixture store", code="linear_not_found")
        payload = json.loads(row["payload_json"])
        if payload.get("marker") != expected_marker:
            raise VerificationFailed("Linear issue marker does not match the approved source marker")
        if payload.get("team_alias") != expected_team_alias:
            raise VerificationFailed("Linear issue team does not match the approved team alias")
        if expected_title is not None and payload.get("title") != expected_title:
            raise VerificationFailed("Linear issue title does not match the approved title")
        return ProviderReceipt(
            operation=Operation.LINEAR_CREATE,
            transport=Transport.FIXTURE,
            provider_id=provider_id,
            provider_url=row["url"],
            raw_response={
                "id": payload.get("id"),
                "identifier": provider_id,
                "title": payload.get("title"),
                "team_alias": payload.get("team_alias"),
                "team_name": payload.get("team_name"),
                "marker": payload.get("marker"),
                "url": row["url"],
                "read_back_verified": True,
            },
            verified_at=datetime.now(UTC),
        )


class FixtureDiscordAdapter(DiscordAdapter):
    """In-DB fixture Discord adapter with labeled test faults and read-back verification."""

    transport = Transport.FIXTURE

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = db_path

    def send_message(
        self,
        *,
        effect_key: str,
        channel_alias: str,
        content: str,
        marker: str,
        task_url: str,
        run_id: str,
        step_id: str,
        fault: str | None = None,
    ) -> ProviderReceipt:
        if fault == "discord_reject":
            _record_call(
                self.db_path,
                provider="discord",
                operation="discord_send",
                run_id=run_id,
                step_id=step_id,
                outcome="rejected",
            )
            raise KnownRejection(
                "Simulated pre-dispatch rejection: Discord content was rejected by the test channel limit",
                code="discord_content_rejected",
            )
        if fault == "discord_auth":
            _record_call(
                self.db_path,
                provider="discord",
                operation="discord_send",
                run_id=run_id,
                step_id=step_id,
                outcome="auth_blocked",
            )
            raise AuthBlocked("Simulated Discord permission denial; reconnect the test channel")
        if fault == "discord_rate_limit":
            _record_call(
                self.db_path,
                provider="discord",
                operation="discord_send",
                run_id=run_id,
                step_id=step_id,
                outcome="rate_limited",
            )
            raise RateLimited(1.0, "Simulated Discord rate limit; retry after 1 second")

        with transaction(self.db_path) as conn:
            count = int(conn.execute("SELECT COUNT(*) AS count FROM fixture_records WHERE provider='discord'").fetchone()["count"])
            number = count + 1
            provider_id = f"msg-fixture-{number}"
            url = f"https://discord.com/channels/fixture/{channel_alias}/{provider_id}"
            payload = {
                "id": provider_id,
                "channel_alias": channel_alias,
                "content": content,
                "marker": marker,
                "task_url": task_url,
                "effect_key": effect_key,
                "url": url,
            }
            conn.execute(
                "INSERT INTO fixture_records(id, provider, kind, marker, payload_json, url, created_at) "
                "VALUES (?, 'discord', 'message', ?, ?, ?, ?)",
                (provider_id, marker, json.dumps(payload, sort_keys=True), url, utc_now()),
            )
            outcome = "lost_reply" if fault == "discord_lost_reply" else "sent"
            conn.execute(
                "INSERT INTO fixture_calls(provider, operation, run_id, step_id, outcome, created_at) "
                "VALUES ('discord', 'discord_send', ?, ?, ?, ?)",
                (run_id, step_id, outcome, utc_now()),
            )
        if fault == "discord_lost_reply":
            raise AmbiguousOutcome(
                "Simulated lost response after the fixture Discord channel committed the message; no message ID was received",
                code="discord_lost_reply",
            )
        return ProviderReceipt(
            operation=Operation.DISCORD_SEND,
            transport=Transport.FIXTURE,
            provider_id=provider_id,
            provider_url=url,
            raw_response={
                "id": provider_id,
                "channel_alias": channel_alias,
                "content": content,
                "marker": marker,
                "task_url": task_url,
                "url": url,
            },
            verified_at=datetime.now(UTC),
        )

    def get_message(
        self,
        provider_id: str,
        *,
        expected_marker: str,
        expected_task_url: str,
        expected_channel_alias: str,
    ) -> ProviderReceipt:
        with reader(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM fixture_records WHERE provider='discord' AND id = ?",
                (provider_id,),
            ).fetchone()
        if row is None:
            raise VerificationFailed("Discord message was not found in the fixture store", code="discord_message_not_found")
        payload = json.loads(row["payload_json"])
        if payload.get("marker") != expected_marker:
            raise VerificationFailed("Discord message marker does not match the expected run marker")
        if payload.get("channel_alias") != expected_channel_alias:
            raise VerificationFailed("Discord message channel does not match the approved channel alias")
        if expected_task_url not in str(payload.get("content", "")):
            raise VerificationFailed("Discord message does not contain the verified Linear link")
        return ProviderReceipt(
            operation=Operation.DISCORD_SEND,
            transport=Transport.FIXTURE,
            provider_id=provider_id,
            provider_url=row["url"],
            raw_response={
                "id": provider_id,
                "channel_alias": payload.get("channel_alias"),
                "content": payload.get("content"),
                "marker": payload.get("marker"),
                "task_url": expected_task_url,
                "read_back_verified": True,
            },
            verified_at=datetime.now(UTC),
        )


class FixtureGitHubAdapter(GitHubAdapter):
    """Deterministic GitHub source adapter for fixture mode."""

    transport = Transport.FIXTURE

    def __init__(self, db_path: Path | str, repo_alias: str = "demo") -> None:
        self.db_path = db_path
        self.repo_alias = repo_alias

    def get_issue(self, repo_alias: str, issue_number: int) -> dict[str, object]:
        return {
            "repository_alias": repo_alias,
            "issue_number": issue_number,
            "title": f"Fixture issue #{issue_number}",
            "body": "Fixture source data; no external request was made.",
            "state": "open",
            "html_url": f"https://github.com/fixture/{repo_alias}/issues/{issue_number}",
            "transport": "fixture",
        }

    def probe(self) -> dict[str, object]:
        return {
            "ok": True,
            "account_alias": self.repo_alias,
            "response_class": "fixture",
            "detail": "Fixture GitHub source is ready; webhook signatures are verified locally.",
        }


def sanitize_receipt_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy safe for API display (no headers or credentials)."""
    return {key: value for key, value in payload.items() if key.lower() not in {"authorization", "token", "secret"}}
