"""Feedback-first targeted and full Report V3 regeneration."""

from __future__ import annotations

import logging

import re
import uuid
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlmodel import Session

from ..adapters.model_gateway import gateway as model_gateway_module
from ..adapters.model_gateway.gateway import ModelGateway
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    FeedbackCategory,
    RegenerationResult,
    RegenerateArtifactRequest,
    ReportFeedback,
    ReportQualitySummary,
    ReportSnapshot,
    ReportSnapshotSummary,
    ReportSnapshotStatus,
    RevisionDirective,
)
from ..models.research_artifact import ArtifactType, AuthoringSource
from ..models.research_generation import GenerationOperationStatus, ResearchGenerationOperation
from ..storage.report_v3_repository import (
    FeedbackIdempotencyConflict,
    GenerationOperationAmbiguous,
    ReportFeedbackRepository,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    ResearchGenerationOperationRepository,
    SnapshotVersionConflict,
)
from ..storage.research_artifact_repository import (
    ArtifactCandidate,
    ArtifactVersionConflict,
    ResearchArtifactRepository,
)
from .artifact_builders import (
    ArtifactBuildRequest,
    ArtifactBuilderRegistry,
    ArtifactModelEnhancer,
    BUILD_ORDER,
    ModelGatewayArtifactEnhancer,
)
from .reader_report_pipeline import ReaderReadyReportPipeline
from .report_context import (
    ReportContextService,
    source_fingerprint,
    stored_artifacts_describe_current_research,
)
from .report_publication import publication_level_for
from .report_v3_renderer import ReportNarrativeRenderer, SECTION_ARTIFACT_OWNER
from .research_quality import ReportQualityGate


