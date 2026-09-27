from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from sqlmodel import Session, func, select

from mo_api.models.enums import TaskStatus
from mo_api.models.report_generation_stage import (
    ReportGenerationStageResult,
    ReportGenerationStageStatus,
)
from mo_api.models.report_v3 import ReportSnapshot, ReportSnapshotProvenance, ReportSnapshotStatus
from mo_api.services.report_service import ReportService
from mo_api.services.report_v3_regeneration import ReportV3Error
from mo_api.storage.report_v3_repository import ReportGenerationStageRepository, ReportSnapshotRepository
from mo_api.storage.tables import ReportSnapshotTable, TaskTable
from mo_api.workflows.nodes import report_writer as report_writer_module


@pytest.mark.asyncio
async def test_report_writer_returns_snapshot_identity(monkeypatch, engine):
    snapshot = ReportSnapshot(
        id="snapshot-1", task_id="t1", version=1, report_template="method_selection",
        artifact_references=[], sections=[], markdown="", status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"),
        created_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr(report_writer_module, "get_context", lambda task_id: object())
    monkeypatch.setattr(report_writer_module, "maybe_skip_node", AsyncMock(return_value=False))
    monkeypatch.setattr(report_writer_module, "publish_node_event", AsyncMock())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    generate = AsyncMock(return_value=snapshot)
    monkeypatch.setattr(
        report_writer_module.ResearchReportOrchestrationService,
        "generate_for_workflow",
        generate,
    )
    result = await report_writer_module.report_writer({"task_id": "t1"})
    assert result == {"report_id": "snapshot-1", "report_snapshot_id": "snapshot-1"}
    generate.assert_awaited_once_with("t1")
    running_event = report_writer_module.publish_node_event.await_args
    assert "结构化科研产物" in running_event.kwargs["input_summary"]
    assert running_event.kwargs["logs"] == ["reader-ready report_writer started"]


@pytest.mark.asyncio
async def test_report_writer_propagates_generation_failure(monkeypatch, engine):
    monkeypatch.setattr(report_writer_module, "get_context", lambda task_id: object())
    monkeypatch.setattr(report_writer_module, "maybe_skip_node", AsyncMock(return_value=False))
    monkeypatch.setattr(report_writer_module, "publish_node_event", AsyncMock())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    monkeypatch.setattr(
        report_writer_module.ResearchReportOrchestrationService,
        "generate_for_workflow",
        AsyncMock(side_effect=RuntimeError("quality pipeline failed")),
    )
    with pytest.raises(RuntimeError, match="quality pipeline failed"):
        await report_writer_module.report_writer({"task_id": "t1"})


def test_old_snapshot_read_does_not_rewrite_the_contract_or_clear_review(engine) -> None:
    now = datetime(2026, 9, 27, tzinfo=timezone.utc)
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="old-task",
                goal="Read the historical report",
                repo_urls=["https://github.com/keras-team/keras"],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={"allow_repo_clone": False},
                status=TaskStatus.REVIEW_REQUIRED.value,
                created_at=now,
            )
        )
        session.add(
            ReportSnapshotTable(
                id="snap-old",
                task_id="old-task",
                version=1,
                schema_version="1.0",
                report_template="method_selection",
                artifact_references=[],
                sections=[],
                markdown="# historical draft",
                pending_warnings=[],
                dependency_warnings=[],
                status="draft",
                provenance={
                    "renderer_name": "legacy",
                    "renderer_version": "1.0",
                    "source_fingerprint": "sha256:old",
                    "generation_reason": "workflow",
                    "model_profile_id": None,
                },
                created_at=now,
                reader_ready=False,
                reader_contract_version=None,
                support_manifest=None,
            )
        )
        ReportGenerationStageRepository(session).claim(
            ReportGenerationStageResult(
                id="stage-old",
                operation_key="old-task:reader",
                task_id="old-task",
                plan_version=2,
                artifact_source_fingerprint="sha256:artifacts",
                stage_name="section_write",
                section_key="experiment_plan",
                input_fingerprint="sha256:experiment",
                prompt_version="section.v1",
                logical_route="report_section",
                model_profile_id="research-writer",
                status=ReportGenerationStageStatus.RUNNING,
                created_at=now,
                updated_at=now,
            )
        )
        ReportGenerationStageRepository(session).mark_needs_review(
            "stage-old",
            error_summary="duplicate json key",
            updated_at=now,
        )
        session.commit()
        loaded = ReportSnapshotRepository(session).get_latest("old-task")
        again = ReportSnapshotRepository(session).get_version("old-task", 1)
        with pytest.raises(ReportV3Error) as caught:
            ReportService(session).confirm_report("old-task", snapshot_version=1)
        session.commit()
        row = session.get(ReportSnapshotTable, "snap-old")
        stage = ReportGenerationStageRepository(session).get("stage-old")
        count = session.exec(
            select(func.count()).select_from(ReportSnapshotTable).where(
                ReportSnapshotTable.task_id == "old-task"
            )
        ).one()

    assert loaded is not None and again is not None
    assert loaded.version == 1
    assert loaded.schema_version == "1.0"
    assert loaded.reader_contract_version is None
    assert loaded.reader_ready is False
    assert loaded.markdown == "# historical draft"
    assert again.markdown == loaded.markdown
    assert caught.value.code in {"GENERATION_NEEDS_REVIEW", "QUALITY_GATE_BLOCKED"}
    assert row is not None
    assert row.reader_contract_version is None
    assert row.status == "draft"
    assert row.version == 1
    assert count == 1
    assert stage is not None
    assert stage.status is ReportGenerationStageStatus.NEEDS_REVIEW


