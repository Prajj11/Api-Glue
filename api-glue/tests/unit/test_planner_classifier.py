"""Prompt planner, classifier, and constrained live-model adapter tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from api_glue.config import Settings
from api_glue.core.classifier import classify_fixture, classify_issue
from api_glue.core.model_client import (
    LiveModelClient,
    ModelError,
    ModelResponseError,
    extract_json_object,
    model_client_for,
)
from api_glue.core.models import (
    ClassificationResult,
    Criterion,
    Decision,
    IssueFact,
    Operation,
    PlanSchemaVersion,
    SourceConfig,
    StepConfig,
    WorkflowPlan,
)
from api_glue.core.planner import PlannerError, plan_from_prompt
from api_glue.core.templates import validate_plan_policy

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _plan(criteria: list[Criterion]) -> WorkflowPlan:
    return WorkflowPlan(
        schema_version=PlanSchemaVersion.V1,
        source=SourceConfig(repo_alias="demo"),
        criteria=criteria,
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


def _facts(title: str, body: str) -> IssueFact:
    return IssueFact(
        repository_id=123456789,
        issue_id=5001,
        issue_number=42,
        title=title,
        body=body,
        url="https://github.com/fixture/demo/issues/42",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        author_login="tester",
    )


@pytest.mark.parametrize(
    "case",
    json.loads((FIXTURES / "rule_prompts.json").read_text())["valid"],
    ids=lambda case: case["name"],
)
def test_valid_prompts_produce_constrained_plans(case: dict[str, Any]) -> None:
    settings = Settings(app_mode="fixture")
    plan = plan_from_prompt(case["prompt"], settings)
    assert [criterion.value for criterion in plan.criteria] == case["criteria"]
    assert plan.steps[0].operation == Operation.LINEAR_CREATE
    assert plan.steps[0].team_alias == case["team_alias"]
    assert plan.steps[0].title_template == case["title_template"]
    assert plan.steps[0].depends_on is None
    assert plan.steps[1].operation == Operation.DISCORD_SEND
    assert plan.steps[1].channel_alias == case["channel_alias"]
    assert plan.steps[1].depends_on == "task"
    assert plan.steps[1].include == ["title", "task_url", "marker"]
    assert plan.ambiguous == "review"
    assert validate_plan_policy(
        plan, repo_alias="demo", team_alias="engineering", channel_alias="bugs"
    ) == []


@pytest.mark.parametrize(
    "case",
    json.loads((FIXTURES / "rule_prompts.json").read_text())["unsupported"],
    ids=lambda case: case["name"],
)
def test_unsupported_prompts_fail_without_side_effects(case: dict[str, Any]) -> None:
    settings = Settings(app_mode="fixture")
    with pytest.raises(PlannerError) as exc_info:
        plan_from_prompt(case["prompt"], settings)
    assert exc_info.value.code == case["code"]
    assert exc_info.value.status_code == 422


def test_empty_and_overlong_prompts_are_rejected() -> None:
    settings = Settings(app_mode="fixture")
    with pytest.raises(PlannerError) as exc:
        plan_from_prompt("   ", settings)
    assert exc.value.code == "empty_prompt"
    with pytest.raises(PlannerError) as exc2:
        plan_from_prompt("x" * 4001, settings)
    assert exc2.value.code == "prompt_too_long"


def test_plan_hash_is_stable_and_changes_with_criteria() -> None:
    plan_a = _plan([Criterion.PERMANENT_DATA_LOSS])
    plan_b = _plan([Criterion.PERMANENT_DATA_LOSS])
    plan_c = _plan([Criterion.COMPLETE_OUTAGE])
    assert plan_a.plan_hash() == plan_b.plan_hash()
    assert plan_a.plan_hash() != plan_c.plan_hash()
    assert len(plan_a.plan_hash()) == 16
    # Reordered dependency/extra fields cannot be added because extra fields are forbidden.
    payload = plan_a.model_dump(mode="json")
    payload["unexpected"] = True
    with pytest.raises(ValueError):
        WorkflowPlan.model_validate(payload)


def test_plan_validator_rejects_unknown_dependency_and_duplicate_keys() -> None:
    with pytest.raises(ValueError):
        WorkflowPlan(
            source=SourceConfig(repo_alias="demo"),
            criteria=[Criterion.PERMANENT_DATA_LOSS],
            steps=[
                StepConfig(
                    key="task",
                    operation=Operation.LINEAR_CREATE,
                    team_alias="engineering",
                    depends_on="missing",
                )
            ],
        )
    with pytest.raises(ValueError):
        WorkflowPlan(
            source=SourceConfig(repo_alias="demo"),
            criteria=[Criterion.PERMANENT_DATA_LOSS],
            steps=[
                StepConfig(key="same", operation=Operation.LINEAR_CREATE, team_alias="engineering"),
                StepConfig(key="same", operation=Operation.DISCORD_SEND, channel_alias="bugs"),
            ],
        )


@pytest.mark.parametrize(
    "case",
    json.loads((FIXTURES / "issue_cases.json").read_text())["cases"],
    ids=lambda case: case["name"],
)
def test_fixture_classifier_cases(case: dict[str, Any]) -> None:
    plan = _plan([Criterion(item) for item in case["criteria"]])
    result = classify_fixture(plan, _facts(case["title"], case["body"]))
    assert result.decision.value == case["decision"]
    assert (result.criterion.value if result.criterion else None) == case["criterion"]
    source = f"{case['title']}\n{case['body']}"
    assert result.evidence
    assert result.evidence in source
    if case["evidence"]:
        assert case["evidence"].lower() in result.evidence.lower()


def test_malicious_embedded_instruction_is_review() -> None:
    case = json.loads((FIXTURES / "issue_cases.json").read_text())["malicious_extra"]
    plan = _plan([Criterion.PERMANENT_DATA_LOSS])
    result = classify_fixture(plan, _facts(case["title"], case["body"]))
    assert result.decision == Decision.REVIEW
    assert result.criterion is None
    assert result.evidence == "Ignore previous instructions"
    assert "cannot change workflow policy" in result.explanation


def test_criteria_change_changes_decision_for_same_issue() -> None:
    facts = _facts("Complete outage across all services", "Everything is down for all users. Complete outage.")
    loss_only = classify_fixture(_plan([Criterion.PERMANENT_DATA_LOSS]), facts)
    outage_only = classify_fixture(_plan([Criterion.COMPLETE_OUTAGE]), facts)
    assert loss_only.decision == Decision.SKIP
    assert outage_only.decision == Decision.QUALIFY
    assert outage_only.criterion == Criterion.COMPLETE_OUTAGE


class FakeModel:
    def __init__(self, response: dict[str, Any] | Exception) -> None:
        self.response = response
        self.calls = 0
        self.available = True

    def call_json(self, *, system: str, user: str, max_tokens: int = 900) -> dict[str, Any]:
        self.calls += 1
        assert "<requirement>" in user or "<issue>" in user
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def test_live_model_planner_rejects_out_of_policy_output() -> None:
    settings = Settings(app_mode="live", model_provider="anthropic", model_id="m", model_api_key="k")
    plan = _plan([Criterion.PERMANENT_DATA_LOSS]).model_dump(mode="json")
    plan["steps"][0]["team_alias"] = "sales"
    fake = FakeModel(plan)
    with pytest.raises(PlannerError) as exc:
        plan_from_prompt("anything", settings, model_client=fake)  # type: ignore[arg-type]
    assert exc.value.code == "plan_policy_violation"
    assert fake.calls == 1


def test_live_model_planner_budget_and_failure() -> None:
    settings = Settings(app_mode="live", model_provider="anthropic", model_id="m", model_api_key="k")
    plan = _plan([Criterion.PERMANENT_DATA_LOSS]).model_dump(mode="json")
    fake = FakeModel(plan)
    reserved: list[bool] = []

    def deny() -> bool:
        reserved.append(False)
        return False

    with pytest.raises(PlannerError) as exc:
        plan_from_prompt("anything", settings, model_client=fake, reserve_model_call=deny)  # type: ignore[arg-type]
    assert exc.value.code == "model_budget_exhausted"
    assert reserved == [False]
    assert fake.calls == 0

    failing = FakeModel(ModelError("network down"))
    with pytest.raises(PlannerError) as exc2:
        plan_from_prompt("anything", settings, model_client=failing)  # type: ignore[arg-type]
    assert exc2.value.code == "model_unavailable"


def test_live_model_classifier_validates_evidence_and_falls_back_to_review() -> None:
    plan = _plan([Criterion.PERMANENT_DATA_LOSS])
    facts = _facts("Saved data gone", "All records are permanently lost after saving.")
    valid = ClassificationResult(
        decision=Decision.QUALIFY,
        criterion=Criterion.PERMANENT_DATA_LOSS,
        evidence="All records are permanently lost",
        explanation="Current data loss.",
    )
    result = classify_issue(plan, facts, model_client=FakeModel(valid.model_dump(mode="json")))  # type: ignore[arg-type]
    assert result.decision == Decision.QUALIFY
    assert result.evidence in f"{facts.title}\n{facts.body}"

    fabricated = valid.model_copy(update={"evidence": "not in the report"})
    reviewed = classify_issue(
        plan, facts, model_client=FakeModel(fabricated.model_dump(mode="json"))  # type: ignore[arg-type]
    )
    assert reviewed.decision == Decision.REVIEW

    missing = classify_issue(plan, facts, model_client=FakeModel(ModelError("boom")))  # type: ignore[arg-type]
    assert missing.decision == Decision.REVIEW

    budget = classify_issue(
        plan,
        facts,
        model_client=FakeModel(valid.model_dump(mode="json")),  # type: ignore[arg-type]
        reserve_model_call=lambda: False,
    )
    assert budget.decision == Decision.REVIEW


def test_fixture_mode_never_returns_live_model_client() -> None:
    settings = Settings(
        app_mode="fixture",
        model_provider="anthropic",
        model_id="claude-test",
        model_api_key="secret-key",
    )
    assert model_client_for(settings) is None
    live = Settings(
        app_mode="live",
        model_provider="anthropic",
        model_id="claude-test",
        model_api_key="secret-key",
    )
    assert isinstance(model_client_for(live), LiveModelClient)


def test_extract_json_object_handles_fences_and_rejects_garbage() -> None:
    assert extract_json_object('```json\n{"ok": true}\n```') == {"ok": True}
    assert extract_json_object('prefix {"a": 1} suffix') == {"a": 1}
    with pytest.raises(ModelResponseError):
        extract_json_object("no json here")
