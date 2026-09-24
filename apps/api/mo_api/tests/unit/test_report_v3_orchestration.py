from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from mo_api.models.enums import EvidenceStrength, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.repo import RepoCard
from mo_api.models.plan import Plan
from mo_api.models.research_artifact import ArtifactType
from mo_api.models.research_generation import GenerationOperationStatus
from mo_api.models.report_v3 import ReportSnapshotStatus
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_v3_renderer import ReportNarrativeRenderer
from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService
from mo_api.services.reader_report_pipeline import ReaderReportPipelineUnavailable
from mo_api.services.research_quality import ReportQualityGate
from mo_api.storage.report_v3_repository import (
    GenerationOperationAmbiguous,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    ResearchGenerationOperationRepository,
)
from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
from mo_api.storage.tables import (
    EvidenceTable,
    ReportQualityEvaluationTable,
    RepoCardTable,
    ResearchArtifactTable,
    PlanTable,
    TaskTable,
)


NOW = datetime.now(timezone.utc)


class _PersistingPipeline:
    def __init__(self, session, *, context, artifacts, operation_key, calls=None, **kwargs):
        del kwargs
        self.session = session
        self.context = context
        self.artifacts = artifacts
        self.operation_key = operation_key
        self.calls = calls

    async def generate(self, task_id):
        if self.calls is not None:
            self.calls.append(
                {
                    "task_id": task_id,
                    "artifact_types": set(self.artifacts),
                    "persisted_types": set(
                        ResearchArtifactRepository(self.session).list_latest_set(task_id)
                    ),
                }
            )
        snapshot = ReportNarrativeRenderer().render(
            task_id=task_id,
            template=self.context.task.template or "research_landscape",
            artifacts=self.artifacts,
            output_language=self.context.task.output_language.value,
        )
        evaluation = ReportQualityGate("deterministic-v1").evaluate(
            task_id=task_id,
            snapshot_id=snapshot.id,
            artifacts=self.artifacts,
            evidence_items=self.context.evidence_items,
            snapshot=snapshot,
            output_language=self.context.task.output_language.value,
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


def _pipeline_factory(calls=None):
    return lambda session, **kwargs: _PersistingPipeline(
        session, calls=calls, **kwargs
    )


def _seed_context(session: Session, task_id: str = "t1") -> None:
    session.add(
        TaskTable(
            id=task_id, goal="Choose a reproducible method", repo_urls=["repo:a", "repo:b"],
            paper_urls=[], output_language="en", template="method_selection",
            permissions={"allow_repo_clone": True}, status=TaskStatus.EXECUTING.value,
            created_at=NOW,
        )
    )
    plan = Plan(
        id=f"{task_id}-plan",
        task_id=task_id,
        task_summary="Approved report workflow",
    )
    session.add(
        PlanTable(
            id=plan.id,
            task_id=task_id,
            version=1,
            thread_id=f"{task_id}:v1",
            plan_data=plan.model_dump(mode="json"),
            approved=True,
            created_at=NOW,
        )
    )
    for card in [
        RepoCard(id="r1", task_id=task_id, repo_url="repo:a", repo_name="A", summary="A", project_type="library", evidence_ids=["e1"]),
        RepoCard(id="r2", task_id=task_id, repo_url="repo:b", repo_name="B", summary="B", project_type="library", evidence_ids=["e1"]),
    ]:
        session.add(RepoCardTable(id=card.id, task_id=task_id, repo_url=card.repo_url, card_data=card.model_dump(mode="json")))
    for item in [
        EvidenceItem(id="e1", task_id=task_id, source_type=SourceType.REPO_FILE, source_uri="repo:a", quote_or_summary="documented", strength=EvidenceStrength.STRONG, created_at=NOW),
        EvidenceItem(id="run1", task_id=task_id, source_type=SourceType.RUN_LOG, source_uri="run", quote_or_summary="passed", strength=EvidenceStrength.STRONG, created_at=NOW),
    ]:
        session.add(EvidenceTable(id=item.id, task_id=task_id, source_uri=item.source_uri, locator=item.locator, evidence_data=item.model_dump(mode="json")))
    session.commit()


@pytest.mark.asyncio
async def test_workflow_persists_one_complete_version_set(engine):
    with Session(engine) as session:
        _seed_context(session)
        snapshot = await ResearchReportOrchestrationService(
            session, reader_pipeline_factory=_pipeline_factory()
        ).generate_for_workflow("t1")
    with Session(engine) as session:
        artifacts = ResearchArtifactRepository(session).list_latest_set("t1")
        assert set(artifacts) == set(ArtifactType)
        assert {item.version for item in artifacts.values()} == {1}
        assert ReportSnapshotRepository(session).get_latest("t1").id == snapshot.id
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
        assert evaluation is not None
        assert snapshot.quality_evaluation_id == evaluation.id


@pytest.mark.asyncio
async def test_resume_reuses_completed_operation_without_rebuilding(engine):
    class CountingRegistry:
        def __init__(self):
            from mo_api.services.artifact_builders import ArtifactBuilderRegistry
            self.delegate = ArtifactBuilderRegistry.deterministic()
            self.calls = 0

        async def build_all_enhanced(self, request):
            self.calls += 1
            return await self.delegate.build_all_enhanced(request)

    registry = CountingRegistry()
    with Session(engine) as session:
        _seed_context(session)
        service = ResearchReportOrchestrationService(
            session,
            builder_registry=registry,
            reader_pipeline_factory=_pipeline_factory(),
        )
        first = await service.generate_for_workflow("t1")
        second = await service.generate_for_workflow("t1")
    assert second.id == first.id
    assert registry.calls == 1
    with Session(engine) as session:
        counts = {
            kind: len(session.exec(select(ResearchArtifactTable).where(ResearchArtifactTable.task_id == "t1").where(ResearchArtifactTable.artifact_type == kind.value)).all())
            for kind in ArtifactType
        }
    assert counts == {kind: 1 for kind in ArtifactType}


@pytest.mark.asyncio
async def test_failure_rolls_back_outputs_and_marks_operation_needs_review(engine):
    class FailingRegistry:
        async def build_all_enhanced(self, request):
            raise RuntimeError("failed at C:\\Users\\Admin\\secret.py api_key=top-secret")

    with Session(engine) as session:
        _seed_context(session)
        context = ReportContextService(session).build("t1")
        operation_key = ResearchReportOrchestrationService.operation_key("t1", context)
        with pytest.raises(RuntimeError):
            await ResearchReportOrchestrationService(session, builder_registry=FailingRegistry()).generate_for_workflow("t1")
    with Session(engine) as session:
        assert session.exec(select(ResearchArtifactTable).where(ResearchArtifactTable.task_id == "t1")).all() == []
        assert session.exec(select(ReportQualityEvaluationTable).where(ReportQualityEvaluationTable.task_id == "t1")).all() == []
        operation = ResearchGenerationOperationRepository(session).get(operation_key)
        assert operation.status is GenerationOperationStatus.NEEDS_REVIEW
        assert "top-secret" not in (operation.error_summary or "")
        assert "Users\\Admin" not in (operation.error_summary or "")


@pytest.mark.asyncio
async def test_ambiguous_prior_attempt_blocks_before_builder(engine):
    class NeverRegistry:
        def __init__(self):
            self.calls = 0

        async def build_all_enhanced(self, request):
            self.calls += 1
            raise AssertionError("must not build")

    registry = NeverRegistry()
    with Session(engine) as session:
        _seed_context(session)
        context = ReportContextService(session).build("t1")
        service = ResearchReportOrchestrationService(session, builder_registry=registry)
        key = service.operation_key("t1", context)
        ResearchGenerationOperationRepository(session).claim(service.new_operation(key, "t1", context))
        session.commit()
        with pytest.raises(GenerationOperationAmbiguous):
            await service.generate_for_workflow("t1")
    assert registry.calls == 0


@pytest.mark.asyncio
async def test_artifacts_are_committed_before_reader_pipeline_starts(engine):
    calls = []
    with Session(engine) as session:
        _seed_context(session)
        await ResearchReportOrchestrationService(
            session,
            reader_pipeline_factory=_pipeline_factory(calls),
        ).generate_for_workflow("t1")
    assert calls == [
        {
            "task_id": "t1",
            "artifact_types": set(ArtifactType),
            "persisted_types": set(ArtifactType),
        }
    ]


@pytest.mark.asyncio
async def test_narrative_restart_reuses_committed_artifacts(engine):
    class CountingRegistry:
        def __init__(self):
            from mo_api.services.artifact_builders import ArtifactBuilderRegistry

            self.delegate = ArtifactBuilderRegistry.deterministic()
            self.calls = 0

        async def build_all_enhanced(self, request):
            self.calls += 1
            return await self.delegate.build_all_enhanced(request)

    class FailOnceFactory:
        def __init__(self):
            self.calls = 0

        def __call__(self, session, **kwargs):
            delegate = _PersistingPipeline(session, **kwargs)
            owner = self

            class Pipeline:
                async def generate(self, task_id):
                    owner.calls += 1
                    if owner.calls == 1:
                        raise RuntimeError("narrative interrupted")
                    return await delegate.generate(task_id)

            return Pipeline()

    registry = CountingRegistry()
    factory = FailOnceFactory()
    with Session(engine) as session:
        _seed_context(session)
        service = ResearchReportOrchestrationService(
            session,
            builder_registry=registry,
            reader_pipeline_factory=factory,
        )
        operation_key = service.operation_key(
            "t1", ReportContextService(session).build("t1")
        )
        with pytest.raises(RuntimeError, match="narrative interrupted"):
            await service.generate_for_workflow("t1")
        assert set(ResearchArtifactRepository(session).list_latest_set("t1")) == set(
            ArtifactType
        )
        # 产物可复用也必须给这次尝试写下终态（问题 2a）：否则读侧只能报 running。
        failed_operation = ResearchGenerationOperationRepository(session).get(
            operation_key
        )
        assert failed_operation.status is GenerationOperationStatus.NEEDS_REVIEW
        assert failed_operation.completed_at is not None
        snapshot = await service.generate_for_workflow("t1")
    assert snapshot.id
    assert registry.calls == 1
    with Session(engine) as session:
        # 复用已提交产物续跑成功后，同一次尝试必须能被提升为 completed。
        resumed_operation = ResearchGenerationOperationRepository(session).get(
            operation_key
        )
        assert resumed_operation.status is GenerationOperationStatus.COMPLETED
        assert resumed_operation.result_snapshot_id is not None
    with Session(engine) as session:
        assert {
            kind: len(
                session.exec(
                    select(ResearchArtifactTable)
                    .where(ResearchArtifactTable.task_id == "t1")
                    .where(
                        ResearchArtifactTable.artifact_type == kind.value
                    )
                ).all()
            )
            for kind in ArtifactType
        } == {kind: 1 for kind in ArtifactType}


@pytest.mark.asyncio
async def test_unavailable_reader_pipeline_fails_closed_without_completing_operation(
    engine,
):
    def unavailable_factory(session, **kwargs):
        raise ReaderReportPipelineUnavailable("missing configured route")

    with Session(engine) as session:
        _seed_context(session)
        context = ReportContextService(session).build("t1")
        key = ResearchReportOrchestrationService.operation_key("t1", context)
        with pytest.raises(ReaderReportPipelineUnavailable):
            await ResearchReportOrchestrationService(
                session,
                reader_pipeline_factory=unavailable_factory,
            ).generate_for_workflow("t1")
        assert ReportSnapshotRepository(session).get_latest("t1") is None
        operation = ResearchGenerationOperationRepository(session).get(key)
    # 失败即收尾：状态不是 completed（未假装成功），但必须留下终态与结束时间，
    # 使读侧不再报告 "running"（问题 2a）。
    assert operation.status is GenerationOperationStatus.NEEDS_REVIEW
    assert operation.result_snapshot_id is None
    assert operation.completed_at is not None


@pytest.mark.asyncio
async def test_legacy_fallback_requires_explicit_opt_in(engine):
    def unavailable_factory(session, **kwargs):
        raise ReaderReportPipelineUnavailable("missing configured route")

    with Session(engine) as session:
        _seed_context(session)
        snapshot = await ResearchReportOrchestrationService(
            session,
            reader_pipeline_factory=unavailable_factory,
            allow_legacy_reader_fallback=True,
        ).generate_for_workflow("t1")
    assert snapshot.reader_ready is False


@pytest.mark.asyncio
async def test_planless_legacy_opt_in_never_constructs_paid_reader_pipeline(engine):
    calls = []

    def forbidden_factory(session, **kwargs):
        calls.append(kwargs)
        raise AssertionError("planless compatibility must not start paid stages")

    with Session(engine) as session:
        _seed_context(session)
        session.delete(session.exec(select(PlanTable)).one())
        session.commit()
        snapshot = await ResearchReportOrchestrationService(
            session,
            reader_pipeline_factory=forbidden_factory,
            allow_legacy_reader_fallback=True,
        ).generate_for_workflow("t1")
    assert calls == []
    assert snapshot.reader_ready is False

