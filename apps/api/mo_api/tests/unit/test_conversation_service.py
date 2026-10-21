"""Conversation service and event bus tests (PRD F-016)."""

from __future__ import annotations

import asyncio

import pytest
from sqlmodel import Session

from mo_api.models.agent import (
    ConversationCreateRequest,
    ConversationEventType,
    MessageCreateRequest,
    TurnStatus,
)
from mo_api.storage.agent_repository import ActiveTurnConflict, AgentRepository


class _CompletingRuntime:
    def __init__(self, repository: AgentRepository, calls: list[str]) -> None:
        self.repository = repository
        self.calls = calls

    async def run(self, turn_id: str):
        self.calls.append(turn_id)
        self.repository.finish_turn(turn_id, status=TurnStatus.COMPLETED)


async def _eventually(predicate, *, attempts: int = 50) -> None:
    for _ in range(attempts):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition was not reached")


@pytest.mark.asyncio
async def test_submit_message_retry_returns_same_turn_and_schedules_once(engine) -> None:
    from mo_api.services.conversation_service import ConversationService

    calls: list[str] = []
    service = ConversationService(
        engine=engine,
        runtime_factory=lambda repo: _CompletingRuntime(repo, calls),
    )
    conversation = service.create(ConversationCreateRequest(title="Test"))

    first = await service.submit_message(
        conversation.id,
        MessageCreateRequest(content="hello", idempotency_key="message-1"),
    )
    same = await service.submit_message(
        conversation.id,
        MessageCreateRequest(content="hello", idempotency_key="message-1"),
    )
    await _eventually(lambda: len(calls) == 1)

    assert first.turn_id == same.turn_id
    assert calls == [first.turn_id]


@pytest.mark.asyncio
async def test_distinct_message_conflicts_while_turn_active(engine) -> None:
    from mo_api.services.conversation_service import ConversationService

    blocker = asyncio.Event()

    class _BlockingRuntime:
        async def run(self, turn_id: str):
            await blocker.wait()

    service = ConversationService(
        engine=engine,
        runtime_factory=lambda repo: _BlockingRuntime(),
    )
    conversation = service.create(ConversationCreateRequest())
    await service.submit_message(
        conversation.id,
        MessageCreateRequest(content="first", idempotency_key="message-1"),
    )

    with pytest.raises(ActiveTurnConflict):
        await service.submit_message(
            conversation.id,
            MessageCreateRequest(content="second", idempotency_key="message-2"),
        )
    blocker.set()


@pytest.mark.asyncio
async def test_event_bus_persists_and_replays_after_since(engine) -> None:
    from mo_api.services.conversation_event_bus import ConversationEventBus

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

    replay = bus.list_since(conversation.id, first.seq)

    assert second.seq == first.seq + 1
    assert [event.id for event in replay] == [second.id]


@pytest.mark.asyncio
async def test_app_lifespan_reconciles_conversations(monkeypatch) -> None:
    import mo_api.main as main_module

    calls: list[str] = []

    class _ExecutionService:
        async def reconcile_startup(self):
            calls.append("execution")

    class _ConversationService:
        async def reconcile_startup(self):
            calls.append("conversation")

    monkeypatch.setattr(main_module, "init_db", lambda: None)
    monkeypatch.setattr(main_module, "get_event_bus", lambda: object())
    monkeypatch.setattr(main_module, "get_execution_service", _ExecutionService)
    monkeypatch.setattr(
        main_module, "get_conversation_service", _ConversationService
    )
    monkeypatch.setattr(
        main_module,
        "get_settings",
        lambda: type("Settings", (), {"demo_mode": False})(),
    )

    async with main_module.lifespan(main_module.app):
        assert main_module.app.state.conversation_service is not None

    assert calls == ["execution", "conversation"]


@pytest.mark.asyncio
async def test_crash_outside_runtime_fails_the_turn_instead_of_leaving_it_running(engine) -> None:
    """Real run: 'database is locked' escaped the runtime and the turn spun forever."""
    from mo_api.services.conversation_service import ConversationService

    class _CrashingRuntime:
        def __init__(self, repository: AgentRepository) -> None:
            self.repository = repository

        async def run(self, turn_id: str):
            raise RuntimeError("database is locked")

    service = ConversationService(engine=engine, runtime_factory=lambda repo: _CrashingRuntime(repo))
    conversation = service.create(ConversationCreateRequest())
    accepted = await service.submit_message(
        conversation.id, MessageCreateRequest(content="hi", idempotency_key="crash-1")
    )

    def failed() -> bool:
        with Session(engine) as session:
            turn = AgentRepository(session).get_turn(accepted.turn_id)
            return turn.status == TurnStatus.FAILED and turn.error_code == "AGENT_INTERNAL_ERROR"

    await _eventually(failed, attempts=200)


@pytest.mark.asyncio
async def test_crashed_resume_fails_a_waiting_turn(engine) -> None:
    from mo_api.services.conversation_service import ConversationService

    service = ConversationService(engine=engine, runtime_factory=lambda repo: _CompletingRuntime(repo, []))
    conversation = service.create(ConversationCreateRequest())
    accepted = await service.submit_message(
        conversation.id, MessageCreateRequest(content="hi", idempotency_key="resume-crash-1")
    )
    await asyncio.sleep(0.05)
    # Force the turn back to waiting_user the way an approval card leaves it.
    from mo_api.storage.agent_tables import AgentTurnTable

    with Session(engine) as session:
        row = session.get(AgentTurnTable, accepted.turn_id)
        row.status = TurnStatus.WAITING_USER.value
        row.completed_at = None
        session.add(row)
        session.commit()
    await service._fail_crashed_turn(accepted.turn_id, resumed=True)
    with Session(engine) as session:
        turn = AgentRepository(session).get_turn(accepted.turn_id)
    assert turn.status == TurnStatus.FAILED and turn.error_code == "AGENT_INTERNAL_ERROR"
