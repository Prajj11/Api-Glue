"""Core domain models for API-Glue."""

from __future__ import annotations

import json
from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class AppMode(str, Enum):
    """Application operating mode."""

    FIXTURE = "fixture"
    LIVE = "live"


class Transport(str, Enum):
    """Transport mechanism for provider operations."""

    PRODUCK = "produck"
    DIRECT = "direct"
    FIXTURE = "fixture"
    INTERNAL = "internal"


class Provider(str, Enum):
    """External service providers."""

    GITHUB = "github"
    LINEAR = "linear"
    DISCORD = "discord"
    PRODUCK = "produck"


class RunState(str, Enum):
    """Execution run states."""

    QUEUED = "queued"
    RUNNING = "running"
    REVIEW = "review"
    RETRY_WAIT = "retry_wait"
    AUTH_BLOCKED = "auth_blocked"
    REPAIR_REQUIRED = "repair_required"
    RECONCILE = "reconcile"
    PAUSED = "paused"
    SKIPPED = "skipped"
    COMPLETED = "completed"
    FAILED = "failed"


class StepState(str, Enum):
    """Execution step states."""

    PENDING = "pending"
    IN_FLIGHT = "in_flight"
    RECEIVED = "received"
    VERIFIED = "verified"
    RETRY_WAIT = "retry_wait"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"
    FAILED = "failed"


class Decision(str, Enum):
    """Classifier decision outcomes."""

    QUALIFY = "qualify"
    SKIP = "skip"
    REVIEW = "review"


class Criterion(str, Enum):
    """Supported impact criteria."""

    PERMANENT_DATA_LOSS = "permanent_data_loss"
    COMPLETE_OUTAGE = "complete_outage"


class Operation(str, Enum):
    """Supported provider operations."""

    LINEAR_CREATE = "linear_create"
    DISCORD_SEND = "discord_send"


class RepairType(str, Enum):
    """Supported repair types."""

    SHORTEN_DISCORD_CONTENT = "shorten_discord_content"


class PlanSchemaVersion(int, Enum):
    """Supported plan schema versions."""

    V1 = 1


class SourceConfig(BaseModel):
    """GitHub source configuration."""

    provider: Literal[Provider.GITHUB] = Provider.GITHUB
    repo_alias: str
    event: Literal["issues"] = "issues"
    action: Literal["opened"] = "opened"

    model_config = {"extra": "forbid"}


class StepConfig(BaseModel):
    """Workflow step configuration."""

    key: str
    operation: Operation
    team_alias: str | None = None
    channel_alias: str | None = None
    title_template: str | None = None
    depends_on: str | None = None
    include: list[str] = Field(default_factory=list)

    model_config = {"extra": "forbid"}

    @field_validator("key")
    @classmethod
    def validate_key(cls, v: str) -> str:
        if not v or not v.isidentifier():
            raise ValueError("Step key must be a valid Python identifier")
        return v


class WorkflowPlan(BaseModel):
    """Validated workflow plan (immutable once approved)."""

    schema_version: PlanSchemaVersion = PlanSchemaVersion.V1
    source: SourceConfig
    criteria: list[Criterion]
    ambiguous: Literal["review"] = "review"
    steps: list[StepConfig]

    model_config = {"extra": "forbid", "frozen": True}

    @field_validator("criteria")
    @classmethod
    def validate_criteria(cls, v: list[Criterion]) -> list[Criterion]:
        if not v:
            raise ValueError("At least one criterion is required")
        if len(v) != len(set(v)):
            raise ValueError("Duplicate criteria not allowed")
        return v

    @field_validator("steps")
    @classmethod
    def validate_steps(cls, v: list[StepConfig]) -> list[StepConfig]:
        if not v:
            raise ValueError("At least one step is required")
        keys = [s.key for s in v]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate step keys not allowed")
        # Validate dependencies reference existing keys
        known_keys = set(keys)
        for step in v:
            if step.depends_on and step.depends_on not in known_keys:
                raise ValueError(f"Step depends_on unknown key: {step.depends_on}")
        return v

    def plan_hash(self) -> str:
        """Compute stable hash from canonical JSON."""
        import hashlib

        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class IssueFact(BaseModel):
    """Normalized GitHub issue facts for classification."""

    repository_id: int
    issue_id: int
    issue_number: int
    title: str
    body: str
    url: str
    created_at: datetime
    author_login: str

    model_config = {"extra": "forbid"}


class ClassificationResult(BaseModel):
    """Classifier decision with evidence."""

    decision: Decision
    criterion: Criterion | None = None
    evidence: str | None = None
    explanation: str

    model_config = {"extra": "forbid"}


class ProviderReceipt(BaseModel):
    """Provider operation receipt."""

    operation: Operation
    transport: Transport
    provider_id: str
    provider_url: str | None = None
    raw_response: dict[str, Any] = Field(default_factory=dict)
    verified_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"extra": "forbid"}


class EffectKey(BaseModel):
    """Unique business effect identifier."""

    integration_id: UUID
    repository_id: int
    issue_id: int
    action: str
    operation: Operation
    destination_alias: str

    def to_string(self) -> str:
        return f"{self.integration_id}/{self.repository_id}/{self.issue_id}/{self.action}/{self.operation.value}/{self.destination_alias}"

    model_config = {"extra": "forbid"}


class PlanDraft(BaseModel):
    """Unvalidated plan draft from prompt."""

    prompt: str
    source: SourceConfig | None = None
    criteria: list[Criterion] = Field(default_factory=list)
    steps: list[StepConfig] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    model_config = {"extra": "forbid"}


class PreviewResult(BaseModel):
    """Dry-run preview result."""

    decision: Decision
    criterion: Criterion | None = None
    evidence: str | None = None
    projected_steps: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    model_config = {"extra": "forbid"}


class CapabilityStatus(BaseModel):
    """Provider capability status."""

    operation: str
    transport: Transport
    status: Literal[
        "available",
        "read_tested",
        "write_tested",
        "verified",
        "unsupported",
        "permission_denied",
        "unknown",
    ]
    capability_id: str | None = None
    schema_version: str | None = None
    allowed_account_alias: str | None = None
    last_probe_at: datetime | None = None
    duration_ms: int | None = None
    response_class: str | None = None
    sanitized_receipt: dict[str, Any] | None = None

    model_config = {"extra": "forbid"}


class RepairProposal(BaseModel):
    """Proposed repair for a failed step."""

    step_id: UUID
    repair_type: RepairType
    proposed_patch: dict[str, Any]
    explanation: str
    before_hash: str
    after_hash: str

    model_config = {"extra": "forbid"}


class AuditLogEntry(BaseModel):
    """Audit log entry."""

    run_id: UUID
    step_id: UUID | None = None
    event_type: str
    transport: Transport
    safe_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)

    model_config = {"extra": "forbid"}


class ExportManifest(BaseModel):
    """Export package manifest."""

    plan_hash: str
    package_version: str
    runtime_version: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    checks_run: dict[str, bool] = Field(default_factory=dict)
    live_dependencies: list[str] = Field(default_factory=list)

    model_config = {"extra": "forbid"}
