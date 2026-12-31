"""Durable step execution engine, recovery, and reconciliation."""

from __future__ import annotations

import uuid

from app.adapters.base import (
    AdapterAmbiguousTimeout,
    AdapterKnownFailure,
    DiscordAdapter,
    LinearAdapter,
)
from app.config import Settings
from app.db import DurableStore, utc_now
from app.models import (
    ImpactAssessment,
    ReconcileRequest,
    RunRecord,
    RunStepRecord,
    WorkflowPlan,
)


def compute_next_consequence(run: RunRecord) -> str:
    """Return a plain-English explanation of what the next action will do."""
    step1 = next((s for s in run.steps if s.step_name == "create_linear_issue"), None)
    step2 = next((s for s in run.steps if s.step_name == "post_discord_message"), None)

    if run.status == "needs_review":
        return "Approving will create 1 Linear issue in Engineering and post its verified link to Discord #bugs."
    if run.status == "failed_recoverable":
        if step1 and step1.status == "succeeded" and step1.external_id:
            return (
                f"Resuming will keep Linear issue {step1.external_id} unchanged "
                "and only retry posting to Discord #bugs."
            )
        return "Resuming will retry from the failed step without duplicating completed writes."
    if run.status == "needs_reconciliation":
        return (
            "Response was lost after dispatch; external state is unknown. "
            "Confirm if the message already landed in Discord #bugs, or explicitly retry."
        )
    if run.status == "succeeded":
        s1_id = step1.external_id if step1 else "N/A"
        s2_id = step2.external_id if step2 else "N/A"
        return f"Completed: Linear {s1_id} and Discord {s2_id} are both read-back verified."
    if run.status == "dismissed":
        return "Dismissed during human review; no external writes were performed."
    if run.status == "skipped_criteria":
        return "Skipped: issue did not match severe impact criteria; no external writes performed."
    return "Queued for execution."


