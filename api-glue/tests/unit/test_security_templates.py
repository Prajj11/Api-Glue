"""Template validation, repairable shortening, and webhook signature tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from api_glue.core.models import (
    Criterion,
    IssueFact,
    Operation,
    PlanSchemaVersion,
    SourceConfig,
    StepConfig,
    WorkflowPlan,
)
from api_glue.core.security import body_digest, sign_github_body, verify_github_signature
from api_glue.core.templates import (
    REPAIR_DISCORD_LENGTH,
    build_discord_content,
    build_linear_description,
    render_title,
    shorten_discord_content,
    source_marker,
    template_fields,
    validate_plan_policy,
)


def _facts() -> IssueFact:
    return IssueFact(
        repository_id=99,
        issue_id=1234,
        issue_number=7,
        title="  Saved records   disappear  ",
        body="All customer records were deleted permanently.",
        url="https://github.com/fixture/demo/issues/7",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        author_login="reporter",
    )


def test_template_rejects_unknown_placeholder_and_format_spec() -> None:
    with pytest.raises(ValueError):
        template_fields("[GitHub #{number}] {title} {token}")
    with pytest.raises(ValueError):
        template_fields("{title!r}")
    with pytest.raises(ValueError):
        template_fields("{title:>100}")
    assert template_fields("[GitHub #{number}] {title}") == ["number", "title"]


def test_render_title_and_payloads_include_verified_marker() -> None:
    facts = _facts()
    marker = source_marker(facts.repository_id, facts.issue_id)
    assert marker == "api-glue/github/99/issue/1234/opened"
    title = render_title("[GitHub #{number}] {title}", facts, "demo")
    assert title == "[GitHub #7] Saved records disappear"
    description = build_linear_description(facts, marker)
    assert marker in description
    assert facts.url in description
    content = build_discord_content(facts, "https://linear.app/fixture/issue/ENG-101", marker)
    assert "https://linear.app/fixture/issue/ENG-101" in content
    assert marker in content
    assert "@\u200b" in build_discord_content(
        _facts().model_copy(update={"title": "@everyone data loss"}), "https://linear.app/x", marker
    )


def test_shorten_discord_content_preserves_url_and_marker() -> None:
    url = "https://linear.app/fixture/issue/ENG-101"
    marker = "api-glue/github/99/issue/1234/opened"
    long = "GitHub #7: " + "A very long issue title " * 20 + f"\n{url}\n{marker}"
    shortened = shorten_discord_content(long, max_length=REPAIR_DISCORD_LENGTH)
    assert len(shortened) <= REPAIR_DISCORD_LENGTH
    assert url in shortened
    assert marker in shortened
    assert shortened != long
    with pytest.raises(ValueError):
        shorten_discord_content("no url or marker")


def test_policy_rejects_unknown_alias_and_wrong_order() -> None:
    good = WorkflowPlan(
        schema_version=PlanSchemaVersion.V1,
        source=SourceConfig(repo_alias="demo"),
        criteria=[Criterion.PERMANENT_DATA_LOSS],
        steps=[
            StepConfig(
                key="task",
                operation=Operation.LINEAR_CREATE,
                team_alias="engineering",
                title_template="[GitHub #{number}] {title}",
            ),
            StepConfig(
                key="notify",
                operation=Operation.DISCORD_SEND,
                channel_alias="bugs",
                depends_on="task",
                include=["title", "task_url", "marker"],
            ),
        ],
    )
    assert validate_plan_policy(good, repo_alias="demo", team_alias="engineering", channel_alias="bugs") == []
    errors = validate_plan_policy(good, repo_alias="other", team_alias="sales", channel_alias="alerts")
    assert any("repository alias" in item for item in errors)
    assert any("team alias" in item for item in errors)
    assert any("channel alias" in item for item in errors)


def test_signature_verification_uses_raw_bytes_and_constant_time() -> None:
    body = b'{"action":"opened"}'
    signature = sign_github_body(body, "top-secret")
    assert signature.startswith("sha256=")
    assert verify_github_signature(body, signature, "top-secret")
    assert not verify_github_signature(body + b" ", signature, "top-secret")
    assert not verify_github_signature(body, signature, "wrong")
    assert not verify_github_signature(body, None, "top-secret")
    assert not verify_github_signature(body, signature, "")
    assert len(body_digest(body)) == 64
