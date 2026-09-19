"""PlanService 边界守卫单测。"""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.models.enums import TaskStatus
from mo_api.models.plan import Plan
from mo_api.models.repo_discovery import RepoCandidate
from mo_api.services.plan_service import PlanService
from mo_api.services.state_machine import InvalidTransitionError
from mo_api.storage.repositories import PlanRepository
from mo_api.storage.tables import TaskTable


def test_transition_task_checks_actual_persisted_source(engine) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="task-1",
                goal="x",
                repo_urls=["https://github.com/owner/repo"],
                paper_urls=[],
                output_language="zh",
                permissions={},
                status=TaskStatus.WAITING_USER_APPROVAL.value,
            )
        )
        session.commit()

        service = PlanService(session, graph=object())

        with pytest.raises(InvalidTransitionError, match="expected PLANNING"):
            service._transition_task(
                "task-1",
                TaskStatus.PLANNING,
                TaskStatus.WAITING_USER_APPROVAL,
            )

        row = session.get(TaskTable, "task-1")
        assert row is not None
        assert row.status == TaskStatus.WAITING_USER_APPROVAL.value


def test_replan_rejects_executing_task_without_durable_pause(engine) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="task-executing",
                goal="x",
                repo_urls=["https://github.com/owner/repo"],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status=TaskStatus.EXECUTING.value,
            )
        )
        session.commit()
        service = PlanService(session, graph=object())

        with pytest.raises(
            InvalidTransitionError, match="durable execution pause"
        ):
            service.replan(
                "task-executing",
                "evidence conflict",
            )


def _seed_task_and_plan(
    session: Session,
    *,
    task_id: str,
    candidates: list[RepoCandidate],
    discovery_note: str | None,
) -> None:
    session.add(
        TaskTable(
            id=task_id,
            goal="x",
            repo_urls=[],
            paper_urls=[],
            output_language="zh",
            permissions={},
            status=TaskStatus.WAITING_USER_APPROVAL.value,
        )
    )
    session.commit()
    PlanRepository(session).create(
        plan=Plan(
            id=f"plan-{task_id}",
            task_id=task_id,
            task_summary="s",
            repo_candidates=candidates,
            discovery_note=discovery_note,
        ),
        version=1,
        thread_id=f"{task_id}:v1",
    )


def test_get_repo_candidates_returns_persisted_note_for_nonempty_list(engine) -> None:
    with Session(engine) as session:
        _seed_task_and_plan(
            session,
            task_id="task-note",
            candidates=[
                RepoCandidate(
                    repo_url="https://github.com/o/a",
                    repo_name="o/a",
                    stars=400,
                )
            ],
            discovery_note="已过滤 2 个非工程仓",
        )
        service = PlanService(session, graph=object())
        resp = service.get_repo_candidates("task-note")
        assert resp.discovery_note == "已过滤 2 个非工程仓"
        assert len(resp.candidates) == 1


def test_get_repo_candidates_empty_without_note_uses_fallback(engine) -> None:
    with Session(engine) as session:
        _seed_task_and_plan(
            session,
            task_id="task-empty",
            candidates=[],
            discovery_note=None,
        )
        service = PlanService(session, graph=object())
        resp = service.get_repo_candidates("task-empty")
        assert resp.candidates == []
        assert resp.discovery_note is not None
        assert "尚无候选仓库" in resp.discovery_note


def test_get_repo_candidates_empty_keeps_persisted_note(engine) -> None:
    with Session(engine) as session:
        _seed_task_and_plan(
            session,
            task_id="task-disabled",
            candidates=[],
            discovery_note="自动发现已禁用（REPO_DISCOVERY_ENABLED=false），仅使用用户提供的仓库。",
        )
        service = PlanService(session, graph=object())
        resp = service.get_repo_candidates("task-disabled")
        assert resp.candidates == []
        assert resp.discovery_note is not None
        assert "已禁用" in resp.discovery_note
