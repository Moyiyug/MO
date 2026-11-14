"""Preview and approve a regeneration plan. Neither call invokes a model."""

from __future__ import annotations

from uuid import uuid4

from sqlmodel import Session, select

from ..models.report_regeneration import (
    RegenerationPlan,
    RegenerationPlanApprove,
    RegenerationPlanCreate,
)
from ..models.report_recovery import ApprovedBudget
from ..models.report_v3 import CANONICAL_SECTION_KEYS
from ..models.research_artifact import ArtifactType
from ..services.report_context import source_fingerprint
from ..services.report_support_dependencies import plan_targeted_regeneration
from ..services.report_v3_regeneration import (
    ReportV3Error,
    _changes_root_research_input,
    _return_scope_to_plan_mode,
)
from ..services.report_v3_renderer import SECTION_ARTIFACT_OWNER
from ..storage.tables import ReportRegenerationPlanTable



# A rewritten chapter is not one call: the pipeline also spends a few calls per operation
# (outline, comparison table, batched slot repair, claim stance check + recheck, final polish,
# and since Phase B the targeted-rewrite pass; a section rerun also re-polishes the whole report)
# and may repair a chapter once. One call per chapter (the old proposal) ran a normal full
# regeneration out of budget (REPORT_BUDGET_EXHAUSTED) before the last chapters were written.
REGEN_FIXED_CALLS_FULL = 10
REGEN_FIXED_CALLS_SECTION = 14
REGEN_CALLS_PER_SECTION = 2
REGEN_MAX_LOGICAL_CALLS = 48
REGEN_MAX_TRANSPORT_ATTEMPTS = 96
REGEN_MAX_WALL_SECONDS = 1800


def preview_payload_matches(payload_hash: str, request: RegenerationPlanCreate) -> bool:
    payload = request.model_dump(mode="json")
    if payload_hash == source_fingerprint(payload):
        return True
    # Before separate artifact-version binding, section/report previews lacked this
    # optional field. Only accept that exact older payload, never unbound artifacts.
    if request.target_kind != "artifact" and request.artifact_base_version is None:
        payload.pop("artifact_base_version")
        return payload_hash == source_fingerprint(payload)
    return False


def regeneration_budget(rewrite_sections: int, *, full: bool) -> ApprovedBudget:
    """Proposed budget from the number of chapters to rewrite, with a hard cap."""
    sections = max(1, int(rewrite_sections))
    if full:
        # A whole-report plan has no targeted closure (rewrite_sections is empty) but rewrites
        # every chapter: size it from the report's chapters, not from the empty closure.
        sections = max(sections, len(SECTION_ARTIFACT_OWNER))
    fixed = REGEN_FIXED_CALLS_FULL if full else REGEN_FIXED_CALLS_SECTION
    logical = min(REGEN_MAX_LOGICAL_CALLS, fixed + REGEN_CALLS_PER_SECTION * sections)
    return ApprovedBudget(
        max_logical_calls=logical,
        max_transport_attempts=min(REGEN_MAX_TRANSPORT_ATTEMPTS, 2 * logical),
        max_wall_seconds=min(REGEN_MAX_WALL_SECONDS, 240 + 120 * sections),
    )

