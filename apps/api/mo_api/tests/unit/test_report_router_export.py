"""Export returns the reader snapshot markdown, including a comparison table."""

from sqlmodel import Session

from mo_api.models.enums import TaskStatus
from mo_api.models.report_v3 import (
    QualityDimension,
    QualityDimensionResult,
    ReportQualityEvaluation,
)
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.repositories import TaskRepository
from mo_api.tests.unit.test_reader_report_renderer import (
    _artifacts_with_internal_ids,
    _comparison_table,
    _render,
)
from mo_api.tests.unit.test_report_v3_repository import NOW


def _evaluation(snapshot_id: str, task_id: str) -> ReportQualityEvaluation:
    return ReportQualityEvaluation(
        id=f"q-{snapshot_id}",
        snapshot_id=snapshot_id,
        task_id=task_id,
        evaluator_version="deterministic-v1",
        deterministic_gate_passed=True,
        dimensions=[
            QualityDimensionResult(dimension=item, score=80) for item in QualityDimension
        ],
        aggregate_score=80,
        created_at=NOW,
    )


async def test_export_includes_method_comparison_table(client, created_task_id, engine):
    artifacts = _artifacts_with_internal_ids()
    for artifact in artifacts.values():
        artifact.task_id = created_task_id
    rendered = _render(
        artifacts=artifacts,
        task_id=created_task_id,
        comparison_table=_comparison_table(),
        reader_refs={"e1": "E1", "e-left": "E2", "e-right": "E3", "e-scene": "E4"},
    )
    with Session(engine) as session:
        TaskRepository(session).update_status(created_task_id, TaskStatus.REPORT_DRAFT)
        saved = ReportSnapshotRepository(session).create_next(rendered)
        ReportQualityEvaluationRepository(session).add(_evaluation(saved.id, created_task_id))
        session.commit()

    response = await client.post(f"/api/tasks/{created_task_id}/export")

    assert response.status_code == 200
    assert "| 方法 | 核心思路 |" in response.text
