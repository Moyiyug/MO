"""API-facing durable Conversation service (PRD F-016/F-017)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy.engine import Engine
from sqlmodel import Session

from ..models.agent import (
    Conversation,
    ConversationCreateRequest,
    ConversationMessage,
    ConversationPage,
    MessageAcceptedResponse,
    MessageCreateRequest,
    MessagePage,
    TurnStatus,
)
from ..storage.agent_repository import AgentRepository


class TurnRuntime(Protocol):
    async def run(self, turn_id: str) -> Any: ...


class ConversationService:
    def __init__(
        self,
        *,
        engine: Engine,
        runtime_factory: Callable[[AgentRepository], TurnRuntime],
    ) -> None:
        self.engine = engine
        self.runtime_factory = runtime_factory
        self._background_tasks: dict[str, asyncio.Task[None]] = {}

    def create(self, payload: ConversationCreateRequest) -> Conversation:
        with Session(self.engine) as session:
            return AgentRepository(session).create_conversation(title=payload.title)

    def get(self, conversation_id: str) -> Conversation:
        with Session(self.engine) as session:
            return AgentRepository(session).get_conversation(conversation_id)

    def list(
        self, *, limit: int, cursor: str | None = None
    ) -> ConversationPage:
        with Session(self.engine) as session:
            items, next_cursor = AgentRepository(session).page_conversations(
                limit=limit, cursor=cursor
            )
        return ConversationPage(items=items, next_cursor=next_cursor)

    def archive(self, conversation_id: str) -> None:
        with Session(self.engine) as session:
            AgentRepository(session).archive_conversation(conversation_id)

    def page_messages(
        self,
        conversation_id: str,
        *,
        limit: int,
        cursor: str | None = None,
    ) -> MessagePage:
        with Session(self.engine) as session:
            items, next_cursor = AgentRepository(session).page_messages(
                conversation_id, limit=limit, cursor=cursor
            )
        return MessagePage(items=items, next_cursor=next_cursor)

    async def submit_message(
        self,
        conversation_id: str,
        payload: MessageCreateRequest,
    ) -> MessageAcceptedResponse:
        with Session(self.engine) as session:
            accepted = AgentRepository(session).accept_user_message(
                conversation_id,
                content=payload.content,
                idempotency_key=payload.idempotency_key,
            )
        if not accepted.reused:
            self._schedule(accepted.turn.id)
        return MessageAcceptedResponse(
            conversation_id=conversation_id,
            message_id=accepted.message.id,
            turn_id=accepted.turn.id,
            status=accepted.turn.status,
        )

    def _schedule(self, turn_id: str) -> bool:
        existing = self._background_tasks.get(turn_id)
        if existing is not None and not existing.done():
            return False
        task = asyncio.create_task(self._run(turn_id))
        self._background_tasks[turn_id] = task
        task.add_done_callback(
            lambda completed, key=turn_id: self._background_tasks.pop(key, None)
        )
        return True

    async def _run(self, turn_id: str) -> None:
        with Session(self.engine) as session:
            repository = AgentRepository(session)
            runtime = self.runtime_factory(repository)
            await runtime.run(turn_id)

    async def reconcile_startup(self) -> list[str]:
        with Session(self.engine) as session:
            repository = AgentRepository(session)
            running = repository.list_turns_by_statuses({TurnStatus.RUNNING})
            accepted = repository.list_turns_by_statuses({TurnStatus.ACCEPTED})
            for turn in running:
                repository.fail_turn(
                    turn.id, error_code="AMBIGUOUS_RECOVERY"
                )
        recovered: list[str] = []
        for turn in accepted:
            if self._schedule(turn.id):
                recovered.append(turn.id)
        return recovered
