"""Conversation SSE persistence and replay tests (PRD F-016)."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.models.agent import ConversationEventType
from mo_api.services.conversation_event_bus import ConversationEventBus
from mo_api.storage.agent_repository import AgentRepository


@pytest.mark.asyncio
async def test_conversation_event_stream_replays_strictly_after_since(engine) -> None:
    from mo_api.routers.conversations import _conversation_event_stream

    with Session(engine) as session:
        conversation = AgentRepository(session).create_conversation()
    bus = ConversationEventBus(engine)
    first = await bus.publish(
        conversation.id, ConversationEventType.TURN_STATUS, {"status": "running"}
    )
    second = await bus.publish(
        conversation.id,
        ConversationEventType.ASSISTANT_COMPLETED,
        {"message_id": "assistant-1"},
    )

    stream = _conversation_event_stream(conversation.id, first.seq, bus)
    try:
        item = await anext(stream)
    finally:
        await stream.aclose()

    assert item["id"] == str(second.seq)
    assert item["event"] == second.event_type.value
    assert f'"seq":{second.seq}' in item["data"]
    assert str(first.seq) != item["id"]
