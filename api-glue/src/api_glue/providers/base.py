"""Provider adapter interfaces and normalized outcome exceptions."""

from __future__ import annotations

from abc import ABC, abstractmethod

from api_glue.core.models import Operation, Provider, ProviderReceipt, Transport


class ProviderError(Exception):
    """Base provider error with a safe code and detail."""

    code = "provider_error"
    default_detail = "Provider operation failed"

    def __init__(self, detail: str | None = None, *, code: str | None = None) -> None:
        self.code = code or self.code
        self.detail = detail or self.default_detail
        super().__init__(self.detail)


class KnownRejection(ProviderError):
    """Provider conclusively rejected the write without creating a record."""

    code = "known_rejection"
    default_detail = "Provider rejected the request before creating a record"


class AuthBlocked(ProviderError):
    """Credentials are missing, denied, or lack required permissions."""

    code = "auth_blocked"
    default_detail = "Provider authentication or permission check failed"


class RateLimited(ProviderError):
    """Provider asked us to wait before retrying."""

    code = "rate_limited"
    default_detail = "Provider rate limit reached"

    def __init__(self, retry_after_seconds: float, detail: str | None = None) -> None:
        self.retry_after_seconds = max(0.0, float(retry_after_seconds))
        super().__init__(detail or f"Provider rate limit reached; retry after {self.retry_after_seconds:.1f}s")


class AmbiguousOutcome(ProviderError):
    """A write may have been committed, but no trustworthy receipt is available."""

    code = "ambiguous_write"
    default_detail = "Write outcome is unknown; reconciliation required before any retry"


class VerificationFailed(ProviderError):
    """A read-back check did not match the expected approved fields."""

    code = "verification_failed"
    default_detail = "Read-back verification did not match the expected record"


class LinearAdapter(ABC):
    """Linear operations exposed behind one interface for fixture, direct, and Produck paths."""

    provider = Provider.LINEAR
    transport: Transport

    @abstractmethod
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
        """Create one Linear issue and return a sanitized receipt."""

    @abstractmethod
    def get_issue(
        self,
        provider_id: str,
        *,
        expected_marker: str,
        expected_team_alias: str,
        expected_title: str | None = None,
    ) -> ProviderReceipt:
        """Read and verify a Linear issue."""


class DiscordAdapter(ABC):
    """Discord notification operations behind one interface."""

    provider = Provider.DISCORD
    transport: Transport

    @abstractmethod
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
        """Post one Discord message and return a sanitized receipt when available."""

    @abstractmethod
    def get_message(
        self,
        provider_id: str,
        *,
        expected_marker: str,
        expected_task_url: str,
        expected_channel_alias: str,
    ) -> ProviderReceipt:
        """Read and verify a Discord message."""


class GitHubAdapter(ABC):
    """GitHub source reads behind one interface."""

    provider = Provider.GITHUB
    transport: Transport

    @abstractmethod
    def get_issue(self, repo_alias: str, issue_number: int) -> dict[str, object]:
        """Fetch a GitHub issue as provider data (used for probes/optional enrichment)."""

    @abstractmethod
    def probe(self) -> dict[str, object]:
        """Perform a safe read-only connection probe."""


def operation_for_receipt(receipt: ProviderReceipt) -> Operation:
    """Return the operation recorded on a receipt."""
    return receipt.operation
