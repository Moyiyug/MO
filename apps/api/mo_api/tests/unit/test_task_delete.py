"""任务历史硬删除测试（PRD F-013）。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from mo_api.models.task import TaskCreateRequest
from mo_api.services.task_service import TaskDeleteConflictError, TaskService
from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
from mo_api.storage.tables import (
    ComparisonTable,
    EvidenceTable,
    NodeEventTable,
    PlanTable,
    RepoCardTable,
    ReportTable,
    ReportFeedbackTable,
    ReportGenerationStageTable,
    ReportQualityEvaluationTable,
    ReportSnapshotTable,
    ReproducibilityTable,
    ResearchArtifactTable,
    ResearchGenerationOperationTable,
    TaskTable,
)


def _count_by_task(session: Session, table_type, task_id: str) -> int:
    return len(
        session.exec(select(table_type).where(table_type.task_id == task_id)).all()
    )


def test_delete_task_removes_associated_storage(
    engine, valid_task_payload, monkeypatch
) -> None:
    cleanup_calls: list[tuple[str, list[str]]] = []

    def fake_cleanup(task_id: str, plan_thread_ids: list[str]) -> None:
        cleanup_calls.append((task_id, plan_thread_ids))

    monkeypatch.setattr(
        "mo_api.services.task_service.cleanup_deleted_task_runtime",
        fake_cleanup,
    )

    with Session(engine) as session:
        service = TaskService(session)
        task = service.create_task(TaskCreateRequest.model_validate(valid_task_payload))
        now = datetime.now(timezone.utc)

        session.add(
            PlanTable(
                id="plan-delete",
                task_id=task.task_id,
                version=1,
                thread_id=f"{task.task_id}:v1",
                plan_data={},
            )
        )
        session.add(
            NodeEventTable(
                id="event-delete",
                task_id=task.task_id,
                seq=1,
                node="plan_builder",
                status="completed",
                payload={},
            )
        )
        session.add(
            EvidenceTable(
                id="ev-delete",
                task_id=task.task_id,
                source_uri="https://github.com/owner/repo-a",
                evidence_data={},
            )
        )
        session.add(
            RepoCardTable(
                id="repo-card-delete",
                task_id=task.task_id,
                repo_url="https://github.com/owner/repo-a",
                card_data={},
            )
        )
        session.add(
            ComparisonTable(
                id="comparison-delete",
                task_id=task.task_id,
                comparison_data={},
                generated_at=now,
            )
        )
        session.add(
            ReproducibilityTable(
                id="repro-delete",
                task_id=task.task_id,
                report_data={},
                generated_at=now,
            )
        )
        session.add(
            ReportTable(
                id="report-delete",
                task_id=task.task_id,
                report_data={},
                generated_at=now,
            )
        )
        session.add(
            ResearchArtifactTable(
                id="artifact-delete", task_id=task.task_id,
                artifact_type="research_brief", version=1, schema_version="1.0",
                payload={}, claims=[], evidence_ids=[], provenance={}, created_at=now,
            )
        )
        session.add(
            ReportSnapshotTable(
                id="snapshot-delete", task_id=task.task_id, version=1,
                schema_version="1.0", report_template="method_selection",
                artifact_references=[], sections=[], markdown="", status="draft",
                provenance={}, created_at=now,
            )
        )
        session.add(
            ReportQualityEvaluationTable(
                id="quality-delete", snapshot_id="snapshot-delete", task_id=task.task_id,
                evaluator_version="deterministic-v1", evaluation_data={}, created_at=now,
            )
        )
        session.add(
            ReportFeedbackTable(
                id="feedback-delete", task_id=task.task_id, target_kind="report",
                target_key="full", base_version=1, idempotency_key="feedback-delete",
                feedback_data={}, created_at=now,
            )
        )
        session.add(
            ResearchGenerationOperationTable(
                operation_key="operation-delete", task_id=task.task_id,
                owner="worker", target_kind="report", target_key="full",
                input_fingerprint="sha256:test", status="running", started_at=now,
            )
        )
        session.add(
            ReportGenerationStageTable(
                id="stage-delete",
                operation_key="operation-delete",
                task_id=task.task_id,
                plan_version=1,
                artifact_source_fingerprint="sha256:artifacts",
                stage_name="section_narrative",
                section_key="research_landscape",
                input_fingerprint="sha256:input",
                prompt_version="narrative-v1",
                model_profile_id="research-writer",
                status="completed",
                attempt_number=1,
                structured_output={"title": "outline"},
                output_fingerprint="sha256:output",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
        from mo_api.storage.repo_ingest_repository import RepoIngestRepository

        RepoIngestRepository(engine).get_or_create(
            task.task_id,
            1,
            "https://github.com/owner/repo-a",
            {"policy": "full"},
        )

        service.delete_task(task.task_id)

        assert session.get(TaskTable, task.task_id) is None
        for table_type in (
            PlanTable,
            NodeEventTable,
            EvidenceTable,
            RepoCardTable,
            ComparisonTable,
            ReproducibilityTable,
            ReportTable,
            ResearchArtifactTable,
            ReportSnapshotTable,
            ReportQualityEvaluationTable,
            ReportFeedbackTable,
            ResearchGenerationOperationTable,
            ReportGenerationStageTable,
            RepoIngestRecordTable,
        ):
            assert _count_by_task(session, table_type, task.task_id) == 0

    assert cleanup_calls == [(task.task_id, [f"{task.task_id}:v1"])]


def test_delete_all_deletable_tasks_skips_executing(
    engine, valid_task_payload, monkeypatch
) -> None:
    cleanup_calls: list[str] = []

    def fake_cleanup(task_id: str, plan_thread_ids: list[str]) -> None:
        cleanup_calls.append(task_id)

    monkeypatch.setattr(
        "mo_api.services.task_service.cleanup_deleted_task_runtime",
        fake_cleanup,
    )

    with Session(engine) as session:
        service = TaskService(session)
        first = service.create_task(TaskCreateRequest.model_validate(valid_task_payload))
        second = service.create_task(TaskCreateRequest.model_validate(valid_task_payload))
        row = session.get(TaskTable, second.task_id)
        assert row is not None
        row.status = "EXECUTING"
        session.add(row)
        session.commit()

        result = service.delete_all_deletable_tasks()

        assert result.deleted_task_ids == [first.task_id]
        assert result.skipped_task_ids == [second.task_id]
        assert session.get(TaskTable, first.task_id) is None
        assert session.get(TaskTable, second.task_id) is not None

    assert cleanup_calls == [first.task_id]


def test_delete_task_removes_task_dir_ingest_snapshots(
    engine, valid_task_payload, tmp_path, monkeypatch
) -> None:
    from mo_api.config import get_settings
    from mo_api.services.task_service import cleanup_deleted_task_runtime
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    settings = get_settings().model_copy(
        update={
            "chroma_index_dir": str(tmp_path / "chroma"),
            "paper_index_dir": str(tmp_path / "paper"),
            "sandbox_workdir_base": str(tmp_path / "sandbox"),
            "checkpoint_db_path": str(tmp_path / "checkpoints.db"),
            "execute_checkpoint_db_path": str(tmp_path / "execute_checkpoints.db"),
        }
    )
    monkeypatch.setattr("mo_api.services.task_service.get_settings", lambda: settings)

    with Session(engine) as session:
        service = TaskService(session)
        task = service.create_task(TaskCreateRequest.model_validate(valid_task_payload))
        task_id = task.task_id
        RepoIngestRepository(engine).get_or_create(
            task_id, 1, "https://github.com/owner/repo-a", {"policy": "full"}
        )
        snap_dir = tmp_path / "chroma" / task_id / "repo_ingest" / "snapshots"
        snap_dir.mkdir(parents=True)
        (snap_dir / ("ab" * 32 + ".json.gz")).write_bytes(b"snapshot")
        other_dir = tmp_path / "chroma" / "other-task" / "repo_ingest" / "snapshots"
        other_dir.mkdir(parents=True)
        kept = other_dir / ("cd" * 32 + ".json.gz")
        kept.write_bytes(b"keep")

        service.delete_task(task_id)

        assert session.get(TaskTable, task_id) is None
        assert _count_by_task(session, RepoIngestRecordTable, task_id) == 0

    assert not (tmp_path / "chroma" / task_id).exists()
    assert kept.is_file()
    cleanup_deleted_task_runtime("other-task", [], settings)
    assert not other_dir.exists()


async def test_delete_executing_task_still_returns_409(
    client, engine, valid_task_payload, monkeypatch
) -> None:
    monkeypatch.setattr(
        "mo_api.services.task_service.cleanup_deleted_task_runtime",
        lambda task_id, plan_thread_ids: None,
    )
    created = (await client.post("/api/tasks", json=valid_task_payload)).json()
    task_id = created["task_id"]
    with Session(engine) as session:
        row = session.get(TaskTable, task_id)
        assert row is not None
        row.status = "EXECUTING"
        session.add(row)
        session.commit()
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    RepoIngestRepository(engine).get_or_create(
        task_id, 1, "https://github.com/owner/repo-a", {"policy": "full"}
    )

    response = await client.delete(f"/api/tasks/{task_id}")

    assert response.status_code == 409
    assert response.json()["detail"] == "cannot delete executing task"
    with Session(engine) as session:
        assert session.get(TaskTable, task_id) is not None
        assert _count_by_task(session, RepoIngestRecordTable, task_id) == 1
        with pytest.raises(TaskDeleteConflictError, match="cannot delete executing task"):
            TaskService(session).delete_task(task_id)
