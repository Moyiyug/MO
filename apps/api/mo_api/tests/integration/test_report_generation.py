"""报告生成与导出集成测试（PRD F-011）。"""

from __future__ import annotations

import asyncio

import pytest
from sqlmodel import Session

from mo_api.models.enums import ClaimLabel
from mo_api.models.report import REPORT_SECTION_KEYS
from mo_api.models.report_operation import ReportGenerationStatus
from mo_api.storage.repositories import (
    ReportGenerationOperationRepository,
    PlanRepository,
    ReportRepository,
    ReportSectionSeedRepository,
)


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
    for _ in range(40):
        resp = await client.get(f"/api/tasks/{task_id}")
        if resp.json()["status"] == "REPORT_DRAFT":
            return
        await asyncio.sleep(0.15)
    pytest.fail("task did not reach REPORT_DRAFT")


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
                json={"approved": True},
            )
            assert resp.status_code == 200
        await asyncio.sleep(0.2)


async def _run_full_execute(client, task_id: str, engine) -> None:
    await _approve_plan_flow(client, task_id)
    exec_resp = await client.post(f"/api/tasks/{task_id}/execute")
    assert exec_resp.status_code == 200
    await _approve_all_waiting_steps(client, task_id, engine)
    await _wait_for_report_draft(client, task_id)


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
        operation = ReportGenerationOperationRepository(session).get(
            f"{created_task_id}:workflow:v2:plan:{plan_row.version}"
        )
    assert operation is not None
    assert operation.status is ReportGenerationStatus.COMPLETED
    assert operation.report_id == workflow_report_id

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
    assert len(report["sections"]) == len(REPORT_SECTION_KEYS)
    section_keys = [s["key"] for s in report["sections"]]
    assert section_keys == REPORT_SECTION_KEYS

    all_labels = {c["label"] for s in report["sections"] for c in s["claims"]}
    assert ClaimLabel.PENDING.value in all_labels
    assert ClaimLabel.INFERENCE.value in all_labels

    assert len(report["pending_warnings"]) >= 1
    pending_sections = [s for s in report["sections"] if s["is_pending"]]
    # v2: recommendation 不再固定 pending（基于对比矩阵生成），pending 段减少
    assert len(pending_sections) >= 1

    repro_section = next(s for s in report["sections"] if s["key"] == "reproducibility")
    assert repro_section["is_pending"] is False
    # Phase 3: 章节润色后不直接包含内部术语；结构化数据保留在 metadata
    assert "structured_markdown" in (repro_section.get("metadata") or {})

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

    confirm_resp = await client.post(
        f"/api/tasks/{created_task_id}/confirm-report"
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == "DONE"

    with Session(engine) as session:
        saved = ReportRepository(session).get_by_task(created_task_id)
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
    assert regen.status_code == 200
    # 重新生成应产生新 id（除非内容完全一致，概率极低）
    # 主要验证端点可用且返回 200
    assert regen.json()["task_id"] == created_task_id
    assert len(regen.json()["sections"]) == len(REPORT_SECTION_KEYS)
