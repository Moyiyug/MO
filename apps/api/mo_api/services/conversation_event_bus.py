"""Persisted Agent conversation events with async wake-up notifications."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session

from ..models.agent import ConversationEvent, ConversationEventType
from ..storage.agent_repository import AgentRepository


class ConversationEventBus:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._conditions: dict[str, asyncio.Condition] = defaultdict(asyncio.Condition)
        self._publish_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def publish(
        self,
        conversation_id: str,
        event_type: ConversationEventType,
        payload: dict[str, Any],
    ) -> ConversationEvent:
        async with self._publish_locks[conversation_id]:
            with Session(self.engine) as session:
                event = AgentRepository(session).append_event(
                    conversation_id, event_type, payload
                )
        condition = self._conditions[conversation_id]
        async with condition:
            condition.notify_all()
        return event

    def list_since(
        self, conversation_id: str, since: int
    ) -> list[ConversationEvent]:
        with Session(self.engine) as session:
            return AgentRepository(session).list_events_since(conversation_id, since)

    async def stream(
        self,
        conversation_id: str,
        since: int,
        *,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[ConversationEvent | None]:
        cursor = since
        loop = asyncio.get_running_loop()
        heartbeat_at = loop.time() + heartbeat_seconds
        while True:
            events = self.list_since(conversation_id, cursor)
            if events:
                for event in events:
                    cursor = event.seq
                    yield event
                continue
            condition = self._conditions[conversation_id]
            remaining = max(0.0, heartbeat_at - loop.time())
            try:
                async with condition:
                    await asyncio.wait_for(
                        condition.wait(), timeout=min(0.1, remaining)
                    )
            except TimeoutError:
                if loop.time() >= heartbeat_at:
                    yield None
                    heartbeat_at = loop.time() + heartbeat_seconds
