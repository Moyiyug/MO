"""Durable Agent repository tests (PRD F-016/F-017)."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.models.agent import (
    AgentToolError,
    AgentToolResult,
    ApprovalDecision,
    ApprovalStatus,
    ConversationEventType,
    ConversationStatus,
    TurnStatus,
    ToolCallStatus,
)


def test_create_page_get_and_archive_conversation(engine) -> None:
    from mo_api.storage.agent_repository import AgentRepository

    with Session(engine) as session:
        repo = AgentRepository(session)
        first = repo.create_conversation(title="First")
        second = repo.create_conversation(title="Second")

        page, cursor = repo.page_conversations(limit=1)
        assert [item.id for item in page] == [second.id]
        assert cursor is not None
        next_page, next_cursor = repo.page_conversations(limit=1, cursor=cursor)
        assert [item.id for item in next_page] == [first.id]
        assert next_cursor is None

        archived = repo.archive_conversation(first.id)
        assert archived.status == ConversationStatus.ARCHIVED
        assert archived.archived_at is not None
        assert repo.get_conversation(first.id).id == first.id


def test_accept_user_message_is_idempotent_and_rejects_different_payload(engine) -> None:
    from mo_api.storage.agent_repository import (
        AgentRepository,
        MessageIdempotencyConflict,
    )

    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        first = repo.accept_user_message(
            conversation.id, content="hello", idempotency_key="message-1"
        )
        same = repo.accept_user_message(
            conversation.id, content="hello", idempotency_key="message-1"
        )

        assert same.turn.id == first.turn.id
        assert same.message.id == first.message.id
        assert first.turn.status == TurnStatus.ACCEPTED
        assert first.message.seq == 1

        with pytest.raises(MessageIdempotencyConflict):
            repo.accept_user_message(
                conversation.id,
                content="different",
                idempotency_key="message-1",
            )


def test_active_turn_blocks_second_distinct_message_until_finished(engine) -> None:
    from mo_api.storage.agent_repository import ActiveTurnConflict, AgentRepository

    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        accepted = repo.accept_user_message(
            conversation.id, content="first", idempotency_key="message-1"
        )

        with pytest.raises(ActiveTurnConflict):
            repo.accept_user_message(
                conversation.id, content="second", idempotency_key="message-2"
            )

        repo.finish_turn(accepted.turn.id, status=TurnStatus.COMPLETED)
        second = repo.accept_user_message(
            conversation.id, content="second", idempotency_key="message-2"
        )
        assert second.message.seq == 2


def test_events_are_monotonic_and_replay_after_since(engine) -> None:
    from mo_api.storage.agent_repository import AgentRepository

    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        first = repo.append_event(
            conversation.id,
            ConversationEventType.TURN_STATUS,
            {"status": "running"},
        )
        second = repo.append_event(
            conversation.id,
            ConversationEventType.ASSISTANT_COMPLETED,
            {"message_id": "assistant-1"},
        )

        assert (first.seq, second.seq) == (1, 2)
        assert [event.seq for event in repo.list_events_since(conversation.id, 1)] == [2]


def test_approval_decision_is_idempotent_and_has_one_winner(engine) -> None:
    from mo_api.storage.agent_repository import (
        AgentRepository,
        ApprovalDecisionConflict,
    )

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
        approval, resume_token = repo.request_approval(
            call.id,
            reason="Execution may start external work",
            impact="The approved task can begin execution",
            required_action="Approve or reject execution",
            risk="high",
        )

        assert approval.status == ApprovalStatus.WAITING_USER
        assert resume_token

        first = repo.decide_approval(
            approval.id,
            decision=ApprovalDecision.APPROVE,
            idempotency_key="decision-1",
        )
        same = repo.decide_approval(
            approval.id,
            decision=ApprovalDecision.APPROVE,
            idempotency_key="decision-1",
        )
        assert first.status == same.status == ApprovalStatus.APPROVED

        with pytest.raises(ApprovalDecisionConflict):
            repo.decide_approval(
                approval.id,
                decision=ApprovalDecision.REJECT,
                idempotency_key="decision-2",
            )


def test_failed_tool_result_persists_failed_call_status(engine) -> None:
    from mo_api.storage.agent_repository import AgentRepository

    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        accepted = repo.accept_user_message(
            conversation.id, content="read task", idempotency_key="message-1"
        )
        call = repo.record_tool_call(
            turn_id=accepted.turn.id,
            skill_id="task-workflow",
            skill_version="1",
            tool_name="task_manage.get_task",
            tool_version="1",
            arguments={"task_id": "missing"},
            idempotency_key="call-1",
        )
        saved = repo.complete_tool_call(
            call.id,
            result=AgentToolResult[dict](
                ok=False,
                error=AgentToolError(
                    code="TASK_NOT_FOUND",
                    message="Task not found",
                    resolution="Select an existing task",
                    retryable=False,
                ),
            ),
        )

    assert saved.status is ToolCallStatus.FAILED
    assert saved.error_code == "TASK_NOT_FOUND"