class ReportRegenerationPlanService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, task_id: str, request: RegenerationPlanCreate) -> RegenerationPlan:
        if _changes_root_research_input(request.feedback):
            _return_scope_to_plan_mode(self.session, task_id)
            raise ReportV3Error(
                "RESEARCH_REPLAN_REQUIRED",
                "feedback changes the approved research scope",
            )
        payload_hash = source_fingerprint(request.model_dump(mode="json"))
        existing = self.session.exec(
            select(ReportRegenerationPlanTable).where(
                ReportRegenerationPlanTable.task_id == task_id,
                ReportRegenerationPlanTable.idempotency_key == request.idempotency_key,
            )
        ).first()
        if existing is not None:
            if not preview_payload_matches(existing.payload_hash, request):
                raise ReportV3Error(
                    "IDEMPOTENCY_CONFLICT",
                    "idempotency key was used for another regeneration plan",
                )
            return RegenerationPlan.model_validate(existing.plan)
        target_section = request.target_key if request.target_kind == "section" else None
        closure = plan_targeted_regeneration(
            target_section=target_section,
            feedback_category=request.feedback_category,
        )
        if request.target_kind == "artifact":
            if request.artifact_base_version is None:
                raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "artifact preview requires its separate base version")
            try:
                artifact_type = ArtifactType(request.target_key)
            except ValueError as exc:
                raise ReportV3Error("ARTIFACT_NOT_FOUND", "artifact target not found", status_code=404) from exc
            # The artifact entry rebuilds one artifact, then renders the entire report.
            # It does not use the section entry's byte-preserving reuse path.
            closure = {
                "owner_artifact_type": artifact_type,
                "artifact_types_to_rebuild": (artifact_type,),
                "rewrite_sections": tuple(CANONICAL_SECTION_KEYS),
                "revalidate_sections": (),
                "reuse_sections": (),
            }
        owner = closure["owner_artifact_type"]
        if request.target_kind == "section" and target_section not in SECTION_ARTIFACT_OWNER:
            raise ReportV3Error("ARTIFACT_NOT_FOUND", "section owner not found", status_code=404)
        plan = RegenerationPlan(
            id=uuid4().hex,
            task_id=task_id,
            base_snapshot_version=request.base_version,
            base_artifact_version=request.artifact_base_version if request.target_kind == "artifact" else None,
            contract_fingerprint=source_fingerprint({"task_id": task_id, "base": request.base_version}),
            target_kind=request.target_kind,
            target_key=request.target_key,
            feedback_id=request.idempotency_key,
            feedback_category=request.feedback_category,
            owner_artifact_type=owner if owner is None or hasattr(owner, "value") else None,
            artifact_types_to_rebuild=tuple(closure["artifact_types_to_rebuild"]),  # type: ignore[arg-type]
            rewrite_sections=tuple(closure["rewrite_sections"]),  # type: ignore[arg-type]
            revalidate_sections=tuple(closure["revalidate_sections"]),  # type: ignore[arg-type]
            reuse_sections=tuple(closure["reuse_sections"]),  # type: ignore[arg-type]
            proposed_budget=regeneration_budget(
                len(closure["rewrite_sections"]),  # type: ignore[arg-type]
                full=request.target_kind != "section",
            ),
            fingerprint="",
            status="proposed",
        )
        plan = plan.model_copy(
            update={
                "fingerprint": source_fingerprint(
                    plan.model_dump(mode="json", exclude={"fingerprint"})
                )
            }
        )
        self.session.add(
            ReportRegenerationPlanTable(
                id=plan.id,
                task_id=task_id,
                idempotency_key=request.idempotency_key,
                payload_hash=payload_hash,
                plan=plan.model_dump(mode="json"),
                status="proposed",
            )
        )
        self.session.commit()
        return plan

    def approve(
        self,
        task_id: str,
        plan_id: str,
        request: RegenerationPlanApprove,
    ) -> RegenerationPlan:
        row = self.session.get(ReportRegenerationPlanTable, plan_id)
        if row is None or row.task_id != task_id:
            raise ReportV3Error("REPORT_SNAPSHOT_NOT_FOUND", "regeneration plan not found", status_code=404)
        plan = RegenerationPlan.model_validate(row.plan)
        if plan.fingerprint != request.expected_fingerprint:
            raise ReportV3Error("VERSION_CONFLICT", "regeneration plan fingerprint is stale")
        if row.status in {"approved", "claimed", "completed"}:
            if request.approved_budget != plan.proposed_budget:
                raise ReportV3Error("VERSION_CONFLICT", "approved budget cannot change on replay")
            return plan
        if row.status != "proposed":
            raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "preview a new plan before approval")
        if request.approved_budget.max_logical_calls < plan.proposed_budget.max_logical_calls:
            raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "approved budget is smaller than the plan")
        approved = plan.model_copy(update={"status": "approved", "proposed_budget": request.approved_budget})
        from .report_budget import persist_grant_in_session

        persist_grant_in_session(
            self.session,
            task_id=task_id,
            plan_version=plan.base_snapshot_version,
            research_fingerprint=approved.fingerprint,
            interrupt_id=None,
            source_request_id=plan.id,
            mode="regeneration",
            max_logical_calls=request.approved_budget.max_logical_calls,
            max_transport_attempts=request.approved_budget.max_transport_attempts,
            max_wall_seconds=request.approved_budget.max_wall_seconds,
            acknowledge_unknown=request.acknowledge_possible_duplicate_charge,
        )
        row.status = "approved"
        row.plan = approved.model_dump(mode="json")
        self.session.add(row)
        self.session.commit()
        return approved

    def claim_for_execution(
        self,
        task_id: str,
        plan_id: str,
        *,
        fingerprint: str,
        idempotency_key: str,
        base_version: int,
    ) -> RegenerationPlan:
        """CAS-claim an approved plan. The same key replays; a different key conflicts."""
        row = self.session.get(ReportRegenerationPlanTable, plan_id)
        if row is None or row.task_id != task_id:
            raise ReportV3Error(
                "REGENERATION_APPROVAL_REQUIRED",
                "regeneration execution requires an approved plan",
            )
        plan = RegenerationPlan.model_validate(row.plan)
        if plan.fingerprint != fingerprint or plan.base_snapshot_version != base_version:
            raise ReportV3Error("VERSION_CONFLICT", "regeneration plan is stale")
        if row.status == "claimed":
            if plan.claimed_idempotency_key == idempotency_key:
                self._activate_plan_grant(plan_id)
                self.session.commit()
                return plan
            raise ReportV3Error(
                "VERSION_CONFLICT",
                "regeneration plan was already claimed",
            )
        if row.status != "approved":
            raise ReportV3Error(
                "REGENERATION_APPROVAL_REQUIRED",
                "regeneration execution requires an approved plan",
            )
        claimed = plan.model_copy(
            update={"status": "claimed", "claimed_idempotency_key": idempotency_key}
        )
        row.status = "claimed"
        row.plan = claimed.model_dump(mode="json")
        self.session.add(row)
        self._activate_plan_grant(plan_id)
        self.session.commit()
        return claimed

    def _activate_plan_grant(self, plan_id: str) -> None:
        """Execution activates the approved regeneration grant. Approval does not."""
        from datetime import datetime, timezone

        from .report_budget import activate_source_grant

        activate_source_grant(self.session, plan_id, datetime.now(timezone.utc))
