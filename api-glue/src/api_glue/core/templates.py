"""Validated templates, source markers, and payload builders."""

from __future__ import annotations

import hashlib
import string
from typing import Any

from api_glue.core.models import IssueFact, Operation, StepConfig, WorkflowPlan

ALLOWED_TITLE_FIELDS = frozenset({"number", "title", "repo_alias"})
ALLOWED_INCLUDE_FIELDS = frozenset({"title", "task_url", "marker", "issue_number"})
MAX_TITLE_LENGTH = 255
MAX_DISCORD_LENGTH = 2000
REPAIR_DISCORD_LENGTH = 140


def source_marker(repository_id: int, issue_id: int) -> str:
    """Return the stable source marker embedded in provider records."""
    return f"api-glue/github/{repository_id}/issue/{issue_id}/opened"


def template_fields(template: str) -> list[str]:
    """Validate a title template and return its placeholder field names."""
    fields: list[str] = []
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise ValueError(f"Invalid title template: {exc}") from exc
    for _, field_name, format_spec, conversion in parsed:
        if field_name is None:
            continue
        if field_name not in ALLOWED_TITLE_FIELDS:
            allowed = ", ".join(sorted(ALLOWED_TITLE_FIELDS))
            raise ValueError(f"Title template placeholder '{field_name}' is not allowed; allowed: {allowed}")
        if format_spec or conversion:
            raise ValueError("Title template placeholders cannot use format specs or conversions")
        fields.append(field_name)
    if not template.strip():
        raise ValueError("Title template cannot be empty")
    if len(template) > 200:
        raise ValueError("Title template is too long (max 200 characters)")
    return fields


def render_title(template: str, facts: IssueFact, repo_alias: str) -> str:
    """Render an approved title template using an explicit substitution map."""
    template_fields(template)
    values = {
        "number": str(facts.issue_number),
        "title": " ".join(facts.title.split()),
        "repo_alias": repo_alias,
    }
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{" + key + "}", value)
    rendered = " ".join(rendered.split())
    if not rendered:
        rendered = f"[GitHub #{facts.issue_number}] Untitled issue"
    return rendered[:MAX_TITLE_LENGTH]


def validate_include_fields(fields: list[str]) -> list[str]:
    """Return validation errors for a Discord include list."""
    errors: list[str] = []
    if not fields:
        errors.append("Discord step must include title, task_url, and marker")
        return errors
    unknown = sorted(set(fields) - ALLOWED_INCLUDE_FIELDS)
    if unknown:
        errors.append(f"Unsupported Discord include fields: {', '.join(unknown)}")
    missing = sorted({"title", "task_url", "marker"} - set(fields))
    if missing:
        errors.append(f"Discord step must include: {', '.join(missing)}")
    return errors


def validate_plan_policy(
    plan: WorkflowPlan,
    *,
    repo_alias: str,
    team_alias: str,
    channel_alias: str,
) -> list[str]:
    """Validate aliases, fixed operation order, templates, and include fields."""
    errors: list[str] = []
    if plan.source.repo_alias != repo_alias:
        errors.append(f"Unknown repository alias '{plan.source.repo_alias}'; allowed: {repo_alias}")
    if len(plan.steps) != 2:
        errors.append("Exactly two steps are supported: linear_create then discord_send")
        return errors
    first, second = plan.steps
    if first.operation != Operation.LINEAR_CREATE:
        errors.append("First step must be linear_create")
    if second.operation != Operation.DISCORD_SEND:
        errors.append("Second step must be discord_send")
    if first.team_alias != team_alias:
        errors.append(f"Unknown Linear team alias '{first.team_alias}'; allowed: {team_alias}")
    if first.channel_alias is not None:
        errors.append("Linear step cannot set channel_alias")
    if second.channel_alias != channel_alias:
        errors.append(f"Unknown Discord channel alias '{second.channel_alias}'; allowed: {channel_alias}")
    if second.team_alias is not None:
        errors.append("Discord step cannot set team_alias")
    if second.depends_on != first.key:
        errors.append("Discord step must depend on the Linear step")
    if first.depends_on is not None:
        errors.append("Linear step cannot have a dependency")
    if not first.title_template:
        errors.append("Linear step requires a title_template")
    else:
        try:
            template_fields(first.title_template)
        except ValueError as exc:
            errors.append(str(exc))
    errors.extend(validate_include_fields(second.include))
    if first.include:
        errors.append("Linear step cannot set include fields")
    return errors


def build_linear_description(facts: IssueFact, marker: str, excerpt_limit: int = 2000) -> str:
    """Build a description containing the source link, excerpt, and stable marker."""
    excerpt = facts.body.strip()
    if len(excerpt) > excerpt_limit:
        excerpt = excerpt[: excerpt_limit - 1].rstrip() + "…"
    return (
        f"Source: {facts.url}\n"
        f"GitHub issue: #{facts.issue_number} by @{facts.author_login}\n\n"
        f"{excerpt}\n\n"
        f"Marker: {marker}"
    )


def build_discord_content(
    facts: IssueFact,
    task_url: str,
    marker: str,
    *,
    title: str | None = None,
    max_length: int = MAX_DISCORD_LENGTH,
) -> str:
    """Build a concise Discord notification that includes the verified Linear URL."""
    safe_title = " ".join((title or facts.title).split()).replace("@", "@\u200b")
    content = f"GitHub #{facts.issue_number}: {safe_title}\n{task_url}\n{marker}"
    if len(content) > max_length:
        content = content[: max_length - 1].rstrip() + "…"
    return content


def shorten_discord_content(content: str, max_length: int = REPAIR_DISCORD_LENGTH) -> str:
    """Deterministically shorten optional title text while preserving URL and marker."""
    lines = content.splitlines()
    url_line = next((line for line in lines if line.startswith("http://") or line.startswith("https://")), None)
    marker_line = next((line for line in lines if line.startswith("api-glue/")), None)
    if url_line is None or marker_line is None:
        raise ValueError("Cannot shorten Discord content without a verified task URL and marker")
    reserved = len(url_line) + len(marker_line) + 2
    budget = min(max_length - reserved, 70)
    if budget < 12:
        raise ValueError("Discord content cannot fit the verified URL and marker")
    first_line = lines[0] if lines else "GitHub issue"
    if len(first_line) > budget:
        first_line = first_line[: budget - 1].rstrip() + "…"
    shortened = "\n".join([first_line, url_line, marker_line])
    if len(shortened) > max_length:
        raise ValueError("Shortened Discord content still exceeds the limit")
    return shortened


def sha256_text(value: str) -> str:
    """Return a short stable hash for state comparisons."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def payload_hash(payload: dict[str, Any]) -> str:
    """Hash a JSON-compatible payload canonically."""
    import json

    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256_text(canonical)


def step_destination(step: StepConfig, *, team_alias: str, channel_alias: str) -> str:
    """Return the configured destination alias for a step."""
    if step.operation == Operation.LINEAR_CREATE:
        return step.team_alias or team_alias
    return step.channel_alias or channel_alias
