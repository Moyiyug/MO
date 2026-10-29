"""Typed Agent conversation HTTP and SSE API (PRD F-016/F-017)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sse_starlette.sse import EventSourceResponse

from ..models.agent import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    Conversation,
    ConversationCreateRequest,
    ConversationPage,
    MessageAcceptedResponse,
    MessageCreateRequest,
    MessagePage,
)
from ..services.conversation_event_bus import ConversationEventBus
from ..services.conversation_service import (
    AgentConversationError,
    ConversationService,
    get_conversation_service,
)
from ..storage.agent_repository import (
    ActiveTurnConflict,
    AgentRecordNotFound,
    ApprovalDecisionConflict,
    MessageIdempotencyConflict,
)

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def get_conversation_service_dependency() -> ConversationService:
    return get_conversation_service()


def _raise_api_error(exc: Exception) -> None:
    if isinstance(exc, AgentRecordNotFound):
        raise AgentConversationError(
            status_code=404,
            code="CONVERSATION_NOT_FOUND",
            message="Conversation not found",
            resolution="Select an existing conversation",
            retryable=False,
        ) from exc
    if isinstance(exc, MessageIdempotencyConflict):
        code = "IDEMPOTENCY_CONFLICT"
        resolution = "Use a new idempotency key for different message content"
    elif isinstance(exc, ActiveTurnConflict):
        code = "TURN_ALREADY_RUNNING"
        resolution = "Wait for the active turn or resolve its user action"
    else:
        code = "APPROVAL_CONFLICT"
        resolution = "Reload the approval and use a new decision key if unresolved"
    raise AgentConversationError(
        status_code=409,
        code=code,
        message="The conversation action conflicts with persisted state",
        resolution=resolution,
        retryable=False,
    ) from exc


@router.post("", response_model=Conversation, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreateRequest,
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> Conversation:
    return service.create(payload)


@router.get("", response_model=ConversationPage)
def list_conversations(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: int | None = Query(default=None, ge=0),
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> ConversationPage:
    return service.list(
        limit=limit, cursor=str(cursor) if cursor is not None else None
    )


@router.get("/{conversation_id}", response_model=Conversation)
def get_conversation(
    conversation_id: str,
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> Conversation:
    try:
        return service.get(conversation_id)
    except AgentRecordNotFound as exc:
        _raise_api_error(exc)
        raise AssertionError("unreachable")


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_conversation(
    conversation_id: str,
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> Response:
    try:
        service.archive(conversation_id)
    except (AgentRecordNotFound, ActiveTurnConflict) as exc:
        _raise_api_error(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{conversation_id}/messages", response_model=MessagePage)
def list_messages(
    conversation_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: int | None = Query(default=None, ge=0),
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> MessagePage:
    try:
        service.get(conversation_id)
        return service.page_messages(
            conversation_id,
            limit=limit,
            cursor=str(cursor) if cursor is not None else None,
        )
    except AgentRecordNotFound as exc:
        _raise_api_error(exc)
        raise AssertionError("unreachable")


@router.post("/{conversation_id}/compact")
async def compact_conversation(
    conversation_id: str,
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> dict:
    """Manual /compact: summarize everything before the latest turn now."""
    try:
        service.get(conversation_id)
        return await service.compact(conversation_id)
    except (AgentRecordNotFound, ActiveTurnConflict) as exc:
        _raise_api_error(exc)
        raise AssertionError("unreachable")


@router.get("/{conversation_id}/memory-events")
def conversation_memory_events(
    conversation_id: str,
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> dict:
    """Compaction dividers (查看摘要) + memory chips/cards (已记住 · 撤销 / 待确认) for the chat."""
    try:
        service.get(conversation_id)
    except AgentRecordNotFound as exc:
        _raise_api_error(exc)
    from ..kernel.context.history import HistoryCompactor
    from ..kernel.hooks import HookBus
    from ..kernel.session.store import SessionStore
    from ..memory.service import get_memory_service

    hc = HistoryCompactor(HookBus(), SessionStore())  # read-only: the JSONL ledger
    return {"compactions": hc.history(conversation_id),
            "memories": get_memory_service().conversation_items(conversation_id)}


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_message(
    conversation_id: str,
    payload: MessageCreateRequest,
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> MessageAcceptedResponse:
    try:
        return await service.submit_message(conversation_id, payload)
    except (AgentRecordNotFound, ActiveTurnConflict, MessageIdempotencyConflict) as exc:
        _raise_api_error(exc)
        raise AssertionError("unreachable")


async def _conversation_event_stream(
    conversation_id: str,
    since: int,
    bus: ConversationEventBus,
) -> AsyncIterator[dict[str, str]]:
    async for event in bus.stream(conversation_id, since):
        if event is None:
            yield {"event": "ping", "data": "{}"}
        else:
            yield {
                "id": str(event.seq),
                "event": event.event_type.value,
                "data": event.model_dump_json(),
            }


@router.get("/{conversation_id}/events", response_class=EventSourceResponse)
async def stream_conversation_events(
    conversation_id: str,
    request: Request,
    since: int = Query(default=0, ge=0),
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> EventSourceResponse:
    try:
        service.get(conversation_id)
    except AgentRecordNotFound as exc:
        _raise_api_error(exc)
    bus = ConversationEventBus(service.engine)

    async def generator() -> AsyncIterator[dict[str, str]]:
        async for item in _conversation_event_stream(conversation_id, since, bus):
            if await request.is_disconnected():
                break
            yield item

    return EventSourceResponse(generator())


@router.post(
    "/{conversation_id}/approvals/{approval_id}",
    response_model=ApprovalDecisionResponse,
)
async def decide_approval(
    conversation_id: str,
    approval_id: str,
    payload: ApprovalDecisionRequest,
    service: ConversationService = Depends(get_conversation_service_dependency),
) -> ApprovalDecisionResponse:
    try:
        return await service.decide_approval(conversation_id, approval_id, payload)
    except (
        AgentRecordNotFound,
        ActiveTurnConflict,
        ApprovalDecisionConflict,
    ) as exc:
        _raise_api_error(exc)
        raise AssertionError("unreachable")
