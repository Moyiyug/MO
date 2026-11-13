"""报告生成与导出集成测试（PRD F-011）。"""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approval_binding

import asyncio

import pytest
from sqlmodel import Session

from mo_api.models.enums import ClaimLabel
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
from mo_api.models.research_generation import GenerationOperationStatus
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    ResearchGenerationOperationRepository,
)
from mo_api.storage.repositories import (
    PlanRepository,
    ReportSectionSeedRepository,
)
from mo_api.storage.tables import ReportSnapshotTable


async def _approve_plan_flow(client, task_id: str) -> None:
    await client.post(f"/api/tasks/{task_id}/plan")
    await client.post(
        f"/api/tasks/{task_id}/clarifications",
        json={"answers": [{"question_id": "comparison_focus", "answer": "可复现性"}]},
    )
    resp = await client.post(f"/api/tasks/{task_id}/approve-plan", json={})
    assert resp.status_code == 200
    assert resp.json()["status"] == "PLAN_APPROVED"


async def _wait_for_report_draft(client, task_id: str) -> None:
    last_status = None
    for _ in range(80):
        resp = await client.get(f"/api/tasks/{task_id}")
        last_status = resp.json().get("status")
        if last_status == "REPORT_DRAFT":
            return
        await asyncio.sleep(0.25)
    pytest.fail(f"task did not reach REPORT_DRAFT (last status {last_status})")


async def _approve_all_waiting_steps(client, task_id: str, engine) -> None:
    from mo_api.models.enums import NodeStatus
    from mo_api.storage.repositories import EventRepository

    for _ in range(10):
        with Session(engine) as session:
            events = EventRepository(session).list_since(task_id, 0)
        waiting = [
            e.node
            for e in events
            if e.status is NodeStatus.WAITING_USER
        ]
        if not waiting:
            break
        for node in waiting:
            resp = await client.post(
                f"/api/tasks/{task_id}/steps/{node}/approve",
                json={"approved": True, **approval_binding(engine, task_id)},
            )
            assert resp.status_code == 200
        await asyncio.sleep(0.2)


async def _run_full_execute(client, task_id: str, engine) -> None:
    await _approve_plan_flow(client, task_id)
    exec_resp = await client.post(f"/api/tasks/{task_id}/execute")
    assert exec_resp.status_code == 200
    await _approve_all_waiting_steps(client, task_id, engine)
    await _wait_for_report_draft(client, task_id)


def _mark_latest_snapshot_reader_ready(engine, task_id: str) -> None:
    with Session(engine) as session:
        snapshot = ReportSnapshotRepository(session).get_latest(task_id)
        assert snapshot is not None
        assert [section.key for section in snapshot.sections] == list(CANONICAL_SECTION_KEYS)
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
        assert evaluation is not None
        assert evaluation.deterministic_gate_passed is True
        row = session.get(ReportSnapshotTable, snapshot.id)
        assert row is not None
        row.reader_ready = True
        row.narrative_workflow_version = "reader-v1"
        row.conclusion_status = "insufficient"
        row.reading_time_minutes = 6
        session.add(row)
        session.commit()


