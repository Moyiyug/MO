"""Signed recovery decisions."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session

from ..models.decision import DecisionRequest, DecisionResponse
from ..models.problem import PROBLEM_RESPONSES, ProblemError
from ..services import decision_service
from ..storage.db import get_session
from ..storage.repositories import TaskRepository

router = APIRouter(prefix="/api/tasks", tags=["decisions"])


@router.post(
    "/{task_id}/decisions",
    response_model=DecisionResponse,
    responses=PROBLEM_RESPONSES,
)
async def post_decision(
    task_id: str,
    body: DecisionRequest,
    session: Session = Depends(get_session),
) -> DecisionResponse:
    if TaskRepository(session).get(task_id) is None:
        raise ProblemError(404, "TASK_NOT_FOUND", "任务不存在")
    decision = decision_service.decide(session, task_id, body)
    return DecisionResponse(decision=decision, execution_started=False)
