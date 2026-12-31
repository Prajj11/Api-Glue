"""Constrained natural-language planner and impact classifier."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.models import ImpactAssessment, UnsupportedPlanResponse, WorkflowPlan

UNSUPPORTED_SERVICES = ("jira", "slack", "pagerduty", "notion", "asana", "email", "sms", "twilio")
UNSUPPORTED_TRIGGERS = ("pull request", "pr merge", "cron", "schedule", "every morning", "commit")

SUPPORTED_CAPABILITIES = [
    "Trigger: GitHub issue opened (github.issues.opened)",
    "Destinations: Linear team 'Engineering' + Discord channel '#bugs'",
    "Criteria: Serious user impact (data loss, outage, security/auth failure, crash) with human review for ambiguous reports",
]


def plan_from_prompt(prompt: str) -> WorkflowPlan | UnsupportedPlanResponse:
    """Parse a constrained natural-language prompt into a typed WorkflowPlan or exact limitation."""
    lower = prompt.lower().strip()

    for svc in UNSUPPORTED_SERVICES:
        if svc in lower:
            return UnsupportedPlanResponse(
                limitation=f"Unsupported service '{svc}' requested. API-Glue only supports GitHub issue triggers, Linear ('Engineering'), and Discord ('#bugs').",
                supported_capabilities=SUPPORTED_CAPABILITIES,
            )

    for trig in UNSUPPORTED_TRIGGERS:
        if trig in lower:
            return UnsupportedPlanResponse(
                limitation=f"Unsupported trigger '{trig}' requested. Only 'github.issues.opened' is supported.",
                supported_capabilities=SUPPORTED_CAPABILITIES,
            )

    if "github" not in lower or "issue" not in lower:
        return UnsupportedPlanResponse(
            limitation="Prompt must specify a GitHub issue opened trigger.",
            supported_capabilities=SUPPORTED_CAPABILITIES,
        )

    if "linear" not in lower or "discord" not in lower:
        return UnsupportedPlanResponse(
            limitation="Prompt must target both Linear (Engineering team) and Discord (#bugs channel).",
            supported_capabilities=SUPPORTED_CAPABILITIES,
        )

    # Derive severity criteria & title template deterministically from prompt
    if "security" in lower or "vulnerability" in lower or "auth" in lower or "breach" in lower:
        name = "GitHub Security Triage -> Linear & Discord"
        severity_keywords = [
            "security",
            "vulnerability",
            "auth bypass",
            "authentication bypass",
            "token leak",
            "rce",
            "privilege escalation",
        ]
        title_template = "[SECURITY] {issue_title}"
    elif "crash" in lower or "500" in lower or "exception" in lower:
        name = "GitHub Crash Triage -> Linear & Discord"
        severity_keywords = [
            "crash",
            "500",
            "unhandled exception",
            "panic",
            "fatal",
            "outage",
        ]
        title_template = "[CRASH] {issue_title}"
    else:
        name = "GitHub Severe Impact -> Linear & Discord"
        severity_keywords = [
            "data loss",
            "lost data",
            "corrupted",
            "complete outage",
            "total outage",
            "service down",
            "completely down",
            "production down",
        ]
        title_template = "[OUTAGE] {issue_title}"

    ambiguous_keywords = [
        "maybe",
        "sometimes",
        "intermittent",
        "not sure",
        "might be",
        "unclear",
        "slow",
        "weird",
    ]

    return WorkflowPlan(
        id=f"wf-{uuid.uuid4().hex[:8]}",
        version=1,
        name=name,
        prompt=prompt.strip(),
        trigger="github.issues.opened",
        severity_keywords=severity_keywords,
        ambiguous_keywords=ambiguous_keywords,
        title_template=title_template,
        linear_team_alias="Engineering",
        discord_channel_alias="bugs",
        ambiguity_policy="needs_review",
        approved=False,
        enabled=False,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def classify_issue_impact(
    *,
    title: str,
    body: str,
    plan: WorkflowPlan,
) -> ImpactAssessment:
    """Classify a GitHub issue against a validated WorkflowPlan."""
    text = f"{title}\n{body}".lower()

    matched_severe = [kw for kw in plan.severity_keywords if kw.lower() in text]
    matched_ambiguous = [kw for kw in plan.ambiguous_keywords if kw.lower() in text]

    if matched_severe and not matched_ambiguous:
        return ImpactAssessment(
            classification="severe_match",
            matched_keywords=matched_severe,
            reason=f"Matched severe criteria: {', '.join(matched_severe)}",
        )

    if matched_ambiguous or ("outage" in text and "maybe" in text) or ("error" in text and not matched_severe):
        reasons = matched_ambiguous or ["potential impact without clear severity confirmation"]
        return ImpactAssessment(
            classification="ambiguous",
            matched_keywords=matched_severe + matched_ambiguous,
            reason=f"Ambiguous impact report ({', '.join(reasons)}); routed to human review.",
        )

    return ImpactAssessment(
        classification="not_severe",
        matched_keywords=[],
        reason="Did not match severe impact criteria or ambiguity signals.",
    )