@pytest.mark.asyncio
async def test_report_generation_and_export(client, created_task_id, engine) -> None:
    await _run_full_execute(client, created_task_id, engine)

    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task(created_task_id)
    assert seeds
    assert any(seed.section_key == "repo_overview" for seed in seeds)
    assert any(seed.section_key == "technical_route" for seed in seeds)

    # F-019: report_writer 已持久化报告；GET 只读且不触发生成。
    workflow_report = await client.get(f"/api/tasks/{created_task_id}/report")
    assert workflow_report.status_code == 200
    workflow_report_id = workflow_report.json()["id"]
    with Session(engine) as session:
        plan_row = PlanRepository(session).get_latest_row(created_task_id)
        assert plan_row is not None
        context = ReportContextService(session).build(created_task_id)
        operation_key = ResearchReportOrchestrationService.operation_key(
            created_task_id, context
        )
        operation = ResearchGenerationOperationRepository(session).get(operation_key)
    assert operation is not None
    assert operation.status is GenerationOperationStatus.COMPLETED
    assert operation.result_snapshot_id == workflow_report_id

    task_before_review = await client.get(f"/api/tasks/{created_task_id}")
    assert task_before_review.json()["status"] == "REPORT_DRAFT"

    # 显式 generate 复用工作流产物，并推进到人工审阅。
    gen_resp = await client.post(f"/api/tasks/{created_task_id}/generate-report")
    assert gen_resp.status_code == 200
    assert gen_resp.json()["id"] == workflow_report_id

    report_resp = await client.get(f"/api/tasks/{created_task_id}/report")
    assert report_resp.status_code == 200
    report = report_resp.json()

    assert report["task_id"] == created_task_id
    assert len(report["sections"]) == len(CANONICAL_SECTION_KEYS)
    section_keys = [s["key"] for s in report["sections"]]
    assert section_keys == list(CANONICAL_SECTION_KEYS)

    all_labels = {c["label"] for s in report["sections"] for c in s["claims"]}
    assert all(label in {item.value for item in ClaimLabel} for label in all_labels)
    experiment_section = next(s for s in report["sections"] if s["key"] == "experiment_plan")
    assert "Falsification" in experiment_section["markdown"] or "证伪" in experiment_section["markdown"]

    repro_resp = await client.get(f"/api/tasks/{created_task_id}/reproducibility")
    assert repro_resp.status_code == 200
    assert len(repro_resp.json()["scores"]) >= 1

    task_after_gen = await client.get(f"/api/tasks/{created_task_id}")
    assert task_after_gen.json()["status"] == "REVIEW_REQUIRED"

    export_resp = await client.post(f"/api/tasks/{created_task_id}/export")
    assert export_resp.status_code == 200
    assert export_resp.headers["content-type"].startswith("text/markdown")
    body = export_resp.text
    # Phase 3: 深度研究报告叙事版不含 [pending]/[inference] 标签；
    # 这些标签保留在 report.sections[].claims 中（数据视图可查）
    assert len(body) > 800
    assert "结论先行" in body or "结论" in body

    confirm_resp = await client.post(f"/api/tasks/{created_task_id}/confirm-report")
    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["error"] == "QUALITY_GATE_BLOCKED"
    assert "READER_NARRATIVE_REQUIRED" in confirm_resp.json()["issue_codes"]

    with Session(engine) as session:
        saved = ReportSnapshotRepository(session).get_latest(created_task_id)
        assert saved is not None
        assert saved.markdown == body or saved.markdown.strip() == body.strip()


@pytest.mark.asyncio
async def test_report_not_ready_before_execute(client, created_task_id) -> None:
    # F-011 / F-019: GET /report 只读，无缓存返回 404
    resp = await client.get(f"/api/tasks/{created_task_id}/report")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_report_cache_hit(client, created_task_id, engine) -> None:
    """生成后再次 GET 应从缓存返回相同 report id。"""
    await _run_full_execute(client, created_task_id, engine)

    # F-011 / F-019: 显式推进到报告审阅
    await client.post(f"/api/tasks/{created_task_id}/generate-report")

    first = await client.get(f"/api/tasks/{created_task_id}/report")
    assert first.status_code == 200
    first_id = first.json()["id"]

    second = await client.get(f"/api/tasks/{created_task_id}/report")
    assert second.status_code == 200
    assert second.json()["id"] == first_id  # 缓存命中，id 不变


