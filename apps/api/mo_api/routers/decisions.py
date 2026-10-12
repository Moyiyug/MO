"""Signed recovery decisions."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from ..models.decision import DecisionRequest, DecisionResponse
from ..models.problem import PROBLEM_RESPONSES, ProblemError
from ..models.report_recovery import ExecuteStartRequest
from ..services import decision_service
from ..services.decision_service import idempotency_key_for
from ..services.execution_service import ExecutionService
from ..storage.db import get_session
from ..storage.repositories import TaskRepository
from .events import get_executor, start_execution_with_preflight

router = APIRouter(prefix="/api/tasks", tags=["decisions"])


def _problem_from_start(exc: HTTPException) -> ProblemError:
    detail = exc.detail
    if (
        exc.status_code == 409
        and isinstance(detail, dict)
        and detail.get("code") == "preflight_failed"
    ):
        errors = detail.get("errors") if isinstance(detail.get("errors"), list) else []
        return ProblemError(
            409,
            "PREFLIGHT_FAILED",
            "执行预检未通过",
            detail="；".join(str(item) for item in errors) or None,
        )
    message = detail if isinstance(detail, str) else None
    return ProblemError(exc.status_code, "EXECUTION_NOT_STARTED", "执行未能启动", detail=message)


@router.post(
    "/{task_id}/decisions",
    response_model=DecisionResponse,
    responses=PROBLEM_RESPONSES,
)
async def post_decision(
    task_id: str,
    body: DecisionRequest,
    session: Session = Depends(get_session),
    executor: ExecutionService = Depends(get_executor),
) -> DecisionResponse:
    if TaskRepository(session).get(task_id) is None:
        raise ProblemError(404, "TASK_NOT_FOUND", "任务不存在")
    decision = decision_service.decide(session, task_id, body)
    execution_started = False
    context = decision.execution_context
    if body.start_execution and decision.requires_explicit_execute and context is not None:
        payload = ExecuteStartRequest(
            idempotency_key=idempotency_key_for(body) + "-start",
            expected_plan_version=context.expected_plan_version,
            interrupt_id=context.interrupt_id,
            expected_input_fingerprint=context.expected_input_fingerprint,
        )
        try:
            await start_execution_with_preflight(task_id, payload, session, executor)
        except HTTPException as exc:
            raise _problem_from_start(exc) from None
        execution_started = True
    return DecisionResponse(decision=decision, execution_started=execution_started)
