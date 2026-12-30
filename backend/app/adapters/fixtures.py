"""Deterministic fixture adapters for Linear and Discord."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.adapters.base import (
    AdapterAmbiguousTimeout,
    AdapterKnownFailure,
    ProviderWriteResult,
)
from app.models import TransportType


@dataclass
class FixtureLinearAdapter:
    """In-memory Linear adapter with read-back verification and call counters."""

    transport: TransportType = "fixture"
    issues: dict[str, dict[str, Any]] = field(default_factory=dict)
    idempotency_index: dict[str, str] = field(default_factory=dict)
    create_calls: int = 0
    read_calls: int = 0

    def create_and_verify_issue(
        self,
        *,
        team_id: str,
        title: str,
        description: str,
        idempotency_key: str,
    ) -> ProviderWriteResult:
        if idempotency_key in self.idempotency_index:
            existing_id = self.idempotency_index[idempotency_key]
            existing = self.issues[existing_id]
            return ProviderWriteResult(
                external_id=existing["identifier"],
                external_url=existing["url"],
                transport=self.transport,
                read_back_verified=True,
                raw_summary={"id": existing["id"], "identifier": existing["identifier"], "deduped": True},
            )

        self.create_calls += 1
        seq = 100 + self.create_calls
        identifier = f"ENG-{seq}"
        issue_uuid = f"lin-uuid-{seq}"
        url = f"https://linear.app/engineering/issue/{identifier}"
        record = {
            "id": issue_uuid,
            "identifier": identifier,
            "team_id": team_id,
            "title": title,
            "description": description,
            "url": url,
            "state": "Triage",
        }
        self.issues[identifier] = record
        self.idempotency_index[idempotency_key] = identifier

        # Read-back verification
        self.read_calls += 1
        fetched = self.issues.get(identifier)
        verified = fetched is not None and fetched["title"] == title
        return ProviderWriteResult(
            external_id=identifier,
            external_url=url,
            transport=self.transport,
            read_back_verified=verified,
            raw_summary={
                "id": issue_uuid,
                "identifier": identifier,
                "team_id": team_id,
                "title": title,
                "read_back_state": fetched["state"] if fetched else None,
            },
        )


@dataclass
class FixtureDiscordAdapter:
    """In-memory Discord adapter supporting failure and timeout simulation."""

    transport: TransportType = "fixture"
    messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    send_calls: int = 0
    read_calls: int = 0

    def send_and_verify_message(
        self,
        *,
        channel_id: str,
        content: str,
        idempotency_key: str,
        simulate_mode: str | None = None,
    ) -> ProviderWriteResult:
        if simulate_mode == "fail":
            raise AdapterKnownFailure(
                "Simulated Discord HTTP 403 Forbidden: Missing Permissions in #bugs"
            )
        if simulate_mode == "timeout":
            raise AdapterAmbiguousTimeout(
                "Simulated socket timeout after POST /channels/{channel_id}/messages; response lost"
            )

        self.send_calls += 1
        msg_id = f"disc-msg-{9000 + self.send_calls}"
        url = f"https://discord.com/channels/0001/{channel_id}/{msg_id}"
        record = {
            "id": msg_id,
            "channel_id": channel_id,
            "content": content,
            "idempotency_key": idempotency_key,
            "url": url,
        }
        self.messages[msg_id] = record

        # Read-back verification
        self.read_calls += 1
        fetched = self.messages.get(msg_id)
        verified = fetched is not None and fetched["content"] == content
        return ProviderWriteResult(
            external_id=msg_id,
            external_url=url,
            transport=self.transport,
            read_back_verified=verified,
            raw_summary={
                "id": msg_id,
                "channel_id": channel_id,
                "content_preview": content[:120],
            },
        )
