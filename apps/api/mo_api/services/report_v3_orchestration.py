"""Transactional orchestration for durable Report V3 workflow generation."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlmodel import Session

from ..models.report_v3 import ReportSnapshot, ReportSnapshotStatus
from ..models.research_artifact import ArtifactType
from ..models.research_generation import (
    GenerationOperationStatus,
    ResearchGenerationOperation,
)
from ..storage.report_v3_repository import (
    GenerationOperationAmbiguous,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    ResearchGenerationOperationRepository,
)
from ..storage.research_artifact_repository import ResearchArtifactRepository
from .artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry, BUILD_ORDER
from .report_context import ReportContext, ReportContextService
from .report_v3_renderer import ReportNarrativeRenderer
from .research_quality import ReportQualityGate


class ResearchReportOrchestrationService:
    def __init__(
        self,
        session: Session,
        *,
        builder_registry=None,
        renderer: ReportNarrativeRenderer | None = None,
        quality_gate: ReportQualityGate | None = None,
        owner_id: str | None = None,
    ) -> None:
        self.session = session
        self.builder_registry = builder_registry or ArtifactBuilderRegistry.deterministic()
        self.renderer = renderer or ReportNarrativeRenderer()
        self.quality_gate = quality_gate or ReportQualityGate("deterministic-v1")
        self.owner_id = owner_id or uuid.uuid4().hex

    @staticmethod
    def operation_key(task_id: str, context: ReportContext) -> str:
        return (
            f"{task_id}:workflow:v3:plan:{context.plan_version}:"
            f"{context.source_fingerprint()}"
        )

    def new_operation(
        self, key: str, task_id: str, context: ReportContext,
    ) -> ResearchGenerationOperation:
        return ResearchGenerationOperation(
            operation_key=key,
            task_id=task_id,
            owner=self.owner_id,
            target_kind="report",
            target_key="full",
            base_version=None,
            input_fingerprint=context.source_fingerprint(),
            status=GenerationOperationStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
        )

    async def generate_for_workflow(self, task_id: str) -> ReportSnapshot:
        context = ReportContextService(self.session).build(task_id)
        key = self.operation_key(task_id, context)
        operation_repo = ResearchGenerationOperationRepository(self.session)
        existing = operation_repo.get(key)
        if existing is not None:
            if (
                existing.status is GenerationOperationStatus.COMPLETED
                and existing.input_fingerprint == context.source_fingerprint()
                and existing.result_snapshot_id is not None
            ):
                snapshot = ReportSnapshotRepository(self.session).get_by_id(
                    existing.result_snapshot_id
                )
                if snapshot is not None:
                    return snapshot
            raise GenerationOperationAmbiguous(key)

        operation_repo.claim(self.new_operation(key, task_id, context))
        self.session.commit()

        try:
            candidates = await self.builder_registry.build_all_enhanced(
                ArtifactBuildRequest(context=context, generation_reason="workflow")
            )
            artifact_repo = ResearchArtifactRepository(self.session)
            artifacts = {
                artifact_type: artifact_repo.create_next(candidates[artifact_type])
                for artifact_type in BUILD_ORDER
            }
            template = context.task.template or "research_landscape"
            snapshot = self.renderer.render(
                task_id=task_id,
                template=template,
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
            snapshot = snapshot.model_copy(
                update={
                    "status": (
                        ReportSnapshotStatus.BLOCKED
                        if evaluation.is_blocked
                        else ReportSnapshotStatus.DRAFT
                    ),
                    "quality_evaluation_id": evaluation.id,
                }
            )
            snapshot = ReportSnapshotRepository(self.session).create_next(snapshot)
            ReportQualityEvaluationRepository(self.session).add(evaluation)
            operation_repo.complete(
                key,
                result_artifact_ids=[artifacts[kind].id for kind in ArtifactType],
                result_snapshot_id=snapshot.id,
                completed_at=datetime.now(timezone.utc),
            )
            self.session.commit()
            return snapshot
        except Exception as exc:
            self.session.rollback()
            try:
                operation_repo.mark_needs_review(
                    key,
                    error_summary=f"{type(exc).__name__}: {exc}",
                    completed_at=datetime.now(timezone.utc),
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            raise
