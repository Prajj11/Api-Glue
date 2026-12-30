"""Typed Pydantic v2 contracts for API-Glue."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

TransportType = Literal["fixture", "native_http", "produck_mcp"]
RunStatus = Literal[
    "queued",
    "running",
    "needs_review",
    "skipped_criteria",
    "succeeded",
    "failed_recoverable",
    "needs_reconciliation",
    "dismissed",
]
StepStatus = Literal["pending", "succeeded", "failed", "ambiguous_timeout"]
StepName = Literal["create_linear_issue", "post_discord_message"]


class WorkflowPlan(BaseModel):
    id: str
    version: int = 1
    name: str
    prompt: str
    trigger: Literal["github.issues.opened"] = "github.issues.opened"
    severity_keywords: list[str]
    ambiguous_keywords: list[str]
    title_template: str = "[OUTAGE] {issue_title}"
    linear_team_alias: Literal["Engineering"] = "Engineering"
    discord_channel_alias: Literal["bugs"] = "bugs"
    ambiguity_policy: Literal["needs_review"] = "needs_review"
    approved: bool = False
    enabled: bool = False
    created_at: str


class PlanRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=2000)


class UnsupportedPlanResponse(BaseModel):
    supported: Literal[False] = False
    limitation: str
    supported_capabilities: list[str]


class ImpactAssessment(BaseModel):
    classification: Literal["severe_match", "ambiguous", "not_severe"]
    matched_keywords: list[str] = Field(default_factory=list)
    reason: str


class StepReceipt(BaseModel):
    step_name: StepName
    transport: TransportType
    idempotency_key: str
    external_id: str | None = None
    external_url: str | None = None
    read_back_verified: bool = False
    raw_summary: dict[str, Any] = Field(default_factory=dict)


class RunStepRecord(BaseModel):
    id: str
    run_id: str
    step_index: int
    step_name: StepName
    status: StepStatus
    transport: TransportType
    idempotency_key: str
    external_id: str | None = None
    external_url: str | None = None
    read_back_verified: bool = False
    error_message: str | None = None
    receipt: dict[str, Any] = Field(default_factory=dict)
    updated_at: str


class RunRecord(BaseModel):
    id: str
    workflow_id: str
    plan_version: int
    delivery_id: str
    issue_number: int
    issue_title: str
    issue_url: str
    classification: Literal["severe_match", "ambiguous", "not_severe"]
    classification_reason: str
    status: RunStatus
    next_consequence: str = ""
    steps: list[RunStepRecord] = Field(default_factory=list)
    created_at: str
    updated_at: str


class TestDeliverRequest(BaseModel):
    scenario: Literal[
        "valid_severe",
        "ambiguous",
        "duplicate",
        "invalid_signature",
        "discord_fail",
        "discord_timeout",
    ] = "valid_severe"
    workflow_id: str | None = None
    issue_title: str | None = None
    issue_body: str | None = None


class ReconcileRequest(BaseModel):
    action: Literal["confirm", "retry"]
    external_id: str | None = None
    external_url: str | None = None


class ProviderStatus(BaseModel):
    provider: str
    alias: str | None = None
    mode: Literal["fixture", "live_test", "unavailable"]
    transport: TransportType
    ready: bool
    detail: str


class ConnectionsResponse(BaseModel):
    providers: list[ProviderStatus]
    produck_capability: dict[str, Any]
