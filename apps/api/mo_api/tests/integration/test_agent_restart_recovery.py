"""Agent process-restart recovery integration tests (PRD F-016/F-017)."""

from __future__ import annotations

import asyncio

import pytest
from sqlmodel import Session

from mo_api.models.agent import ConversationStatus, TurnStatus
from mo_api.storage.agent_repository import AgentRepository


@pytest.mark.asyncio
async def test_rebuilt_service_keeps_waiting_approval_without_reschedule(engine) -> None:
    from mo_api.services.conversation_service import ConversationService

    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        accepted = repo.accept_user_message(
            conversation.id, content="run it", idempotency_key="message-1"
        )
        call = repo.record_tool_call(
            turn_id=accepted.turn.id,
            skill_id="task-workflow",
            skill_version="1",
            tool_name="execution_manage.start_execution",
            tool_version="1",
            arguments={"task_id": "task-1"},
            idempotency_key="call-1",
        )
        repo.request_approval(
            call.id,
            reason="Execution requires approval",
            impact="The task may begin work",
            required_action="Approve or reject",
            risk="high",
        )

    calls: list[str] = []
    service = ConversationService(
        engine=engine,
        runtime_factory=lambda repo: type(
            "Runtime",
            (),
            {"run": lambda self, turn_id: calls.append(turn_id)},
        )(),
    )
    recovered = await service.reconcile_startup()

    assert recovered == []
    assert calls == []
    assert service.get(conversation.id).status == ConversationStatus.WAITING_USER


@pytest.mark.asyncio
async def test_reconcile_marks_ambiguous_running_turn_failed(engine) -> None:
    from mo_api.services.conversation_service import ConversationService

    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        accepted = repo.accept_user_message(
            conversation.id, content="research", idempotency_key="message-1"
        )
        repo.mark_turn_running(accepted.turn.id)

    service = ConversationService(
        engine=engine,
        runtime_factory=lambda repo: None,
    )
    recovered = await service.reconcile_startup()

    with Session(engine) as session:
        saved = AgentRepository(session).get_turn(accepted.turn.id)
    assert recovered == []
    assert saved.status == TurnStatus.FAILED
    assert saved.error_code == "AMBIGUOUS_RECOVERY"
