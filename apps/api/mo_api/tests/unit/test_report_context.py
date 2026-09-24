"""ReportContext 聚合单元测试（Phase A）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from sqlmodel import Session

from mo_api.models.enums import (
    ClaimLabel,
    EvidenceStrength,
    SourceType,
    TaskStatus,
)
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.report_context import ReportContext, ReportContextService
from mo_api.storage.repositories import PlanRepository
from mo_api.storage.tables import TaskTable
from mo_api.tests.helpers.report_support_cases import make_support_case


def _seed_task(session: Session, task_id: str) -> None:
    row = TaskTable(
        id=task_id,
        goal="测试目标",
        repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=[],
        output_language="zh",
        template=None,
        permissions={"allow_repo_clone": True},
        status=TaskStatus.REPORT_DRAFT.value,
    )
    session.add(row)
    session.commit()


def test_report_context_builds_task(engine) -> None:
    """context 至少包含 task 信息。"""
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    with Session(engine) as session:
        service = ReportContextService(session)
        ctx = service.build(task_id)

    assert ctx.task.goal == "测试目标"
    assert ctx.task.status is TaskStatus.REPORT_DRAFT


def test_report_context_missing_task(engine) -> None:
    """不存在的 task_id 抛出 ValueError。"""
    with Session(engine) as session:
        service = ReportContextService(session)
        with pytest.raises(ValueError, match="task not found"):
            service.build("nonexistent-id")


def test_report_context_omits_plan_when_absent(engine) -> None:
    """未写入 Plan 时 context.plan 为 None，其它聚合列表仍可用。"""
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    with Session(engine) as session:
        service = ReportContextService(session)
        ctx = service.build(task_id)

    assert ctx.plan is None
    assert ctx.plan_version is None
    assert ctx.plan_approved is False
    assert isinstance(ctx.evidence_items, list)
    assert isinstance(ctx.repo_cards, list)
    assert isinstance(ctx.events, list)


def test_report_context_includes_plan_when_present(engine) -> None:
    """写入 Plan 后 context 应带回 plan、版本和批准标记。"""
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        PlanRepository(session).create(
            plan=Plan(
                id=f"plan-{task_id}",
                task_id=task_id,
                task_summary="已确认研究目标",
                unknowns=["未确认 GPU"],
            ),
            version=2,
            thread_id=f"{task_id}:v2",
            approved=True,
        )

    with Session(engine) as session:
        service = ReportContextService(session)
        ctx = service.build(task_id)

    assert ctx.plan is not None
    assert ctx.plan.task_summary == "已确认研究目标"
    assert ctx.plan.unknowns == ["未确认 GPU"]
    assert ctx.plan_version == 2
    assert ctx.plan_approved is True


def test_repo_card_content_changes_the_fingerprint_and_status_does_not():
    case = make_support_case("evidence-map-only")
    original = case.context.source_fingerprint()
    status_only = case.context.model_copy(deep=True)
    status_only.task.status = TaskStatus.DONE
    assert status_only.source_fingerprint() == original
    changed_card = case.context.model_copy(deep=True)
    changed_card.repo_cards[0].summary = "A different local summary"
    assert changed_card.source_fingerprint() != original
    reordered = case.context.model_copy(deep=True)
    reordered.repo_cards = list(reversed(reordered.repo_cards))
    assert reordered.source_fingerprint() == original
