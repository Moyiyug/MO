from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from mo_api.models.enums import EvidenceStrength, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.repo import RepoCard
from mo_api.models.research_artifact import ArtifactType
from mo_api.models.research_generation import GenerationOperationStatus
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService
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
    TaskTable,
)


NOW = datetime.now(timezone.utc)


def _seed_context(session: Session, task_id: str = "t1") -> None:
    session.add(
        TaskTable(
            id=task_id, goal="Choose a reproducible method", repo_urls=["repo:a", "repo:b"],
            paper_urls=[], output_language="en", template="method_selection",
            permissions={"allow_repo_clone": True}, status=TaskStatus.EXECUTING.value,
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
        snapshot = await ResearchReportOrchestrationService(session).generate_for_workflow("t1")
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
        service = ResearchReportOrchestrationService(session, builder_registry=registry)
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