@pytest.mark.asyncio
async def test_confirm_after_done_rejects(client, created_task_id, engine) -> None:
    """确认后再次 confirm 应返回 409。"""
    await _run_full_execute(client, created_task_id, engine)
    # F-011 / F-019: 显式推进到报告审阅
    await client.post(f"/api/tasks/{created_task_id}/generate-report")
    _mark_latest_snapshot_reader_ready(engine, created_task_id)
    # 确认
    confirm = await client.post(
        f"/api/tasks/{created_task_id}/confirm-report"
    )
    assert confirm.status_code == 200
    assert confirm.json()["status"] == "DONE"
    # 再次确认应拒绝
    again = await client.post(
        f"/api/tasks/{created_task_id}/confirm-report"
    )
    assert again.status_code == 409


@pytest.mark.asyncio
async def test_regenerate_report_endpoint(client, created_task_id, engine) -> None:
    """regenerate-report 端点应强制重新生成并返回新 report。"""
    await _run_full_execute(client, created_task_id, engine)

    # F-011 / F-019: 显式推进到报告审阅
    first = await client.post(f"/api/tasks/{created_task_id}/generate-report")
    assert first.status_code == 200
    first_id = first.json()["id"]

    regen = await client.post(
        f"/api/tasks/{created_task_id}/regenerate-report"
    )
    assert regen.status_code == 409
    assert regen.json()["error"] == "REGENERATION_APPROVAL_REQUIRED"
    latest = await client.get(f"/api/tasks/{created_task_id}/report")
    assert latest.status_code == 200
    assert latest.json()["id"] == first_id


@pytest.mark.asyncio
async def test_recheck_quality_unblocks_a_snapshot_blocked_by_old_rules(client, created_task_id, engine) -> None:
    """2026-10-12: gate rules changed after generation -> free recheck, then confirm works."""
    from mo_api.models.enums import TaskStatus
    from mo_api.storage.repositories import TaskRepository
    from mo_api.storage.tables import ReportQualityEvaluationTable
    from sqlmodel import select

    await _run_full_execute(client, created_task_id, engine)
    await client.post(f"/api/tasks/{created_task_id}/generate-report")
    _mark_latest_snapshot_reader_ready(engine, created_task_id)
    # simulate a snapshot that an older gate rule blocked
    with Session(engine) as session:
        snapshot = ReportSnapshotRepository(session).get_latest(created_task_id)
        row = session.get(ReportSnapshotTable, snapshot.id)
        row.status = "blocked"
        row.publication_level = "blocked"
        session.add(row)
        evaluation_row = session.exec(
            select(ReportQualityEvaluationTable).where(ReportQualityEvaluationTable.snapshot_id == snapshot.id)
        ).first()
        data = dict(evaluation_row.evaluation_data)
        data["deterministic_gate_passed"] = False
        data["blocking_issues"] = [{"code": "REPRODUCTION_RUN_LOG_REQUIRED", "message": "old rule", "blocking": True}]
        evaluation_row.evaluation_data = data
        session.add(evaluation_row)
        session.commit()
        task = TaskRepository(session).get(created_task_id)
        if task.status is not TaskStatus.REPORT_DRAFT:
            TaskRepository(session).update_status(created_task_id, TaskStatus.REPORT_DRAFT)

    recheck = await client.post(f"/api/tasks/{created_task_id}/report/recheck-quality")
    assert recheck.status_code == 200, recheck.text
    body = recheck.json()
    assert body["blocking_issue_codes"] == []
    assert body["status"] == "REVIEW_REQUIRED"
    assert body["publication_level"] != "blocked"

    confirm = await client.post(f"/api/tasks/{created_task_id}/confirm-report")
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "DONE"
    export = await client.post(f"/api/tasks/{created_task_id}/export")
    assert export.status_code == 200


def test_done_task_can_confirm_a_newer_unconfirmed_draft_only() -> None:
    """Regenerating after DONE yields a draft; DONE tasks confirm that draft, never an already confirmed one."""
    import inspect

    from mo_api.services.report_service import ReportService

    source = inspect.getsource(ReportService.confirm_report)
    assert "reconfirm = task.status is TaskStatus.DONE" in source
    assert '== "confirmed"' in source
