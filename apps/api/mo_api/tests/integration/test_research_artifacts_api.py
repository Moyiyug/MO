from __future__ import annotations

from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlmodel import Session, select

from mo_api.models.enums import EvidenceStrength, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.repo import RepoCard
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService
from mo_api.storage.research_artifact_repository import ArtifactCandidate, ResearchArtifactRepository
from mo_api.storage.tables import (
    EvidenceTable,
    ReportFeedbackTable,
    ReportQualityEvaluationTable,
    ReportSnapshotTable,
    RepoCardTable,
    ResearchArtifactTable,
    ResearchGenerationOperationTable,
    TaskTable,
)


NOW = datetime.now(timezone.utc)
V3_TABLES = (
    ResearchArtifactTable,
    ReportSnapshotTable,
    ReportQualityEvaluationTable,
    ReportFeedbackTable,
    ResearchGenerationOperationTable,
)


def _seed_inputs(session: Session, task_id: str) -> None:
    session.add(TaskTable(id=task_id, goal="Compare methods", repo_urls=["repo:a", "repo:b"], paper_urls=[], output_language="en", template="method_selection", permissions={}, status=TaskStatus.EXECUTING.value, created_at=NOW))
    for card in [
        RepoCard(id=f"{task_id}-r1", task_id=task_id, repo_url="repo:a", repo_name="A", summary="A", project_type="library", evidence_ids=[f"{task_id}-e1"]),
        RepoCard(id=f"{task_id}-r2", task_id=task_id, repo_url="repo:b", repo_name="B", summary="B", project_type="library", evidence_ids=[f"{task_id}-e1"]),
    ]:
        session.add(RepoCardTable(id=card.id, task_id=task_id, repo_url=card.repo_url, card_data=card.model_dump(mode="json")))
    for item in [
        EvidenceItem(id=f"{task_id}-e1", task_id=task_id, source_type=SourceType.REPO_FILE, source_uri="repo:a", quote_or_summary="documented", strength=EvidenceStrength.STRONG, created_at=NOW),
        EvidenceItem(id=f"{task_id}-run", task_id=task_id, source_type=SourceType.RUN_LOG, source_uri="run", quote_or_summary="passed", strength=EvidenceStrength.STRONG, created_at=NOW),
    ]:
        session.add(EvidenceTable(id=item.id, task_id=task_id, source_uri=item.source_uri, locator=item.locator, evidence_data=item.model_dump(mode="json")))
    session.commit()


@pytest_asyncio.fixture
async def seeded_v3_task(engine) -> str:
    task_id = "api-v3-task"
    with Session(engine) as session:
        _seed_inputs(session, task_id)
        await ResearchReportOrchestrationService(
            session,
            allow_legacy_reader_fallback=True,
        ).generate_for_workflow(task_id)
    return task_id


@pytest_asyncio.fixture
async def task_with_two_briefs(engine, seeded_v3_task) -> str:
    with Session(engine) as session:
        repo = ResearchArtifactRepository(session)
        first = repo.get_latest(seeded_v3_task, ArtifactType.RESEARCH_BRIEF)
        payload = first.payload.model_copy(update={"research_question": "Which method is fastest?"})
        repo.create_next(
            ArtifactCandidate(
                task_id=seeded_v3_task, artifact_type=ArtifactType.RESEARCH_BRIEF,
                payload=payload, claims=first.claims, evidence_ids=first.evidence_ids,
                provenance=first.provenance.model_copy(update={"generation_reason": "test-version"}),
                created_at=datetime.now(timezone.utc),
            ),
            expected_base_version=1,
        )
        session.commit()
    return seeded_v3_task


def _v3_counts(engine, task_id: str) -> dict[str, int]:
    with Session(engine) as session:
        return {
            table.__tablename__: len(session.exec(select(table).where(table.task_id == task_id)).all())
            for table in V3_TABLES
        }


@pytest.mark.asyncio
async def test_artifact_gets_do_not_write(client, seeded_v3_task, engine):
    before = _v3_counts(engine, seeded_v3_task)
    responses = [
        await client.get(f"/api/tasks/{seeded_v3_task}/artifacts"),
        await client.get(f"/api/tasks/{seeded_v3_task}/artifacts/research_brief?version=1"),
        await client.get(f"/api/tasks/{seeded_v3_task}/artifacts/research_brief/versions"),
        await client.get(f"/api/tasks/{seeded_v3_task}/report/versions"),
        await client.get(f"/api/tasks/{seeded_v3_task}/report/versions/1"),
        await client.get(f"/api/tasks/{seeded_v3_task}/report/quality"),
    ]
    assert all(response.status_code == 200 for response in responses)
    assert before == _v3_counts(engine, seeded_v3_task)


@pytest.mark.asyncio
async def test_compare_returns_structured_paths(client, task_with_two_briefs):
    response = await client.get(
        f"/api/tasks/{task_with_two_briefs}/artifacts/research_brief/compare"
        "?from_version=1&to_version=2"
    )
    assert response.status_code == 200
    differences = response.json()["differences"]
    assert differences
    assert differences[0]["path"].startswith("payload.")
    assert {item["change_type"] for item in differences} <= {"added", "removed", "changed"}


@pytest.mark.asyncio
async def test_read_routes_return_typed_versions_and_404(client, seeded_v3_task):
    listed = await client.get(f"/api/tasks/{seeded_v3_task}/artifacts")
    assert {item["artifact_type"] for item in listed.json()} == {item.value for item in ArtifactType}
    brief = next(
        item for item in listed.json() if item["artifact_type"] == "research_brief"
    )
    assert brief["available_versions"] == [1]
    assert brief["provenance"]["authoring_source"] == "deterministic_builder"
    assert brief["evidence_coverage"] == {
        "referenced_count": 2,
        "resolved_count": 2,
        "missing_count": 0,
    }
    assert brief["blocker_count"] == 0
    assert brief["current_snapshot_reference"] == {
        "artifact_type": "research_brief",
        "artifact_id": brief["artifact_id"],
        "version": 1,
    }
    versions = await client.get(f"/api/tasks/{seeded_v3_task}/report/versions")
    assert versions.json()[0]["version"] == 1
    quality = await client.get(f"/api/tasks/{seeded_v3_task}/report/quality")
    assert quality.json()["evaluator_version"] == "deterministic-v1"
    missing = await client.get(f"/api/tasks/{seeded_v3_task}/artifacts/research_brief?version=99")
    assert missing.status_code == 404
    assert missing.json()["error"] == "ARTIFACT_NOT_FOUND"
    assert missing.json()["next_action"]