class WorkflowEngine:
    """Executes and recovers durable workflow runs."""

    def __init__(
        self,
        *,
        store: DurableStore,
        settings: Settings,
        linear: LinearAdapter,
        discord: DiscordAdapter,
    ) -> None:
        self.store = store
        self.settings = settings
        self.linear = linear
        self.discord = discord
        self.worker_generation = 1

    def restart_worker(self) -> int:
        """Simulate a clean worker restart by incrementing generation and resuming queued runs."""
        self.worker_generation += 1
        for run in self.store.list_recoverable_runs():
            plan = self.store.get_workflow(run.workflow_id)
            if plan and plan.approved:
                self.execute_run(run.id, plan)
        return self.worker_generation

    def create_run_from_issue(
        self,
        *,
        plan: WorkflowPlan,
        delivery_id: str,
        issue_number: int,
        issue_title: str,
        issue_url: str,
        assessment: ImpactAssessment,
    ) -> RunRecord:
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        now = utc_now()

        if assessment.classification == "severe_match":
            initial_status = "queued"
        elif assessment.classification == "ambiguous":
            initial_status = "needs_review"
        else:
            initial_status = "skipped_criteria"

        steps: list[RunStepRecord] = []
        if assessment.classification in ("severe_match", "ambiguous"):
            steps = [
                RunStepRecord(
                    id=f"step-{uuid.uuid4().hex[:8]}",
                    run_id=run_id,
                    step_index=1,
                    step_name="create_linear_issue",
                    status="pending",
                    transport=self.linear.transport,
                    idempotency_key=f"{delivery_id}:v{plan.version}:linear",
                    updated_at=now,
                ),
                RunStepRecord(
                    id=f"step-{uuid.uuid4().hex[:8]}",
                    run_id=run_id,
                    step_index=2,
                    step_name="post_discord_message",
                    status="pending",
                    transport=self.discord.transport,
                    idempotency_key=f"{delivery_id}:v{plan.version}:discord",
                    updated_at=now,
                ),
            ]

        run = RunRecord(
            id=run_id,
            workflow_id=plan.id,
            plan_version=plan.version,
            delivery_id=delivery_id,
            issue_number=issue_number,
            issue_title=issue_title,
            issue_url=issue_url,
            classification=assessment.classification,
            classification_reason=assessment.reason,
            status=initial_status,
            steps=steps,
            created_at=now,
            updated_at=now,
        )
        self.store.create_run(run)
        return self.enrich_run(run)

    def enrich_run(self, run: RunRecord) -> RunRecord:
        run.next_consequence = compute_next_consequence(run)
        return run

    def execute_run(
        self,
        run_id: str,
        plan: WorkflowPlan,
        *,
        simulate_discord_mode: str | None = None,
    ) -> RunRecord:
        run = self.store.get_run(run_id)
        if not run:
            raise KeyError(f"Run {run_id} not found")
        if run.plan_version != plan.version or not plan.approved:
            raise ValueError("Execution blocked: run is not bound to an approved plan version.")

        self.store.update_run_status(run_id, "running")
        step1 = run.steps[0]
        step2 = run.steps[1]

        # Step 1: Linear create-and-read (skip if already succeeded)
        if step1.status != "succeeded" or not step1.external_id:
            try:
                formatted_title = plan.title_template.format(issue_title=run.issue_title)
                description = (
                    f"Triggered by GitHub issue #{run.issue_number}: {run.issue_url}\n"
                    f"Classification: {run.classification_reason}"
                )
                res1 = self.linear.create_and_verify_issue(
                    team_id=self.settings.linear_aliases[plan.linear_team_alias],
                    title=formatted_title,
                    description=description,
                    idempotency_key=step1.idempotency_key,
                )
                step1.status = "succeeded"
                step1.transport = res1.transport
                step1.external_id = res1.external_id
                step1.external_url = res1.external_url
                step1.read_back_verified = res1.read_back_verified
                step1.error_message = None
                step1.receipt = res1.raw_summary
                self.store.update_step(step1)
            except AdapterAmbiguousTimeout as exc:
                step1.status = "ambiguous_timeout"
                step1.error_message = str(exc)
                self.store.update_step(step1)
                self.store.update_run_status(run_id, "needs_reconciliation")
                return self.enrich_run(self.store.get_run(run_id))  # type: ignore[arg-type]
            except AdapterKnownFailure as exc:
                step1.status = "failed"
                step1.error_message = str(exc)
                self.store.update_step(step1)
                self.store.update_run_status(run_id, "failed_recoverable")
                return self.enrich_run(self.store.get_run(run_id))  # type: ignore[arg-type]

        # Step 2: Discord send-and-read (skip if already succeeded)
        if step2.status != "succeeded" or not step2.external_id:
            content = (
                f"**{plan.linear_team_alias} Alert**: {run.issue_title}\n"
                f"Linear: {step1.external_id} — {step1.external_url}\n"
                f"Source: {run.issue_url}"
            )
            try:
                res2 = self.discord.send_and_verify_message(
                    channel_id=self.settings.discord_aliases[plan.discord_channel_alias],
                    content=content,
                    idempotency_key=step2.idempotency_key,
                    simulate_mode=simulate_discord_mode,
                )
                step2.status = "succeeded"
                step2.transport = res2.transport
                step2.external_id = res2.external_id
                step2.external_url = res2.external_url
                step2.read_back_verified = res2.read_back_verified
                step2.error_message = None
                step2.receipt = res2.raw_summary
                self.store.update_step(step2)
            except AdapterAmbiguousTimeout as exc:
                step2.status = "ambiguous_timeout"
                step2.error_message = str(exc)
                self.store.update_step(step2)
                self.store.update_run_status(run_id, "needs_reconciliation")
                return self.enrich_run(self.store.get_run(run_id))  # type: ignore[arg-type]
            except AdapterKnownFailure as exc:
                step2.status = "failed"
                step2.error_message = str(exc)
                self.store.update_step(step2)
                self.store.update_run_status(run_id, "failed_recoverable")
                return self.enrich_run(self.store.get_run(run_id))  # type: ignore[arg-type]

        self.store.update_run_status(run_id, "succeeded")
        return self.enrich_run(self.store.get_run(run_id))  # type: ignore[arg-type]

    def reconcile_run(self, run_id: str, req: ReconcileRequest, plan: WorkflowPlan) -> RunRecord:
        run = self.store.get_run(run_id)
        if not run:
            raise KeyError(f"Run {run_id} not found")
        if run.status != "needs_reconciliation":
            raise ValueError(f"Run {run_id} is '{run.status}', not 'needs_reconciliation'.")

        if req.action == "confirm":
            for step in run.steps:
                if step.status == "ambiguous_timeout":
                    step.status = "succeeded"
                    step.external_id = req.external_id or "manual-confirmed"
                    step.external_url = req.external_url or "https://discord.com/channels/manual-verified"
                    step.read_back_verified = True
                    step.error_message = None
                    step.receipt = {"reconciled_manually": True, "external_id": step.external_id}
                    self.store.update_step(step)
            self.store.update_run_status(run_id, "succeeded")
            return self.enrich_run(self.store.get_run(run_id))  # type: ignore[arg-type]

        # Explicit user-authorized retry after manual check
        return self.execute_run(run_id, plan, simulate_discord_mode=None)
