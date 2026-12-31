"""Provider adapter protocol and shared result types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.models import TransportType


class AdapterKnownFailure(Exception):
    """Deterministic provider rejection (e.g., HTTP 403/502) safe to retry after repair."""


class AdapterAmbiguousTimeout(Exception):
    """Lost response / timeout during write; external state is unknown."""


@dataclass
class ProviderWriteResult:
    external_id: str
    external_url: str
    transport: TransportType
    read_back_verified: bool
    raw_summary: dict[str, Any]


class LinearAdapter(Protocol):
    transport: TransportType

    def create_and_verify_issue(
        self,
        *,
        team_id: str,
        title: str,
        description: str,
        idempotency_key: str,
    ) -> ProviderWriteResult: ...


class DiscordAdapter(Protocol):
    transport: TransportType

    def send_and_verify_message(
        self,
        *,
        channel_id: str,
        content: str,
        idempotency_key: str,
        simulate_mode: str | None = None,
    ) -> ProviderWriteResult: ...
