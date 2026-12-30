"""Constrained natural-language planner for the supported workflow."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from api_glue.config import (
    CHANNEL_ALIASES,
    REPO_ALIASES,
    TEAM_ALIASES,
    Settings,
)
from api_glue.core.model_client import LiveModelClient, ModelError
from api_glue.core.models import (
    Criterion,
    Operation,
    PlanSchemaVersion,
    SourceConfig,
    StepConfig,
    WorkflowPlan,
)
from api_glue.core.templates import template_fields, validate_plan_policy

SUPPORTED_CAPABILITIES = [
    "Trigger: GitHub issues.opened",
    "Criteria: permanent_data_loss, complete_outage",
    "Actions: create a Linear issue for the configured Engineering alias, then post its verified link to the configured bugs Discord channel",
    "Ambiguity policy: route ambiguous reports to operator review",
    "Portable output: Python project export",
]

PLAN_SYSTEM_PROMPT = (
    "Translate the user's requirement into the supplied workflow schema. "
    "Choose only from these operations: linear_create, discord_send. "
    "Choose only these criteria: permanent_data_loss, complete_outage. "
    "The trigger must be github issues.opened. The ambiguity policy must be review. "
    "Use only the configured aliases engineering for the Linear team and bugs for the Discord channel. "
    "Return one JSON object matching WorkflowPlan: schema_version=1, source, criteria, ambiguous='review', steps. "
    "Steps must be linear_create first, then discord_send depending on it and including title, task_url, marker. "
    "If unsupported or incomplete, return {\"supported\": false, \"limitation\": \"...\"} instead. "
    "Never output URLs, tokens, commands, code, or operations outside the schema."
)

UNSUPPORTED_SERVICES = {
    "jira": "Jira",
    "slack": "Slack",
    "pagerduty": "PagerDuty",
    "microsoft teams": "Microsoft Teams",
    "ms teams": "Microsoft Teams",
    "email": "Email",
    "gmail": "Gmail",
    "notion": "Notion",
    "trello": "Trello",
    "asana": "Asana",
    "zendesk": "Zendesk",
    "sap": "SAP",
}
UNSUPPORTED_TRIGGER_RE = re.compile(
    r"(?i)\b(?:pull request|pull requests|\bpr\b|\bprs\b|merged|merge|commented|comment on|"
    r"labeled|label added|closed issue|issue closed|reopened|scheduled|schedule|cron|"
    r"every (?:day|hour|week|minute)|daily|periodic|on push|push event|release published)\b"
)
UNSUPPORTED_EXTRA_ACTION_RE = re.compile(
    r"(?i)\b(?:send (?:an? )?(?:email|sms|text message)|add (?:a )?label|assign (?:it )?to|"
    r"close the (?:issue|task)|delete the (?:issue|task)|update the (?:issue|task)|"
    r"comment on the (?:github )?issue|create (?:a )?github issue)\b"
)
UNSUPPORTED_CRITERIA = {
    "security": "security vulnerability",
    "vulnerability": "security vulnerability",
    "auth bypass": "authentication bypass",
    "breach": "security breach",
    "performance": "performance degradation",
    "slow": "performance degradation",
    "billing": "billing issue",
    "payment": "payment issue",
    "crash": "application crash",
    "regression": "regression",
    "all issues": "all issues regardless of impact",
    "every issue": "all issues regardless of impact",
}
CREDENTIAL_RE = re.compile(
    r"(?i)(?:api[_ -]?key|token|secret|password|bearer|authorization)\s*[:=]\s*\S+|"
    r"\b(?:use|with)\s+(?:my|the|this)\s+(?:api[_ -]?key|token|secret|password)\b"
)
DATA_LOSS_PROMPT_RE = re.compile(
    r"(?i)\b(?:data loss|lose (?:data|work|records?)|losing (?:data|work|records?)|"
    r"lost (?:data|work|records?)|deleted (?:data|records?)|disappearing (?:data|records?)|"
    r"wiped (?:data|records?)|permanent(?:ly)? (?:lost|deleted|disappear(?:s|ed)?))\b"
)
OUTAGE_PROMPT_RE = re.compile(r"(?i)\b(?:complete outage|full outage|total outage|outage|downtime|service down)\b")
AMBIGUITY_AUTO_RE = re.compile(
    r"(?i)\b(?:auto(?:matically)? (?:create|post|send|approve|process) (?:for |on )?(?:ambiguous|unclear|everything|all)|"
    r"(?:ambiguous|unclear) reports? (?:should|must) (?:be )?(?:auto|automatically)|without (?:human )?review)\b"
)


class PlannerError(Exception):
    """Structured planner error safe to return to the UI."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 422,
        supported: bool = False,
        allowed: list[str] | None = None,
        missing: list[str] | None = None,
        limitation: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.supported = supported
        self.allowed = allowed or []
        self.missing = missing or []
        self.limitation = limitation or message

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "supported": self.supported,
            "code": self.code,
            "message": self.message,
            "limitation": self.limitation,
            "supported_capabilities": SUPPORTED_CAPABILITIES,
        }
        if self.allowed:
            payload["allowed"] = self.allowed
        if self.missing:
            payload["missing"] = self.missing
        return payload


