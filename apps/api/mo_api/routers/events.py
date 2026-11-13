"""SSE 事件流与执行控制路由（PRD F-010）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlmodel import Session
from sse_starlette.sse import EventSourceResponse

from ..models.api_errors import responses_using_http_exception
from ..models.enums import TaskStatus
from ..models.events import (
    ExecuteResponse,
    StepApproveRequest,
    StepApproveResponse,
)
from ..models.report_recovery import ExecuteStartRequest
from ..services.event_bus import EventBus, get_event_bus
from ..services.execution_service import (
    ExecutionConflictError,
    ExecutionService,
    get_execution_service,
)
from ..services.state_machine import InvalidTransitionError
from ..services.task_service import TaskNotFoundError
from ..storage.db import get_session
from ..storage.repositories import TaskRepository

router = APIRouter(prefix="/api/tasks", tags=["events"])


def get_bus() -> EventBus:
    return get_event_bus()


def get_executor() -> ExecutionService:
    return get_execution_service()


async def _event_stream(
    task_id: str,
    since: int,
    bus: EventBus,
) -> AsyncIterator[dict[str, str]]:
    queue = bus.subscribe(task_id)
    last_seq = since
    try:
        history = await asyncio.to_thread(bus.list_since, task_id, since)
        for event in history:
            if event.seq > last_seq:
                last_seq = event.seq
                yield {"event": "node", "data": event.model_dump_json()}
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=30.0)
            except asyncio.TimeoutError:
                yield {"event": "ping", "data": "{}"}
                continue
            if event.seq > last_seq:
                last_seq = event.seq
                yield {"event": "node", "data": event.model_dump_json()}
    finally:
        bus.unsubscribe(task_id, queue)


def require_stream_task(
    task_id: str,
    session: Session = Depends(get_session, scope="function"),
) -> None:
    """Check the task before the stream starts, then release the session."""
    try:
        task = TaskRepository(session).get(task_id)
    except PoolTimeout as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "event_service_busy",
                "message": "任务事件服务暂时繁忙，请稍后重试",
            },
            headers={"Retry-After": "2"},
        ) from exc
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")


@router.get("/{task_id}/events")
async def stream_events(
    task_id: str,
    request: Request,
    since: int = Query(0, ge=0),
    _task_checked: None = Depends(require_stream_task),
    bus: EventBus = Depends(get_bus),
) -> EventSourceResponse:
    async def generator() -> AsyncIterator[dict[str, str]]:
        stream = _event_stream(task_id, since, bus)
        try:
            async for item in stream:
                if await request.is_disconnected():
                    break
                yield item
        finally:
            await stream.aclose()

    return EventSourceResponse(generator())


async def start_execution_with_preflight(
    task_id: str,
    payload: ExecuteStartRequest | None,
    session: Session,
    executor: ExecutionService,
) -> TaskStatus:
    """Run the same preflight and start path as POST /execute."""

    # F-005: 执行前检查模型能力与 API 密钥是否就绪
    from ..adapters.model_gateway.gateway import get_model_gateway
    from ..adapters.model_gateway.profiles import get_profile_store
    from ..services.preflight_service import PreflightService

    preflight = PreflightService(get_model_gateway(), get_profile_store())
    preflight_errors = preflight.check_required_model_profiles()

    # 同时检查 git 是否可用（repo_ingest 依赖 git clone）
    git_error = await preflight.check_git_available()
    if git_error:
        preflight_errors.append(git_error)

    task_row = TaskRepository(session).get(task_id)
    if task_row is not None and task_row.permissions.allow_web_search:
        network_code = await preflight.check_research_network()
        if network_code:
            logger.warning(
                "preflight %s: public DNS resolves to a reserved range; "
                "web research will skip pages unless WEB_RESEARCH_ALLOW_PRIVATE_URLS=true",
                network_code,
            )

    if preflight_errors:
        raise HTTPException(
            status_code=409,
            detail={"code": "preflight_failed", "errors": preflight_errors},
        )

    try:
        return await executor.start(task_id, payload)
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ExecutionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/{task_id}/execute",
    response_model=ExecuteResponse,
    responses=responses_using_http_exception(404, 409),
)
async def execute_task(
    task_id: str,
    payload: ExecuteStartRequest | None = None,
    session: Session = Depends(get_session),
    executor: ExecutionService = Depends(get_executor),
) -> ExecuteResponse:
    if TaskRepository(session).get(task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    task_status = await start_execution_with_preflight(task_id, payload, session, executor)
    return ExecuteResponse(task_id=task_id, status=task_status.value)


@router.post(
    "/{task_id}/steps/{step_id}/approve",
    response_model=StepApproveResponse,
    responses=responses_using_http_exception(404, 409),
)
async def approve_step(
    task_id: str,
    step_id: str,
    payload: StepApproveRequest,
    session: Session = Depends(get_session),
    executor: ExecutionService = Depends(get_executor),
) -> StepApproveResponse:
    if TaskRepository(session).get(task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    try:
        await executor.approve_step(task_id, step_id, payload.approved,
                                    interrupt_id=payload.interrupt_id,
                                    approval_fingerprint=payload.approval_fingerprint)
    except ExecutionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    node_status = "resume_pending" if payload.approved else "failed"
    return StepApproveResponse(
        task_id=task_id,
        step_id=step_id,
        status=node_status,
    )
