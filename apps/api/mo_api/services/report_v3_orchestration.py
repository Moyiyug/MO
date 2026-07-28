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
from .reader_report_pipeline import (
    ReaderReadyReportPipeline,
    ReaderReportPipelineUnavailable,
)
from .report_context import ReportContext, ReportContextService
from .report_v3_renderer import ReportNarrativeRenderer
from .research_quality import ReportQualityGate


class ResearchReportOrchestrationService:
    def __init__(
        self,
        session: Session,
        *,
        builder_registry=None,
        reader_pipeline_factory=None,
        allow_legacy_reader_fallback: bool = False,
        owner_id: str | None = None,
    ) -> None:
        self.session = session
        self.builder_registry = builder_registry or ArtifactBuilderRegistry.deterministic()
        self.reader_pipeline_factory = (
            reader_pipeline_factory or ReaderReadyReportPipeline
        )
        self.allow_legacy_reader_fallback = allow_legacy_reader_fallback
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

    def _append_legacy_snapshot(
        self,
        *,
        task_id: str,
        context: ReportContext,
        artifacts,
    ) -> ReportSnapshot:
        """Read old planless M14 data without pretending it ran the new pipeline."""

        snapshot = ReportNarrativeRenderer().render(
            task_id=task_id,
            template=context.task.template or "research_landscape",
            artifacts=artifacts,
            output_language=context.task.output_language.value,
        )
        evaluation = ReportQualityGate("deterministic-v1").evaluate(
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
        self.session.commit()
        return snapshot

    async def generate_for_workflow(self, task_id: str) -> ReportSnapshot:
        context = ReportContextService(self.session).build(task_id)
        key = self.operation_key(task_id, context)
        operation_repo = ResearchGenerationOperationRepository(self.session)
        artifact_repo = ResearchArtifactRepository(self.session)
        context_fingerprint = context.source_fingerprint()

        def reusable_artifacts():
            latest = artifact_repo.list_latest_set(task_id)
            if set(latest) != set(ArtifactType):
                return {}
            if any(
                latest[kind].task_id != task_id
                or latest[kind].artifact_type is not kind
                or latest[kind].provenance.source_fingerprint != context_fingerprint
                for kind in ArtifactType
            ):
                return {}
            return latest

        existing = operation_repo.get(key)
        if existing is not None:
            if (
                existing.status is GenerationOperationStatus.COMPLETED
                and existing.input_fingerprint == context_fingerprint
                and existing.result_snapshot_id is not None
            ):
                snapshot = ReportSnapshotRepository(self.session).get_by_id(
                    existing.result_snapshot_id
                )
                if snapshot is not None:
                    return snapshot
            artifacts = reusable_artifacts()
            if not artifacts:
                # An ambiguous artifact-building call has no durable structured
                # boundary from which it can safely resume.
                raise GenerationOperationAmbiguous(key)
        else:
            operation_repo.claim(self.new_operation(key, task_id, context))
            self.session.commit()
            artifacts = {}

        try:
            if not artifacts:
                candidates = await self.builder_registry.build_all_enhanced(
                    ArtifactBuildRequest(
                        context=context, generation_reason="workflow"
                    )
                )
                artifacts = {
                    artifact_type: artifact_repo.create_next(
                        candidates[artifact_type]
                    )
                    for artifact_type in BUILD_ORDER
                }
                # Artifact construction is phase one and is committed before any
                # paid narrative stage can be claimed.
                self.session.commit()
            if context.plan_version is None:
                if not self.allow_legacy_reader_fallback:
                    raise ReaderReportPipelineUnavailable(
                        "Reader-ready generation requires a versioned approved plan"
                    )
                snapshot = self._append_legacy_snapshot(
                    task_id=task_id,
                    context=context,
                    artifacts=artifacts,
                )
            else:
                try:
                    pipeline = self.reader_pipeline_factory(
                        self.session,
                        context=context,
                        artifacts=artifacts,
                        operation_key=key,
                    )
                except ReaderReportPipelineUnavailable:
                    if not self.allow_legacy_reader_fallback:
                        raise
                    snapshot = self._append_legacy_snapshot(
                        task_id=task_id,
                        context=context,
                        artifacts=artifacts,
                    )
                else:
                    snapshot = await pipeline.generate(task_id)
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
            # Once the artifact phase is durable, the stage repository owns
            # narrative ambiguity and allows deterministic resume. Before that
            # boundary, preserve the previous conservative operation guard.
            if not reusable_artifacts():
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