def _allowed_aliases(settings: Settings) -> tuple[list[str], list[str], list[str]]:
    team = sorted(set(TEAM_ALIASES) | {settings.team_alias})
    channel = sorted(set(CHANNEL_ALIASES) | {settings.channel_alias})
    repo = sorted(set(REPO_ALIASES) | {settings.repo_alias})
    return team, channel, repo


def _detect_alias(prompt: str, kind: str, allowed: list[str]) -> str:
    if kind == "team":
        match = re.search(
            r"(?i)\b(?:linear(?: issue)?\s+(?:for|in|to)|team)\s+(?:the\s+|alias\s+)?[\"']?([A-Za-z][A-Za-z0-9 _-]{0,30}?)[\"']?(?:\s+team)?(?=[,.;]|\s+and\s+|\s+then\s+|\s+on\s+|$)",
            prompt,
        )
        if match:
            candidate = match.group(1).strip().lower()
            if candidate in {"a", "the", "an", "issue", "issues", "github"}:
                match = None
            elif candidate not in allowed:
                raise PlannerError(
                    "alias_unknown",
                    f"Unknown Linear team alias '{match.group(1).strip()}'. Allowed team aliases: {', '.join(allowed)}.",
                    allowed=allowed,
                )
            else:
                return candidate
        if re.search(r"(?i)\bengineering\b", prompt):
            if "engineering" not in allowed:
                raise PlannerError(
                    "alias_unknown",
                    f"Unknown Linear team alias 'Engineering'. Allowed team aliases: {', '.join(allowed)}.",
                    allowed=allowed,
                )
            return "engineering"
        raise PlannerError(
            "missing_team_alias",
            "Specify a supported Linear team alias. Allowed team aliases: " + ", ".join(allowed) + ".",
            allowed=allowed,
            missing=["team_alias"],
        )

    if kind == "channel":
        candidates: list[str] = []
        for regex in (
            r"(?i)#([A-Za-z0-9_-]+)",
            r"(?i)\b(?:in|to)\s+(?:the\s+)?([A-Za-z0-9_-]+)\s+channel\b",
            r"(?i)\b([A-Za-z0-9_-]+)\s+channel\s+on\s+discord\b",
        ):
            match = re.search(regex, prompt)
            if match:
                candidates.append(match.group(1).lower())
        if candidates:
            candidate = candidates[0]
            if candidate not in allowed:
                raise PlannerError(
                    "alias_unknown",
                    f"Unknown Discord channel alias '{candidate}'. Allowed channel aliases: {', '.join(allowed)}.",
                    allowed=allowed,
                )
            return candidate
        if "bugs" in prompt.lower():
            if "bugs" not in allowed:
                raise PlannerError(
                    "alias_unknown",
                    f"Unknown Discord channel alias 'bugs'. Allowed channel aliases: {', '.join(allowed)}.",
                    allowed=allowed,
                )
            return "bugs"
        raise PlannerError(
            "missing_channel_alias",
            "Specify a supported Discord channel alias. Allowed channel aliases: " + ", ".join(allowed) + ".",
            allowed=allowed,
            missing=["channel_alias"],
        )

    match = re.search(r"(?i)\b(?:repo(?:sitory)?(?:\s+alias)?)\s+[\"']?([A-Za-z0-9_-]+)", prompt)
    if match:
        candidate = match.group(1).lower()
        if candidate not in allowed:
            raise PlannerError(
                "alias_unknown",
                f"Unknown repository alias '{candidate}'. Allowed repository aliases: {', '.join(allowed)}.",
                allowed=allowed,
            )
        return candidate
    return allowed[0]


