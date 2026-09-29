"""ReportContext 聚合单元测试（Phase A）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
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
from mo_api.models.report_seed import ReportSectionSeed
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


def _writing_seed(context: ReportContext, *, moment: datetime) -> ReportSectionSeed:
    return ReportSectionSeed(
        id="seed-written",
        task_id=context.task.task_id,
        section_key="repo_overview",
        node="repo_ingest",
        title="仓库概览",
        narrative_seed="The repository documents one local method.",
        structured_data={"published_on": "2020-05-01", "repo": "local-method"},
        evidence_ids=["e1"],
        warnings=[],
        created_at=moment,
        updated_at=moment,
    )


def test_seed_write_time_does_not_change_research_fingerprint():
    """A one-second seed write does not mint a new research identity."""
    context = make_support_case("evidence-map-only").context.model_copy(deep=True)
    moment = datetime(2026, 9, 24, tzinfo=timezone.utc)
    context.report_seeds = [_writing_seed(context, moment=moment)]
    before = context.source_fingerprint()
    changed = context.model_copy(deep=True)
    seed = changed.report_seeds[0]
    seed.updated_at = (seed.updated_at or seed.created_at) + timedelta(seconds=1)
    assert changed.source_fingerprint() == before
    changed.task.goal = "A genuinely different research question"
    assert changed.source_fingerprint() != before


def test_research_fingerprint_keeps_source_dates_and_drops_execution_noise():
    context = make_support_case("evidence-map-only").context.model_copy(deep=True)
    moment = datetime(2026, 9, 24, tzinfo=timezone.utc)
    context.report_seeds = [
        _writing_seed(context, moment=moment),
        ReportSectionSeed(
            id="seed-exec",
            task_id=context.task.task_id,
            section_key="execution_summary",
            node="report_writer",
            title="执行摘要",
            narrative_seed="已完成节点：repo_ingest。失败节点：无。",
            structured_data={
                "completed_nodes": ["repo_ingest"],
                "failed_nodes": [],
                "event_count": 2,
                "published_on": "2019-01-01",
            },
            evidence_ids=["e1"],
            warnings=["失败节点：无"],
            created_at=moment,
            updated_at=moment,
        ),
    ]
    before = context.source_fingerprint()
    noisy = context.model_copy(deep=True)
    summary = next(seed for seed in noisy.report_seeds if seed.section_key == "execution_summary")
    summary.updated_at = moment + timedelta(seconds=3)
    summary.narrative_seed = "已完成节点：repo_ingest, report_writer。事件 9。"
    summary.structured_data = {
        "completed_nodes": ["repo_ingest", "report_writer", "report_writer"],
        "failed_nodes": ["report_writer"],
        "event_count": 9,
        "published_on": "2019-01-01",
    }
    summary.warnings = ["失败节点：report_writer"]
    assert noisy.source_fingerprint() == before

    dated = context.model_copy(deep=True)
    overview = next(seed for seed in dated.report_seeds if seed.section_key == "repo_overview")
    overview.structured_data = {"published_on": "2021-06-01", "repo": "local-method"}
    assert dated.source_fingerprint() != before

    rewritten = context.model_copy(deep=True)
    rewritten.report_seeds[0].narrative_seed = "A different method narrative"
    assert rewritten.source_fingerprint() != before

    historical = context.model_copy(deep=True)
    historical.report_seeds[0].updated_at = moment + timedelta(seconds=1)
    assert historical.source_fingerprint(version=1) != context.source_fingerprint(version=1)
    assert context.source_fingerprint(version=2) == before
    assert context.report_seeds[0].updated_at == moment
