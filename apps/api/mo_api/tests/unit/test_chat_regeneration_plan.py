"""A chapter rewrite approved in chat gets its own chapter-sized regeneration grant, and a
whole-report plan is sized from the report's chapters (its targeted closure is empty)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Session, select

from mo_api.models.enums import TaskStatus
from mo_api.models.report_regeneration import RegenerationPlanCreate
from mo_api.services.agent_research_facade import AgentDomainServiceFacade
from mo_api.services.report_regeneration_plan import (
    ReportRegenerationPlanService,
    regeneration_budget,
)
from mo_api.services.report_v3_renderer import SECTION_ARTIFACT_OWNER
from mo_api.storage.tables import ReportBudgetGrantTable, ReportRegenerationPlanTable, TaskTable

NOW = datetime(2026, 10, 21, tzinfo=timezone.utc)


def _task(session: Session, task_id: str) -> None:
    session.add(TaskTable(
        id=task_id, goal="Compare methods", repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=[], output_language="zh", template="method_selection", permissions={},
        status=TaskStatus.REPORT_DRAFT.value, created_at=NOW,
    ))
    session.commit()


def test_full_plan_is_sized_from_the_report_chapters_not_the_empty_closure(engine) -> None:
    with Session(engine) as session:
        _task(session, "t-full")
        plan = ReportRegenerationPlanService(session).create("t-full", RegenerationPlanCreate(
            base_version=1, target_kind="report", target_key="report",
            feedback="整合新证据，整份报告重新生成", idempotency_key="full-plan-1"))
    assert plan.rewrite_sections == ()
    expected = regeneration_budget(len(SECTION_ARTIFACT_OWNER), full=True)
    assert plan.proposed_budget == expected
    # outline + comparison table + 8 chapters alone are 10 calls; repair/stance/polish need more
    assert plan.proposed_budget.max_logical_calls >= 10 + 4
    assert regeneration_budget(0, full=True) == expected


def test_chat_section_rewrite_records_an_approved_chapter_plan(engine) -> None:
    with Session(engine) as session:
        _task(session, "t-chat")
        facade = AgentDomainServiceFacade(session=session, execution_service=None)
        payload = {"base_version": 1, "feedback": "把这一章写得更具体", "idempotency_key": "chat-key-1234"}
        first = facade._approved_chat_section_plan("t-chat", "gaps_and_contradictions", 1, payload)
        again = facade._approved_chat_section_plan("t-chat", "gaps_and_contradictions", 1, payload)
        assert first == again  # a replayed tool call reuses the plan and its grant
        row = session.get(ReportRegenerationPlanTable, first["approved_regeneration_plan_id"])
        assert row is not None and row.status == "approved"
        assert row.plan["fingerprint"] == first["expected_plan_fingerprint"]
        assert row.plan["proposed_budget"] == regeneration_budget(1, full=False).model_dump(mode="json")
        grants = session.exec(select(ReportBudgetGrantTable).where(ReportBudgetGrantTable.task_id == "t-chat")).all()
        assert len(grants) == 1
        assert grants[0].max_logical_calls == regeneration_budget(1, full=False).max_logical_calls