def _detect_title_template(prompt: str) -> str:
    quoted = re.search(r"(?i)\btitle\s+(?:template|format)\s*(?:is|:|=)?\s*[\"']([^\"']+)[\"']", prompt)
    if quoted:
        template = quoted.group(1).strip()
    else:
        prefix = re.search(
            r"(?i)\b(?:prefix\s+(?:the\s+)?(?:linear\s+)?(?:issue\s+)?title\s+with|"
            r"(?:with\s+)?(?:the\s+)?title\s+prefix(?:\s+of)?|title\s+starts?\s+with)\s+"
            r"[\"']?(\[[A-Za-z0-9 _\-#]{1,30}\]|[A-Za-z0-9_\-]{1,30})[\"']?",
            prompt,
        )
        if prefix:
            template = f"{prefix.group(1).strip()} {{title}}"
        else:
            template = "[GitHub #{number}] {title}"
    try:
        fields = template_fields(template)
    except ValueError as exc:
        raise PlannerError("invalid_title_template", str(exc)) from exc
    if "title" not in fields:
        raise PlannerError("invalid_title_template", "Title template must include the {title} placeholder")
    return template


def _planner_error_for_unsupported(prompt: str) -> PlannerError | None:
    lowered = prompt.lower()
    for keyword, label in UNSUPPORTED_SERVICES.items():
        if re.search(rf"(?i)\b{re.escape(keyword)}\b", lowered):
            return PlannerError(
                "unsupported_service",
                f"Unsupported service: {label}. API-Glue currently supports only GitHub issues.opened, Linear issue creation, and Discord notifications.",
                supported=False,
            )
    trigger = UNSUPPORTED_TRIGGER_RE.search(prompt)
    if trigger:
        return PlannerError(
            "unsupported_trigger",
            f"Unsupported trigger or action: '{trigger.group(0)}'. Only newly opened GitHub issues (issues.opened) are supported.",
            supported=False,
        )
    extra = UNSUPPORTED_EXTRA_ACTION_RE.search(prompt)
    if extra:
        return PlannerError(
            "unsupported_action",
            f"Unsupported action: '{extra.group(0)}'. Only Linear issue creation and a Discord notification are supported.",
            supported=False,
        )
    for keyword, label in UNSUPPORTED_CRITERIA.items():
        if re.search(rf"(?i)\b{re.escape(keyword)}\b", prompt):
            return PlannerError(
                "unsupported_criterion",
                f"Unsupported severity criterion: {label}. Supported criteria are permanent_data_loss and complete_outage only.",
                supported=False,
            )
    if AMBIGUITY_AUTO_RE.search(prompt):
        return PlannerError(
            "unsupported_policy",
            "Unsupported ambiguity policy: ambiguous reports must be sent to human review; automatic processing is not supported.",
            supported=False,
        )
    if CREDENTIAL_RE.search(prompt):
        return PlannerError(
            "credentials_not_allowed",
            "Do not include credentials in prompts. Configure provider secrets only through local environment variables.",
            supported=False,
        )
    if not re.search(r"(?i)\bissues?\b", prompt) or not re.search(r"(?i)\b(?:open(?:s|ed)?|created?|filed?|new)\b", prompt):
        if re.search(r"(?i)\b(?:open|opened|opens|created|filed|new)\b", prompt):
            return PlannerError(
                "missing_trigger",
                "Specify the supported trigger: a newly opened GitHub issue (issues.opened).",
                missing=["trigger"],
            )
    return None


