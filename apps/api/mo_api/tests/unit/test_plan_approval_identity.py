"""Displayed plan identity is checked again in the durable approval transaction."""
from unittest.mock import Mock

import pytest
from sqlmodel import Session

from mo_api.models.plan import ApprovePlanRequest, Plan
from mo_api.services.plan_service import PlanConflictError, PlanService
from mo_api.storage.repositories import PlanRepository
from mo_api.storage.tables import PlanTable, TaskTable


def seed(session):
    session.add(TaskTable(id="identity-task", goal="x", status="WAITING_USER_APPROVAL", research_mode="paper_only"))
    session.commit()
    plan = Plan(id="reviewed-plan", task_id="identity-task", task_summary="reviewed")
    PlanRepository(session).create(plan=plan, version=1, thread_id="identity-task:v1")
    return plan


@pytest.mark.parametrize("replace_during_resume", [False, True])
def test_replacement_before_or_during_approval_cannot_authorize_another_plan(engine, replace_during_resume):
    with Session(engine) as session:
        plan = seed(session)
        def replace(*args, **kwargs):
            with Session(engine) as other:
                PlanRepository(other).create(plan=plan.model_copy(update={"id": "new-plan"}), version=2, thread_id="identity-task:v2")
        graph = Mock()
        if replace_during_resume:
            graph.invoke.side_effect = replace
        else:
            replace()
        with pytest.raises(PlanConflictError, match="计划版本已变化"):
            PlanService(session, graph=graph).approve("identity-task", ApprovePlanRequest(expected_plan_id=plan.id))
        session.expire_all()
        assert session.get(TaskTable, "identity-task").status == "WAITING_USER_APPROVAL"
        assert session.get(PlanTable, plan.id).approved is False
        assert session.get(PlanTable, "new-plan").approved is False
        if not replace_during_resume:
            graph.invoke.assert_not_called()


@pytest.mark.parametrize("bound", [True, False])
def test_matching_plan_and_intentionally_unbound_legacy_approval_only_unlock_execution(engine, bound):
    with Session(engine) as session:
        plan = seed(session)
        edits = ApprovePlanRequest(expected_plan_id=plan.id) if bound else ApprovePlanRequest()
        approved, status = PlanService(session, graph=Mock()).approve("identity-task", edits)
        assert approved.id == plan.id
        assert status.value == "PLAN_APPROVED"
        assert session.get(TaskTable, "identity-task").status == "PLAN_APPROVED"
        assert session.get(PlanTable, plan.id).approved is True


def test_task_state_change_during_resume_cannot_be_overwritten(engine):
    with Session(engine) as session:
        plan = seed(session)
        def change_state(*args, **kwargs):
            with Session(engine) as other:
                row = other.get(TaskTable, "identity-task")
                row.status = "REPLANNING"
                other.add(row)
                other.commit()
        graph = Mock()
        graph.invoke.side_effect = change_state
        with pytest.raises(PlanConflictError):
            PlanService(session, graph=graph).approve("identity-task", ApprovePlanRequest(expected_plan_id=plan.id))
        session.expire_all()
        assert session.get(TaskTable, "identity-task").status == "REPLANNING"
        assert session.get(PlanTable, plan.id).approved is False