def test_framework_progress_reads_three_gaps_and_does_not_rewrite_them(engine) -> None:
    from mo_api.models.repo import RepoCard
    from mo_api.services.report_progress import ReportProgressService
    from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable
    from mo_api.storage.repositories import RepoCardRepository
    from mo_api.storage.tables import EvidenceTable

    now = datetime(2026, 9, 27, tzinfo=timezone.utc)
    urls = [
        "https://github.com/keras-team/keras",
        "https://github.com/facebookresearch/detectron2",
        "https://github.com/apple-aiml-research/ml-cvnets",
    ]
    stages = {
        name: {"status": "pending"}
        for name in ("ingest", "snapshot", "select", "split", "embed", "index", "card", "publish")
    }
    for name in ("index", "card", "publish"):
        stages[name] = {
            "status": "completed",
            "output_hash": "abc",
            "completed_at": "2026-09-27T00:00:00Z",
        }
    evidence = {
        "source_uri": "web_research_gap",
        "locator": "fetched_pages",
        "quote_or_summary": "调研调用已完成，但没有抓到可引用页面。",
        "strength": "missing",
    }
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="framework-gaps",
                goal="three public training libraries",
                repo_urls=urls,
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=now,
            )
        )
        session.add(
            RepoIngestRecordTable(
                id="ing-framework",
                task_id="framework-gaps",
                plan_version=1,
                source_uri=urls[0],
                canonical_source_uri=urls[0],
                input_config={},
                config_hash="abc",
                stages=stages,
            )
        )
        session.add(
            EvidenceTable(
                id="ev-framework-gap",
                task_id="framework-gaps",
                source_uri="web_research_gap",
                locator="fetched_pages",
                evidence_data=evidence,
                created_at=now,
            )
        )
        session.commit()
        RepoCardRepository(session).create(
            RepoCard(
                id="card-framework",
                task_id="framework-gaps",
                repo_url=urls[0],
                repo_name="keras",
                summary="one card of three",
                primary_language="Python",
            )
        )
        progress = ReportProgressService(session, now=lambda: now).get("framework-gaps")
        stored_stages = session.get(RepoIngestRecordTable, "ing-framework").stages
        stored_evidence = session.get(EvidenceTable, "ev-framework-gap").evidence_data

    assert progress.ingest_note == "早期摄取子阶段没有单独完成记录，已被后续索引导出覆盖。"
    assert progress.literature_note == "调研调用已完成，但没有抓到可引用页面。"
    assert progress.comparison_note == "批准的仓库还没有全部摄取完成，比较先停下来。"
    assert stored_stages["ingest"]["status"] == "pending"
    assert stored_evidence == evidence