def _normalize_criteria(criteria: list[str] | None) -> list[Criterion] | None:
    if criteria is None:
        return None
    allowed = [item.value for item in Criterion]
    cleaned = [item.strip() for item in criteria if item.strip()]
    if not cleaned:
        raise PlannerError(
            "missing_criteria",
            "Select at least one supported severity criterion.",
            missing=["criteria"],
            allowed=allowed,
        )
    unknown = sorted(set(cleaned) - set(allowed))
    if unknown:
        raise PlannerError(
            "unsupported_criterion",
            f"Unsupported severity criterion: {', '.join(unknown)}. Supported criteria are {', '.join(allowed)} only.",
            allowed=allowed,
        )
    if len(cleaned) != len(set(cleaned)):
        raise PlannerError("duplicate_criteria", "Criteria cannot be selected more than once.", allowed=allowed)
    return [Criterion(item) for item in cleaned]


def _fixture_plan(
    prompt: str,
    settings: Settings,
    *,
    selected_criteria: list[Criterion] | None = None,
) -> WorkflowPlan:
    stripped = prompt.strip()
    if not stripped:
        raise PlannerError("empty_prompt", "Describe the integration you want to build.")
    if len(stripped) > 4000:
        raise PlannerError("prompt_too_long", "Prompt must be 4000 characters or fewer.")
    unsupported = _planner_error_for_unsupported(stripped)
    if unsupported:
        raise unsupported
    if not re.search(r"(?i)\bg(?:it)?hub\b", stripped):
        raise PlannerError(
            "missing_trigger",
            "Specify GitHub as the source. The only supported trigger is a newly opened GitHub issue (issues.opened).",
            missing=["trigger"],
        )
    if not re.search(r"(?i)\b(?:issue|issues)\b", stripped) or not re.search(
        r"(?i)\b(?:open(?:s|ed)?|created?|filed?|new)\b", stripped
    ):
        raise PlannerError(
            "missing_trigger",
            "Specify the supported trigger: a newly opened GitHub issue (issues.opened).",
            missing=["trigger"],
        )
    if not re.search(r"(?i)\blinear\b", stripped):
        raise PlannerError(
            "missing_linear_step",
            "Specify Linear issue creation as the first destination. Supported operation: linear_create.",
            missing=["linear_create"],
        )
    if not re.search(r"(?i)\bdiscord\b", stripped):
        raise PlannerError(
            "missing_discord_step",
            "Specify a Discord channel notification as the second destination. Supported operation: discord_send.",
            missing=["discord_send"],
        )

    criteria: list[Criterion] = []
    if selected_criteria is not None:
        criteria = list(selected_criteria)
    else:
        if DATA_LOSS_PROMPT_RE.search(stripped):
            criteria.append(Criterion.PERMANENT_DATA_LOSS)
        if OUTAGE_PROMPT_RE.search(stripped):
            criteria.append(Criterion.COMPLETE_OUTAGE)
        if not criteria:
            raise PlannerError(
                "missing_criteria",
                "Specify at least one supported severity criterion: permanent_data_loss or complete_outage.",
                missing=["criteria"],
                allowed=["permanent_data_loss", "complete_outage"],
            )

    team_allowed, channel_allowed, repo_allowed = _allowed_aliases(settings)
    team_alias = _detect_alias(stripped, "team", team_allowed)
    channel_alias = _detect_alias(stripped, "channel", channel_allowed)
    repo_alias = _detect_alias(stripped, "repo", repo_allowed)
    title_template = _detect_title_template(stripped)

    plan = WorkflowPlan(
        schema_version=PlanSchemaVersion.V1,
        source=SourceConfig(repo_alias=repo_alias),
        criteria=criteria,
        ambiguous="review",
        steps=[
            StepConfig(
                key="task",
                operation=Operation.LINEAR_CREATE,
                team_alias=team_alias,
                title_template=title_template,
            ),
            StepConfig(
                key="notify",
                operation=Operation.DISCORD_SEND,
                channel_alias=channel_alias,
                depends_on="task",
                include=["title", "task_url", "marker"],
            ),
        ],
    )
    errors = validate_plan_policy(
        plan,
        repo_alias=repo_alias,
        team_alias=team_alias,
        channel_alias=channel_alias,
    )
    if errors:
        raise PlannerError("plan_policy_violation", "; ".join(errors))
    return plan


