"""Conversation SSE persistence and replay tests (PRD F-016)."""

from __future__ import annotations

import asyncio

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


@pytest.mark.asyncio
async def test_waiting_stream_observes_repository_event_without_shared_bus(engine) -> None:
    from mo_api.routers.conversations import _conversation_event_stream

    with Session(engine) as session:
        conversation = AgentRepository(session).create_conversation()
    stream = _conversation_event_stream(
        conversation.id, 0, ConversationEventBus(engine)
    )
    pending = asyncio.create_task(anext(stream))
    await asyncio.sleep(0.05)
    with Session(engine) as session:
        event = AgentRepository(session).append_event(
            conversation.id,
            ConversationEventType.ASSISTANT_COMPLETED,
            {"message_id": "assistant-late"},
        )
    try:
        item = await asyncio.wait_for(pending, timeout=0.75)
    finally:
        await stream.aclose()

    assert item["id"] == str(event.seq)
