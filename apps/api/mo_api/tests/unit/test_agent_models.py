"""M15 Agent conversation domain contract tests (PRD F-016/F-017)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError


def test_agent_tool_result_carries_actionable_error() -> None:
    from mo_api.models.agent import AgentToolError, AgentToolResult

    result = AgentToolResult[dict](
        ok=False,
        evidence_ids=[],
        requires_approval=False,
        error=AgentToolError(
            code="TASK_STATE_CONFLICT",
            message="Plan is not approved",
            resolution="Approve the plan before execution",
            retryable=False,
        ),
    )

    assert result.error is not None
    assert result.error.resolution == "Approve the plan before execution"


def test_agent_tool_result_rejects_success_with_error() -> None:
    from mo_api.models.agent import AgentToolError, AgentToolResult

    with pytest.raises(ValidationError):
        AgentToolResult[dict](
            ok=True,
            evidence_ids=[],
            requires_approval=False,
            error=AgentToolError(
                code="INVALID",
                message="invalid",
                resolution="retry",
                retryable=True,
            ),
        )


def test_message_request_requires_non_blank_content_and_idempotency_key() -> None:
    from mo_api.models.agent import MessageCreateRequest

    with pytest.raises(ValidationError):
        MessageCreateRequest(content="   ", idempotency_key="message-1")
    with pytest.raises(ValidationError):
        MessageCreateRequest(content="hello", idempotency_key="")


def test_conversation_defaults_to_idle() -> None:
    from mo_api.models.agent import ConversationCreateRequest, ConversationStatus

    request = ConversationCreateRequest()

    assert request.title is None
    assert ConversationStatus.IDLE.value == "idle"


def test_agent_table_names_are_stable() -> None:
    from mo_api.storage.agent_tables import (
        AgentApprovalTable,
        AgentToolCallTable,
        AgentTurnTable,
        ConversationEventTable,
        ConversationMessageTable,
        ConversationTable,
    )

    assert ConversationTable.__tablename__ == "conversations"
    assert ConversationMessageTable.__tablename__ == "conversation_messages"
    assert AgentTurnTable.__tablename__ == "agent_turns"
    assert AgentToolCallTable.__tablename__ == "agent_tool_calls"
    assert AgentApprovalTable.__tablename__ == "agent_approvals"
    assert ConversationEventTable.__tablename__ == "conversation_events"