def _model_plan(
    prompt: str,
    settings: Settings,
    model_client: LiveModelClient,
    reserve_model_call: Callable[[], bool] | None,
    selected_criteria: list[Criterion] | None = None,
) -> WorkflowPlan:
    if not model_client.available:
        raise PlannerError(
            "model_unavailable",
            "Live model is not configured. Set MODEL_ID and MODEL_API_KEY or use MODEL_PROVIDER=fixture.",
            status_code=503,
        )
    if reserve_model_call is not None and not reserve_model_call():
        raise PlannerError(
            "model_budget_exhausted",
            "Model call budget exhausted. Increase MODEL_MAX_CALLS or use fixture mode.",
            status_code=429,
        )
    team_allowed, channel_allowed, repo_allowed = _allowed_aliases(settings)
    criteria_line = (
        f"Selected criteria: {[item.value for item in selected_criteria]}.\n"
        if selected_criteria is not None
        else ""
    )
    user = (
        f"Allowed aliases: team={team_allowed}, channel={channel_allowed}, repo={repo_allowed}.\n"
        f"{criteria_line}"
        f"User requirement:\n<requirement>\n{prompt.strip()}\n</requirement>\n"
        "Return only JSON."
    )
    try:
        raw = model_client.call_json(system=PLAN_SYSTEM_PROMPT, user=user, max_tokens=900)
    except ModelError as exc:
        raise PlannerError(
            "model_unavailable",
            f"Live model call failed ({exc.code}); no plan was created.",
            status_code=503,
        ) from exc
    if raw.get("supported") is False:
        raise PlannerError(
            "unsupported_request",
            str(raw.get("limitation") or "The requested integration is not supported."),
            supported=False,
        )
    try:
        plan = WorkflowPlan.model_validate(raw)
    except ValueError as exc:
        raise PlannerError(
            "invalid_model_plan",
            "The model returned a plan that failed schema validation. No plan was stored.",
        ) from exc
    if selected_criteria is not None:
        plan = WorkflowPlan.model_validate(
            {**plan.model_dump(mode="json"), "criteria": [item.value for item in selected_criteria]}
        )
    errors = validate_plan_policy(
        plan,
        repo_alias=settings.repo_alias,
        team_alias=settings.team_alias,
        channel_alias=settings.channel_alias,
    )
    if errors:
        raise PlannerError("plan_policy_violation", "; ".join(errors))
    return plan


def plan_from_prompt(
    prompt: str,
    settings: Settings,
    *,
    model_client: LiveModelClient | None = None,
    reserve_model_call: Callable[[], bool] | None = None,
    criteria: list[str] | None = None,
) -> WorkflowPlan:
    """Convert a prompt into a validated immutable plan or raise PlannerError."""
    selected_criteria = _normalize_criteria(criteria)
    if model_client is not None and settings.model_provider == "anthropic":
        return _model_plan(prompt, settings, model_client, reserve_model_call, selected_criteria)
    return _fixture_plan(prompt, settings, selected_criteria=selected_criteria)