class ReportV3Error(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 409,
        issue_codes: list[str] | None = None,
        next_action: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.issue_codes = issue_codes or []
        self.next_action = next_action or _ERROR_NEXT_ACTIONS.get(
            code, "Review the report state and retry the explicit action."
        )


_ERROR_NEXT_ACTIONS = {
    "ARTIFACT_NOT_FOUND": "Generate the complete Report V3 artifact set first.",
    "REPORT_SNAPSHOT_NOT_FOUND": "Generate a Report V3 snapshot first.",
    "ARTIFACT_VALIDATION_FAILED": "Correct the candidate data before retrying.",
    "VERSION_CONFLICT": "Reload the latest version and resubmit feedback against it.",
    "IDEMPOTENCY_CONFLICT": "Reuse the original request or submit a new idempotency key.",
    "FULL_REGENERATION_REQUIRED": "review_full_report_regeneration",
    "RESEARCH_REPLAN_REQUIRED": "review_research_plan",
    "REGENERATION_APPROVAL_REQUIRED": "approve_regeneration_plan",
    "QUALITY_GATE_BLOCKED": "Resolve the listed blocking issues before confirmation.",
    "REPORT_NOT_READY": "Complete the required workflow or review transition first.",
    "GENERATION_NEEDS_REVIEW": "Inspect the prior generation before starting another paid attempt.",
    "REPORT_BUDGET_EXHAUSTED": "approve_report_recovery_budget",
    "REPORT_BUDGET_UNAVAILABLE": "retry_later",
    "MODEL_QUOTA_EXHAUSTED": "top_up_model_account",
    "MODEL_AUTH_FAILED": "fix_model_api_key",
    "REPORT_EVIDENCE_GATE_BLOCKED": "add_evidence_or_narrow_feedback",
    "INVALID_FEEDBACK_CATEGORY": "Use a narrative feedback category on a report section endpoint.",
}


_ROOT_MUTATION_PHRASE_RE = re.compile(
    r"\b(?:change|changing|redefine|redefining|replace|replacing|alter|altering|"
    r"revise|revising|modify|modifying|update|updating|expand|expanding|narrow|"
    r"narrowing|remove|removing|add|adding)\s+(?:only\s+)?(?:the\s+)?(?:current\s+|"
    r"approved\s+)?(?:research\s+question|research\s+scope|scope|source\s+set|"
    r"research\s+sources?|research\s+data\s+sources?|data\s+sources?|"
    r"root\s+constraints?|research\s+constraints?)\b|"
    r"(?:修改|更新|重新界定|重新定义|重定义|更改|替换|调整|扩大|缩小|删除|"
    r"增加|添加)(?:当前|现有|已批准|该|本|的)*(?:研究问题|研究范围|范围|"
    r"来源集合|研究来源|研究数据源|数据源|根约束|研究约束)"
)
_CLAUSE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")
_LOCAL_ENGLISH_NEGATION_RE = re.compile(
    r"(?:\bdo\s+not(?:\s+ever)?|\bdon't(?:\s+ever)?|\bnever|\bwithout)\s*$"
)
_LOCAL_CHINESE_NEGATION_RE = re.compile(
    r"(?:不要|无需|不应(?:该|当)?|请勿|不|别)\s*$"
)
_NARRATIVE_ONLY_FEEDBACK_CATEGORIES: frozenset[FeedbackCategory] = frozenset(
    {"depth", "structure", "examples", "repetition"}
)


_FULL_REPORT_REBUILD_RE = re.compile(
    r"entire report|full report|all canonical sections|整份报告|全部章节|全量重建报告",
    re.IGNORECASE,
)


def _requires_explicit_full_rebuild(feedback: str) -> bool:
    return _FULL_REPORT_REBUILD_RE.search(feedback) is not None


def _return_scope_to_plan_mode(session, task_id: str) -> None:
    """Scope changes return to PlanMode and do not start report rewriting."""
    from ..models.enums import TaskStatus
    from ..storage.repositories import TaskRepository
    from .state_machine import can_transition

    repository = TaskRepository(session)
    task = repository.get(task_id)
    if task is not None and can_transition(task.status, TaskStatus.REPLANNING):
        repository.update_status(task_id, TaskStatus.REPLANNING)


def _changes_root_research_input(feedback: str) -> bool:
    for clause in _CLAUSE_SPLIT_RE.split(feedback.lower()):
        for match in _ROOT_MUTATION_PHRASE_RE.finditer(clause):
            prefix = clause[: match.start()]
            if (
                _LOCAL_ENGLISH_NEGATION_RE.search(prefix)
                or _LOCAL_CHINESE_NEGATION_RE.search(prefix)
            ):
                continue
            return True
    return False


class ResearchReportRegenerationService:
    def __init__(
        self,
        session: Session,
        *,
        builder_registry=None,
        model_gateway: ModelGateway | None = None,
        artifact_enhancer: ArtifactModelEnhancer | None = None,
        renderer: ReportNarrativeRenderer | None = None,
        quality_gate: ReportQualityGate | None = None,
        reader_pipeline_factory=None,
        owner_id: str | None = None,
    ) -> None:
        self.session = session
        if builder_registry is not None:
            self.builder_registry = builder_registry
        else:
            enhancer = artifact_enhancer or ModelGatewayArtifactEnhancer(
                model_gateway or model_gateway_module.get_model_gateway()
            )
            self.builder_registry = ArtifactBuilderRegistry.deterministic(
                enhancer=enhancer
            )
        self.renderer = renderer or ReportNarrativeRenderer()
        self.quality_gate = quality_gate or ReportQualityGate("deterministic-v1")
        self.reader_pipeline_factory = (
            reader_pipeline_factory or ReaderReadyReportPipeline
        )
        self.owner_id = owner_id or uuid.uuid4().hex

    async def regenerate_artifact(
        self,
        task_id: str,
        artifact_type: ArtifactType,
        request: RegenerateArtifactRequest,
        *,
        target_kind: str = "artifact",
        target_key: str | None = None,
    ) -> RegenerationResult:
        target_key = target_key or artifact_type.value
        self._guard_regeneration_entry(
            task_id, request.feedback, target_kind="artifact"
        )
        if request.feedback_category in _NARRATIVE_ONLY_FEEDBACK_CATEGORIES:
            raise ReportV3Error(
                "INVALID_FEEDBACK_CATEGORY",
                "narrative feedback requires a report section target",
                status_code=422,
            )
        reused = self._reuse_feedback(
            task_id, target_kind, target_key, request
        )
        if reused is not None:
            return self._result_for_feedback(
                task_id, artifact_type, reused, request.idempotency_key
            )
        self._reject_if_closure_exceeds_approval(
            task_id, request, target_section=None
        )
        artifact_repo = ResearchArtifactRepository(self.session)
        latest = artifact_repo.get_latest(task_id, artifact_type)
        if latest is None:
            raise ReportV3Error(
                "ARTIFACT_NOT_FOUND", "target artifact not found", status_code=404
            )
        if latest.version != request.base_version:
            raise ReportV3Error("VERSION_CONFLICT", "artifact base version is stale")
        latest_snapshot = ReportSnapshotRepository(self.session).get_latest(task_id)
        if latest_snapshot is not None:
            self._claim_approved_plan(
                task_id, latest_snapshot, request,
                target_kind="artifact", target_key=artifact_type.value,
            )
        snapshot = await self._regenerate(
            task_id=task_id,
            target_types=(artifact_type,),
            request=request,
            target_kind=target_kind,
            target_key=target_key,
            expected_versions={artifact_type: latest.version},
        )
        return self._result_for_feedback(
            task_id, artifact_type, snapshot, request.idempotency_key
        )

    async def regenerate_section(
        self,
        task_id: str,
        section_key: str,
        request: RegenerateArtifactRequest,
    ) -> RegenerationResult:
        artifact_type = SECTION_ARTIFACT_OWNER.get(section_key)
        if artifact_type is None:
            raise ReportV3Error(
                "ARTIFACT_NOT_FOUND", "section owner not found", status_code=404
            )
        self._guard_regeneration_entry(
            task_id, request.feedback, target_kind="section"
        )
        reused = self._reuse_feedback(task_id, "section", section_key, request)
        if reused is not None:
            return self._result_for_feedback(
                task_id, artifact_type, reused, request.idempotency_key
            )
        self._reject_if_closure_exceeds_approval(
            task_id, request, target_section=section_key
        )
        snapshot_repo = ReportSnapshotRepository(self.session)
        base_snapshot = snapshot_repo.get_version(task_id, request.base_version)
        latest_snapshot = snapshot_repo.get_latest(task_id)
        if (
            base_snapshot is None
            or latest_snapshot is None
            or latest_snapshot.version != request.base_version
        ):
            raise ReportV3Error(
                "VERSION_CONFLICT", "report snapshot base version is stale"
            )
        owner_reference = next(
            (
                reference
                for reference in base_snapshot.artifact_references
                if reference.artifact_type is artifact_type
            ),
            None,
        )
        if owner_reference is None:
            raise ReportV3Error(
                "ARTIFACT_NOT_FOUND",
                "section owner artifact is absent from the base report",
                status_code=404,
            )
        artifact_repo = ResearchArtifactRepository(self.session)
        referenced_owner = artifact_repo.get_version(
            task_id, artifact_type, owner_reference.version
        )
        latest_owner = artifact_repo.get_latest(task_id, artifact_type)
        if referenced_owner is None:
            raise ReportV3Error(
                "ARTIFACT_NOT_FOUND",
                "section owner artifact version not found",
                status_code=404,
            )
        owner_version = owner_reference.version
        if (
            referenced_owner.id == owner_reference.artifact_id
            and latest_owner is not None
            and latest_owner.version > owner_reference.version
            and self._only_evidence_refreshes(
                artifact_repo, task_id, artifact_type,
                owner_reference.version, latest_owner.version,
            )
        ):
            # A prior attempt refreshed stale research objects (new evidence) or rebuilt the owner
            # and then failed before writing a report: those versions are not a conflict.
            owner_version = latest_owner.version
        elif (
            referenced_owner.id != owner_reference.artifact_id
            or latest_owner is None
            or latest_owner.id != owner_reference.artifact_id
            or latest_owner.version != owner_reference.version
        ):
            raise ReportV3Error(
                "VERSION_CONFLICT",
                "section owner artifact no longer matches the base report",
            )
        self._claim_approved_plan(
            task_id, base_snapshot, request, target_kind="section", target_key=section_key
        )
        from .report_support_dependencies import (
            CLOSURE_CATEGORIES,
            assemble_regenerated_sections,
            plan_targeted_regeneration,
        )

        closure = plan_targeted_regeneration(
            target_section=section_key,
            feedback_category=request.feedback_category,
            changed_support_ids=self._approved_changed_supports(task_id, request),
            comparison_support_ids=self._approved_changed_supports(task_id, request),
        )
        comparison_closure = (
            request.feedback_category in CLOSURE_CATEGORIES
            and (
                section_key == "method_comparison"
                or set(closure["rewrite_sections"])
                >= {"method_comparison", "conclusion", "decision_path"}
            )
        )
        if (
            request.feedback_category in _NARRATIVE_ONLY_FEEDBACK_CATEGORIES
            and not comparison_closure
        ):
            snapshot = await self._regenerate(
                task_id=task_id,
                target_types=(),
                request=request,
                target_kind="section",
                target_key=section_key,
                expected_versions={},
                result_artifact_type=artifact_type,
            )
        else:
            snapshot = await self._regenerate(
                task_id=task_id,
                target_types=(artifact_type,),
                request=request,
                target_kind="section",
                target_key=section_key,
                expected_versions={artifact_type: owner_version},
            )
        snapshot = self._apply_reuse_bytes(
            base_snapshot,
            snapshot,
            tuple(closure["reuse_sections"]),
            assemble_regenerated_sections,
        )
        return self._result_for_feedback(
            task_id, artifact_type, snapshot, request.idempotency_key
        )

    def _approved_changed_supports(
        self,
        task_id: str,
        request: RegenerateArtifactRequest,
    ) -> tuple[str, ...]:
        plan_id = request.approved_regeneration_plan_id
        if not plan_id:
            return ()
        from ..models.report_regeneration import RegenerationPlan
        from ..storage.tables import ReportRegenerationPlanTable

        row = self.session.get(ReportRegenerationPlanTable, plan_id)
        if row is None or row.task_id != task_id:
            return ()
        approved = RegenerationPlan.model_validate(row.plan)
        return tuple(approved.changed_support_ids)

    def _apply_reuse_bytes(
        self,
        base_snapshot: ReportSnapshot,
        snapshot: ReportSnapshot,
        reuse_sections: tuple[str, ...],
        assemble,
    ) -> ReportSnapshot:
        """Unchanged chapters keep the base snapshot's exact section bytes."""
        if not reuse_sections:
            return snapshot
        previous = {section.key: section.markdown for section in base_snapshot.sections}
        rewritten = {section.key: section.markdown for section in snapshot.sections}
        assembled = assemble(previous, rewritten, reuse_sections)
        updated = [
            section.model_copy(
                update={"markdown": assembled.get(section.key, section.markdown)}
            )
            for section in snapshot.sections
        ]
        if [section.markdown for section in updated] == [
            section.markdown for section in snapshot.sections
        ]:
            return snapshot
        from ..storage.tables import ReportSnapshotTable

        row = self.session.get(ReportSnapshotTable, snapshot.id)
        if row is None:
            return snapshot.model_copy(update={"sections": updated})
        row.sections = [section.model_dump(mode="json") for section in updated]
        self.session.add(row)
        self.session.commit()
        restored = ReportSnapshotRepository(self.session).get_by_id(snapshot.id)
        return restored or snapshot.model_copy(update={"sections": updated})

    def _guard_regeneration_entry(
        self,
        task_id: str,
        feedback: str | None,
        *,
        target_kind: str,
    ) -> None:
        """Scope changes and same-contract full rebuilds stop before paid work."""
        from ..models.enums import TaskStatus
        from ..storage.repositories import TaskRepository

        task = TaskRepository(self.session).get(task_id)
        if task is not None and task.status is TaskStatus.REPLANNING:
            raise ReportV3Error(
                "RESEARCH_REPLAN_REQUIRED",
                "research scope change is waiting for a new plan",
            )
        if feedback and _changes_root_research_input(feedback):
            _return_scope_to_plan_mode(self.session, task_id)
            raise ReportV3Error(
                "RESEARCH_REPLAN_REQUIRED",
                "feedback changes the approved research scope",
            )
        if (
            target_kind != "report"
            and feedback
            and _requires_explicit_full_rebuild(feedback)
        ):
            raise ReportV3Error(
                "FULL_REGENERATION_REQUIRED",
                "same-contract rebuild must use the explicit full report action",
            )

    def _reject_if_closure_exceeds_approval(
        self,
        task_id: str,
        request: RegenerateArtifactRequest,
        *,
        target_section: str | None,
    ) -> None:
        """An approved chapter set cannot grow during execution."""
        plan_id = request.approved_regeneration_plan_id
        if not plan_id:
            return
        from ..models.report_recovery import ApprovedBudget  # noqa: F401
        from .report_regeneration_plan import regeneration_budget
        from ..models.report_regeneration import RegenerationPlan
        from ..services.report_context import source_fingerprint
        from ..services.report_support_dependencies import plan_targeted_regeneration
        from ..storage.tables import ReportRegenerationPlanTable

        row = self.session.get(ReportRegenerationPlanTable, plan_id)
        if row is None or row.task_id != task_id or row.status != "approved":
            raise ReportV3Error(
                "REGENERATION_APPROVAL_REQUIRED",
                "regeneration execution requires an approved plan",
            )
        approved = RegenerationPlan.model_validate(row.plan)
        if (
            request.expected_plan_fingerprint
            and approved.fingerprint != request.expected_plan_fingerprint
        ):
            raise ReportV3Error(
                "VERSION_CONFLICT",
                "approved regeneration plan fingerprint is stale",
            )
        discovered = plan_targeted_regeneration(
            target_section=target_section,
            feedback_category=request.feedback_category,
            changed_support_ids=approved.changed_support_ids,
            comparison_support_ids=approved.changed_support_ids,
        )
        approved_sections = set(approved.rewrite_sections)
        discovered_sections = set(discovered["rewrite_sections"])
        if discovered_sections <= approved_sections:
            return
        candidate = approved.model_copy(
            update={
                "id": uuid.uuid4().hex,
                "status": "proposed",
                "rewrite_sections": tuple(discovered["rewrite_sections"]),
                "revalidate_sections": tuple(discovered["revalidate_sections"]),
                "reuse_sections": tuple(discovered["reuse_sections"]),
                "proposed_budget": regeneration_budget(
                    len(discovered["rewrite_sections"]),
                    full=approved.target_kind != "section",
                ),
                "fingerprint": "",
            }
        )
        candidate = candidate.model_copy(
            update={
                "fingerprint": source_fingerprint(
                    candidate.model_dump(mode="json", exclude={"fingerprint"})
                )
            }
        )
        self.session.add(
            ReportRegenerationPlanTable(
                id=candidate.id,
                task_id=task_id,
                idempotency_key=f"expand-{plan_id}-{candidate.id}",
                payload_hash=candidate.fingerprint,
                plan=candidate.model_dump(mode="json"),
                status="proposed",
            )
        )
        self.session.commit()
        raise ReportV3Error(
            "REGENERATION_APPROVAL_REQUIRED",
            "dependency closure expanded; approve the saved candidate before another call",
        )

    def _result_for_feedback(
        self,
        task_id: str,
        artifact_type: ArtifactType,
        snapshot: ReportSnapshot,
        idempotency_key: str,
    ) -> RegenerationResult:
        feedback = ReportFeedbackRepository(self.session).get_by_idempotency_key(
            task_id, idempotency_key
        )
        evaluation = ReportQualityEvaluationRepository(self.session).get_for_snapshot(
            snapshot.id
        )
        artifact = None
        if feedback is not None and feedback.applied_artifact_version is not None:
            artifact = ResearchArtifactRepository(self.session).get_version(
                task_id, artifact_type, feedback.applied_artifact_version
            )
        if feedback is None or evaluation is None or artifact is None:
            raise ReportV3Error(
                "GENERATION_NEEDS_REVIEW",
                "regeneration result is incomplete",
            )
        return RegenerationResult(
            artifact=artifact,
            snapshot=ReportSnapshotSummary(
                id=snapshot.id,
                task_id=snapshot.task_id,
                version=snapshot.version,
                status=snapshot.status,
                aggregate_score=evaluation.aggregate_score,
                created_at=snapshot.created_at,
            ),
            evaluation=ReportQualitySummary(
                id=evaluation.id,
                snapshot_id=evaluation.snapshot_id,
                evaluator_version=evaluation.evaluator_version,
                aggregate_score=evaluation.aggregate_score,
                is_blocked=evaluation.is_blocked,
                blocking_issue_codes=evaluation.blocking_issue_codes,
            ),
            feedback_id=feedback.id,
        )

    async def regenerate_full(
        self,
        task_id: str,
        request: RegenerateArtifactRequest | None = None,
    ) -> ReportSnapshot:
        self._guard_regeneration_entry(
            task_id,
            None if request is None else request.feedback,
            target_kind="report",
        )
        artifacts = ResearchArtifactRepository(self.session).list_latest_set(task_id)
        if set(artifacts) != set(ArtifactType):
            raise ReportV3Error("ARTIFACT_NOT_FOUND", "complete artifact set not found", status_code=404)
        latest_snapshot = ReportSnapshotRepository(self.session).get_latest(task_id)
        if latest_snapshot is None:
            raise ReportV3Error(
                "REPORT_SNAPSHOT_NOT_FOUND", "report snapshot not found", status_code=404
            )
        if request is None or not request.approved_regeneration_plan_id:
            raise ReportV3Error(
                "REGENERATION_APPROVAL_REQUIRED",
                "full regeneration requires an approved plan",
            )
        if request.base_version != latest_snapshot.version:
            raise ReportV3Error("VERSION_CONFLICT", "report snapshot base version is stale")
        self._claim_approved_plan(task_id, latest_snapshot, request)
        return await self._regenerate(
            task_id=task_id,
            target_types=tuple(ArtifactType),
            request=request,
            target_kind="report",
            target_key="full",
            expected_versions={kind: artifact.version for kind, artifact in artifacts.items()},
        )

    def _claim_approved_plan(
        self, task_id: str, snapshot: ReportSnapshot, request: RegenerateArtifactRequest,
        *, target_kind: str | None = None, target_key: str | None = None,
    ) -> None:
        """V2 execution claims the approved plan. Legacy requests stay on the old protocol."""
        if snapshot.reader_contract_version == "reader-support-v2" and (
            not request.approved_regeneration_plan_id
            or not request.expected_plan_fingerprint
        ):
            raise ReportV3Error(
                "REGENERATION_APPROVAL_REQUIRED",
                "v2 regeneration requires an approved plan",
            )
        if not request.approved_regeneration_plan_id or not request.expected_plan_fingerprint:
            return
        from .report_regeneration_plan import ReportRegenerationPlanService

        if target_kind == "section":
            if request.base_version != snapshot.version:
                raise ReportV3Error("VERSION_CONFLICT", "section base version differs from report")
            self._validate_section_approval(task_id, target_key, request)

        if target_kind == "artifact":
            from ..models.report_regeneration import RegenerationPlan, RegenerationPlanCreate
            from ..storage.tables import ReportRegenerationPlanTable
            from .report_context import source_fingerprint

            row = self.session.get(ReportRegenerationPlanTable, request.approved_regeneration_plan_id)
            if row is None or row.task_id != task_id:
                raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "approved plan not found")
            approved = RegenerationPlan.model_validate(row.plan)
            expected = RegenerationPlanCreate(
                base_version=snapshot.version, target_kind="artifact", target_key=target_key,
                artifact_base_version=request.base_version,
                feedback=request.feedback, feedback_category=request.feedback_category,
                idempotency_key=approved.feedback_id,
            )
            if (approved.target_kind != target_kind or approved.target_key != target_key
                    or approved.base_artifact_version != request.base_version
                    or row.payload_hash != source_fingerprint(expected.model_dump(mode="json"))
                    or set(approved.rewrite_sections) != set(CANONICAL_SECTION_KEYS)
                    or approved.artifact_types_to_rebuild != (ArtifactType(target_key),)):
                # Old previews without an exact artifact closure need a fresh preview and approval.
                raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "artifact request differs from approved plan")

        ReportRegenerationPlanService(self.session).claim_for_execution(
            task_id,
            request.approved_regeneration_plan_id,
            fingerprint=request.expected_plan_fingerprint,
            idempotency_key=request.idempotency_key,
            base_version=snapshot.version,
        )

    def _validate_section_approval(self, task_id, section_key, request):
        """Check the immutable preview input and full section closure without claiming a grant."""
        from ..models.report_regeneration import RegenerationPlan, RegenerationPlanCreate
        from ..storage.tables import ReportRegenerationPlanTable
        from .report_regeneration_plan import preview_payload_matches
        from .report_support_dependencies import plan_targeted_regeneration

        row = self.session.get(ReportRegenerationPlanTable, request.approved_regeneration_plan_id)
        if row is None or row.task_id != task_id:
            raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "approved section plan not found")
        approved = RegenerationPlan.model_validate(row.plan)
        expected = RegenerationPlanCreate(
            base_version=request.base_version, target_kind="section", target_key=section_key,
            feedback=request.feedback, feedback_category=request.feedback_category,
            idempotency_key=approved.feedback_id,
        )
        closure = plan_targeted_regeneration(
            target_section=section_key, feedback_category=request.feedback_category,
            changed_support_ids=approved.changed_support_ids,
            comparison_support_ids=approved.changed_support_ids,
        )
        if (approved.target_kind != "section" or approved.target_key != section_key
                or approved.base_snapshot_version != request.base_version
                or approved.fingerprint != request.expected_plan_fingerprint
                or not preview_payload_matches(row.payload_hash, expected)
                or any(tuple(getattr(approved, field)) != tuple(closure[field]) for field in (
                    "rewrite_sections", "revalidate_sections", "reuse_sections", "artifact_types_to_rebuild"))
                or approved.owner_artifact_type != closure["owner_artifact_type"]):
            raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "section request differs from approved plan")
        return approved

    def _reuse_feedback(
        self,
        task_id: str,
        target_kind: str,
        target_key: str,
        request: RegenerateArtifactRequest,
    ) -> ReportSnapshot | None:
        existing = ReportFeedbackRepository(self.session).get_by_idempotency_key(
            task_id, request.idempotency_key
        )
        if existing is None:
            return None
        if (
            existing.target_kind != target_kind
            or existing.target_key != target_key
            or existing.base_version != request.base_version
            or existing.feedback != request.feedback
            or existing.feedback_category != request.feedback_category
        ):
            raise ReportV3Error(
                "IDEMPOTENCY_CONFLICT", "idempotency key was used for another request"
            )
        if existing.applied_snapshot_version is None:
            raise ReportV3Error(
                "GENERATION_NEEDS_REVIEW", "prior generation did not complete"
            )
        if target_kind == "section":
            original = ReportSnapshotRepository(self.session).get_version(task_id, existing.base_version)
            if original is None:
                raise ReportV3Error("GENERATION_NEEDS_REVIEW", "original report snapshot is missing")
            approval_required = original.reader_contract_version == "reader-support-v2"
            if approval_required or request.approved_regeneration_plan_id or request.expected_plan_fingerprint:
                if not request.approved_regeneration_plan_id or not request.expected_plan_fingerprint:
                    raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "original section approval is required")
                approved = self._validate_section_approval(task_id, target_key, request)
                if (approved.status not in {"claimed", "completed"}
                        or approved.claimed_idempotency_key != request.idempotency_key):
                    raise ReportV3Error("REGENERATION_APPROVAL_REQUIRED", "section receipt belongs to another approval")
            # Successful replay only reads the original immutable result; no plan
            # claim or grant activation is allowed even when latest versions advanced.
        snapshot = ReportSnapshotRepository(self.session).get_version(
            task_id, existing.applied_snapshot_version
        )
        if snapshot is None:
            raise ReportV3Error(
                "GENERATION_NEEDS_REVIEW", "applied snapshot is missing"
            )
        return snapshot

    def _stage_reuse_artifacts(
        self,
        *,
        task_id: str,
        target_kind: str,
        target_types,
        base_version: int | None,
        latest_before,
        artifact_repo: ResearchArtifactRepository,
    ):
        """Artifacts whose cached report stages (outline, other chapters) a section
        regeneration may reuse. Normally the latest set; when evidence refreshes or failed
        attempts added unpublished versions, the set the base report was built from, so the
        outline is reused instead of re-planned (which would need a full-report budget)."""
        if target_kind != "section":
            return None
        base = None
        if base_version is not None:
            snapshot = ReportSnapshotRepository(self.session).get_version(task_id, base_version)
            if snapshot is not None:
                referenced = {}
                for reference in snapshot.artifact_references:
                    artifact = artifact_repo.get_version(
                        task_id, reference.artifact_type, reference.version
                    )
                    if artifact is not None:
                        referenced[reference.artifact_type] = artifact
                if set(referenced) == set(ArtifactType):
                    base = referenced
        drifted = base is not None and latest_before is not None and any(
            latest_before.get(kind) is None or latest_before[kind].id != base[kind].id
            for kind in ArtifactType
        )
        if drifted:
            return base
        return latest_before if target_types else None

    @staticmethod
    def _only_evidence_refreshes(
        artifact_repo: ResearchArtifactRepository,
        task_id: str,
        artifact_type: ArtifactType,
        base_version: int,
        latest_version: int,
    ) -> bool:
        for version in range(base_version + 1, latest_version + 1):
            artifact = artifact_repo.get_version(task_id, artifact_type, version)
            reason = getattr(getattr(artifact, "provenance", None), "generation_reason", "") or ""
            # evidence_refresh:* = stale objects rebuilt from new evidence; feedback:* = an
            # earlier regeneration attempt that never produced a report (the base report is
            # still the latest snapshot, so nothing published references these versions).
            if artifact is None or not reason.startswith(("evidence_refresh:", "feedback:")):
                return False
        return True

    def _refresh_stale_artifacts(
        self,
        *,
        context,
        artifact_repo: ResearchArtifactRepository,
        latest,
        expected_versions: dict[ArtifactType, int],
        feedback_id: str,
    ) -> dict[ArtifactType, int]:
        """Evidence added after the report (e.g. a paper scout) makes the stored research
        objects stale, and the reader pipeline refuses stale objects. Rebuild them
        deterministically (no model calls) from the current context so a targeted section
        regeneration can run; the targeted artifact itself is still rebuilt by the caller."""
        if not latest or set(latest) != set(ArtifactType):
            return expected_versions
        expected_source = context.source_fingerprint()
        stored = {artifact.provenance.source_fingerprint for artifact in latest.values()}
        if stored == {expected_source} or stored_artifacts_describe_current_research(
            context, latest
        ):
            return expected_versions
        candidates = self.builder_registry.build_all(
            ArtifactBuildRequest(context=context, generation_reason="evidence_refresh")
        )
        updated = dict(expected_versions)
        for artifact_type in ArtifactType:
            candidate = candidates.get(artifact_type)
            current = latest.get(artifact_type)
            if candidate is None or current is None:
                continue
            candidate.provenance = candidate.provenance.model_copy(
                update={
                    "authoring_source": AuthoringSource.TARGETED_REGENERATION,
                    "generation_reason": f"evidence_refresh:{feedback_id}",
                }
            )
            candidate = ArtifactCandidate.model_validate(candidate.model_dump(mode="python"))
            created = artifact_repo.create_next(
                candidate, expected_base_version=current.version
            )
            if artifact_type in updated:
                updated[artifact_type] = created.version
        logging.getLogger(__name__).info(
            "refreshed stale research objects before section regeneration",
            extra={"task_id": context.task.task_id},
        )
        return updated

    def _bind_regeneration_grant(self, request: RegenerateArtifactRequest) -> str | None:
        """The three regeneration entries share the approved grant. A new operation does not zero it."""
        plan_id = request.approved_regeneration_plan_id
        if not plan_id:
            return None
        from datetime import datetime, timezone

        from .report_budget import activate_source_grant

        grant_id = activate_source_grant(self.session, plan_id, datetime.now(timezone.utc))
        self.session.commit()
        return grant_id

    def _direct_regeneration_grant(self, task_id: str, target_kind: str,
                                   request: RegenerateArtifactRequest, execution_grant: str | None) -> str | None:
        """A direct (UI) regeneration without a chat plan: the user's click approves a budget sized
        like a plan for this target, instead of borrowing what is left of the research run's grant
        (an old task's execution grant is usually spent, so the rerun failed mid-polish)."""
        if not execution_grant:
            return execution_grant
        try:
            from datetime import datetime, timezone

            from .report_budget import _grant_table, activate_grant_in_session, persist_grant_in_session
            from .report_regeneration_plan import regeneration_budget

            base = self.session.get(_grant_table(), execution_grant)
            if base is None:
                return execution_grant
            budget = regeneration_budget(1, full=target_kind == "report")
            grant_id = persist_grant_in_session(
                self.session, task_id=task_id, plan_version=base.plan_version,
                research_fingerprint=base.research_fingerprint, interrupt_id=None,
                source_request_id=f"direct-regen:{task_id}:{request.idempotency_key}", mode="regeneration",
                max_logical_calls=budget.max_logical_calls, max_transport_attempts=budget.max_transport_attempts,
                max_wall_seconds=budget.max_wall_seconds, acknowledge_unknown=False)
            activate_grant_in_session(self.session, grant_id, datetime.now(timezone.utc))
            self.session.commit()
            return grant_id
        except Exception:  # noqa: BLE001 - keep the old behaviour when the grant tables differ
            logging.getLogger(__name__).warning("DIRECT_REGEN_GRANT_SKIPPED task=%s", task_id, exc_info=True)
            self.session.rollback()
            return execution_grant

    async def _regenerate(
        self,
        *,
        task_id: str,
        target_types: tuple[ArtifactType, ...],
        request: RegenerateArtifactRequest,
        target_kind: str,
        target_key: str,
        expected_versions: dict[ArtifactType, int],
        result_artifact_type: ArtifactType | None = None,
    ) -> ReportSnapshot:
        from .report_budget import bind_generation_grant

        grant_id = self._bind_regeneration_grant(request)
        if not grant_id:
            # Resolve the execution's grant once, before this session writes anything.
            # Looking it up later (inside the reader pipeline) races concurrent writers;
            # a lock there used to read as "no grant" and fail as "budget exhausted".
            from .report_budget import lookup_active_grant_id

            grant_id = lookup_active_grant_id(self.session.get_bind(), task_id)
            grant_id = self._direct_regeneration_grant(task_id, target_kind, request, grant_id)
        with bind_generation_grant(grant_id):
            return await self._regenerate_bound(
                task_id=task_id,
                target_types=target_types,
                request=request,
                target_kind=target_kind,
                target_key=target_key,
                expected_versions=expected_versions,
                result_artifact_type=result_artifact_type,
            )

    async def _regenerate_bound(
        self,
        *,
        task_id: str,
        target_types: tuple[ArtifactType, ...],
        request: RegenerateArtifactRequest,
        target_kind: str,
        target_key: str,
        expected_versions: dict[ArtifactType, int],
        result_artifact_type: ArtifactType | None = None,
    ) -> ReportSnapshot:
        context = ReportContextService(self.session).build(task_id)
        if (
            target_kind == "section"
            and request.feedback_category is not None
            and context.plan_version is None
        ):
            raise ReportV3Error(
                "REPORT_NOT_READY",
                "narrative regeneration requires a reader-ready approved plan",
            )
        fingerprint = source_fingerprint(
            {
                "task_id": task_id,
                "target_kind": target_kind,
                "target_key": target_key,
                "base_version": request.base_version,
                "feedback": request.feedback,
                "feedback_category": request.feedback_category,
                "context": context.source_fingerprint(),
            }
        )
        operation_key = f"{task_id}:regen:{fingerprint.removeprefix('sha256:')}"
        feedback = ReportFeedback(
            id=uuid.uuid4().hex,
            task_id=task_id,
            target_kind=target_kind,
            target_key=target_key,
            base_version=request.base_version,
            feedback=request.feedback,
            feedback_category=request.feedback_category,
            idempotency_key=request.idempotency_key,
            authoring_source=AuthoringSource.USER_REVISION,
            created_at=datetime.now(timezone.utc),
        )
        operation = ResearchGenerationOperation(
            operation_key=operation_key,
            task_id=task_id,
            owner=self.owner_id,
            target_kind=target_kind,
            target_key=target_key,
            base_version=request.base_version,
            input_fingerprint=fingerprint,
            status=GenerationOperationStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
        )
        feedback_repo = ReportFeedbackRepository(self.session)
        operation_repo = ResearchGenerationOperationRepository(self.session)
        try:
            feedback_repo.add(feedback)
            operation_repo.claim(operation)
            self.session.commit()
        except (FeedbackIdempotencyConflict, GenerationOperationAmbiguous) as exc:
            self.session.rollback()
            raise ReportV3Error(
                "IDEMPOTENCY_CONFLICT", "idempotency key already exists"
            ) from exc

        try:
            artifact_repo = ResearchArtifactRepository(self.session)
            reusable_artifacts = artifact_repo.list_latest_set(task_id)
            if target_kind == "section":
                expected_versions = self._refresh_stale_artifacts(
                    context=context,
                    artifact_repo=artifact_repo,
                    latest=reusable_artifacts,
                    expected_versions=expected_versions,
                    feedback_id=feedback.id,
                )
                # The refresh is deterministic and describes the current research, so keep
                # it and release the write lock before any model call: holding it across
                # minutes of LLM work blocks every other writer ("database is locked").
                self.session.commit()
            revision_request = (
                RevisionDirective(
                    target_section=target_key,
                    feedback_category=request.feedback_category or "unspecified",
                    feedback=request.feedback,
                )
                if target_kind == "section"
                else None
            )
            build_request = ArtifactBuildRequest(
                context=context,
                generation_reason="targeted_regeneration",
                revision_request=revision_request,
            )
            if not target_types:
                candidates = {}
            elif set(target_types) == set(ArtifactType) and target_kind == "report":
                # Full report regeneration rewrites the report from unchanged research inputs.
                # Model enhancement of the six artifacts is a research-stage step: re-running it
                # here costs ~6 large calls, changes nothing the report reads (payload/claims are
                # deterministic), and new artifact versions defeat report stage reuse.
                candidates = self.builder_registry.build_all(build_request)
            elif set(target_types) == set(ArtifactType):
                candidates = await self.builder_registry.build_all_enhanced(build_request)
            else:
                artifact_type = target_types[0]
                candidates = {
                    artifact_type: await self.builder_registry.build_one_enhanced(
                        artifact_type, build_request
                    )
                }
            regenerated = {}
            for artifact_type in target_types:
                candidate = candidates[artifact_type]
                current = reusable_artifacts.get(artifact_type) if reusable_artifacts else None
                if target_kind == "report" and current is not None and _same_artifact_content(current, candidate):
                    continue  # unchanged: keep the version so cached report stages stay valid
                candidate.provenance = candidate.provenance.model_copy(
                    update={
                        "authoring_source": AuthoringSource.TARGETED_REGENERATION,
                        "generation_reason": f"feedback:{feedback.id}",
                    }
                )
                candidate = ArtifactCandidate.model_validate(candidate.model_dump(mode="python"))
                regenerated[artifact_type] = artifact_repo.create_next(
                    candidate,
                    expected_base_version=expected_versions[artifact_type],
                )
            artifacts = artifact_repo.list_latest_set(task_id)
            if set(artifacts) != set(ArtifactType):
                raise ReportV3Error("ARTIFACT_NOT_FOUND", "complete artifact set not found")
            latest_snapshot = ReportSnapshotRepository(self.session).get_latest(task_id)
            if latest_snapshot is None:
                raise ReportV3Error("REPORT_SNAPSHOT_NOT_FOUND", "report snapshot not found")
            if context.plan_version is not None:
                pipeline = self.reader_pipeline_factory(
                    self.session,
                    context=context,
                    artifacts=artifacts,
                    operation_key=operation_key,
                    target_section=(
                        target_key if target_kind == "section" else None
                    ),
                    feedback_category=request.feedback_category,
                    feedback=request.feedback,
                    reusable_artifacts=self._stage_reuse_artifacts(
                        task_id=task_id,
                        target_kind=target_kind,
                        target_types=target_types,
                        base_version=request.base_version,
                        latest_before=reusable_artifacts,
                        artifact_repo=artifact_repo,
                    ),
                    expected_snapshot_base_version=(
                        request.base_version
                        if target_kind == "section"
                        else latest_snapshot.version
                    ),
                )
                snapshot = await pipeline.generate(task_id)
            else:
                snapshot = self.renderer.render(
                    task_id=task_id,
                    template=context.task.template or "research_landscape",
                    artifacts=artifacts,
                    output_language=context.task.output_language.value,
                )
                evaluation = self.quality_gate.evaluate(
                    task_id=task_id,
                    snapshot_id=snapshot.id,
                    artifacts=artifacts,
                    evidence_items=context.evidence_items,
                    snapshot=snapshot,
                    output_language=context.task.output_language.value,
                )
                publication_status = (
                    ReportSnapshotStatus.BLOCKED
                    if evaluation.is_blocked
                    else ReportSnapshotStatus.DRAFT
                )
                snapshot = snapshot.model_copy(
                    update={
                        "status": publication_status,
                        "quality_evaluation_id": evaluation.id,
                        "publication_level": publication_level_for(
                            status=publication_status,
                            reader_ready=snapshot.reader_ready,
                        ),
                    }
                )
                snapshot = ReportSnapshotRepository(self.session).create_next(
                    snapshot, expected_base_version=latest_snapshot.version
                )
                ReportQualityEvaluationRepository(self.session).add(evaluation)
            applied_artifact_type = result_artifact_type or (
                target_types[0] if len(target_types) == 1 else None
            )
            applied_artifact_version = (
                artifacts[applied_artifact_type].version
                if applied_artifact_type is not None
                else None
            )
            feedback_repo.mark_applied(
                task_id,
                request.idempotency_key,
                artifact_version=applied_artifact_version,
                snapshot_version=snapshot.version,
            )
            operation_repo.complete(
                operation_key,
                result_artifact_ids=[item.id for item in regenerated.values()],
                result_snapshot_id=snapshot.id,
                completed_at=datetime.now(timezone.utc),
            )
            self.session.commit()
            return snapshot
        except Exception as exc:
            logging.getLogger(__name__).warning("REPORT_REGENERATION_FAILED task=%s", task_id, exc_info=True)
            self.session.rollback()
            try:
                operation_repo.mark_needs_review(
                    operation_key,
                    error_summary=f"{type(exc).__name__}: {exc}",
                    completed_at=datetime.now(timezone.utc),
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            if isinstance(exc, ValidationError):
                raise ReportV3Error(
                    "ARTIFACT_VALIDATION_FAILED",
                    "regenerated artifact failed schema validation",
                    status_code=422,
                ) from exc
            if isinstance(exc, (ArtifactVersionConflict, SnapshotVersionConflict)):
                raise ReportV3Error("VERSION_CONFLICT", "artifact base version is stale") from exc
            if isinstance(exc, ReportV3Error):
                raise
            specific = _specific_generation_failure(exc)
            if specific is not None:
                raise specific from exc
            raise ReportV3Error(
                "GENERATION_NEEDS_REVIEW", "generation failed and requires review"
            ) from exc


def _exception_chain(exc: BaseException):
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _specific_generation_failure(exc: BaseException) -> ReportV3Error | None:
    """Name the two expected stops so the user hears what happened and what to do."""
    from ..adapters.model_gateway.gateway import ACCOUNT_ERROR_COPY, account_error_code

    account = account_error_code(exc)
    if account is not None:
        message, next_action = ACCOUNT_ERROR_COPY[account]
        return ReportV3Error(
            account,
            message + "这次修改没有执行，报告保持原版本。",
            next_action=next_action,
        )
    chain = list(_exception_chain(exc))
    for item in chain:
        if type(item).__name__ == "ReportBudgetExceeded":
            text = str(item).lower()
            if "missing" in text:
                return ReportV3Error(
                    "REPORT_BUDGET_UNAVAILABLE",
                    "这次没有读到该任务已批准的生成预算（可能是系统同时在处理其他请求），"
                    "没有发出任何模型调用，报告保持原版本。",
                    next_action="稍等片刻后重新发起这次修改；若反复出现，请在任务页重新批准报告生成预算。",
                )
            return ReportV3Error(
                "REPORT_BUDGET_EXHAUSTED",
                "该任务已批准的报告生成预算已经用完，这次修改没有执行，报告保持原版本。",
                next_action="在任务页的报告恢复卡片里批准一次新的生成预算后再试，或换一个任务。",
            )
    for item in chain:
        if "evidence ledger gate is blocked" in str(item).lower():
            return ReportV3Error(
                "REPORT_EVIDENCE_GATE_BLOCKED",
                "新写的内容里没有证据支撑的句子比例超过了发布上限，证据核对没有通过，"
                "所以没有生成新版本，报告保持原版本。",
                next_action="可以先补一轮证据再重写这一章，或者把修改要求收窄到已有证据能支撑的内容后重试。",
            )
    return None


def _same_artifact_content(current, candidate) -> bool:
    """Same payload, claims and evidence: a rebuild that would only bump the version."""
    def dump(obj, name):
        value = getattr(obj, name, None)
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        if isinstance(value, list):
            return [v.model_dump(mode="json") if hasattr(v, "model_dump") else v for v in value]
        return value
    same_source = (
        getattr(getattr(current, "provenance", None), "source_fingerprint", None)
        == getattr(getattr(candidate, "provenance", None), "source_fingerprint", None)
    )
    return same_source and all(
        dump(current, name) == dump(candidate, name) for name in ("payload", "claims", "evidence_ids")
    )
