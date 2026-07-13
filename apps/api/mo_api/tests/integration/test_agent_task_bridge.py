"""Agent-to-fixed-task service bridge integration tests (F-016/F-017)."""

from __future__ import annotations

import asyncio
from collections import deque

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.models.agent import (
    ApprovalDecision,
    ApprovalDecisionRequest,
    ConversationCreateRequest,
    MessageCreateRequest,
)
from mo_api.models.model import ModelAssistantTurn, ModelToolCall
from mo_api.models.task import TaskCreateRequest
from mo_api.services.agent_research_facade import AgentDomainServiceFacade
from mo_api.services.conversation_service import ConversationService
from mo_api.services.task_service import TaskService
from mo_api.storage.agent_repository import AgentRepository


class _ScriptedModel:
    def __init__(self, turns) -> None:
        self.turns = deque(turns)

    async def select_skill(self, messages, skills):
        return "task-workflow", "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context):
        return self.turns.popleft()


async def _wait_idle(service: ConversationService, conversation_id: str) -> None:
    for _ in range(100):
        if service.get(conversation_id).status.value in {"idle", "failed"}:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("conversation did not finish")


@pytest.mark.asyncio
async def test_agent_created_task_remains_in_plan_mode(engine) -> None:
    model = _ScriptedModel(
        [
            ModelAssistantTurn(
                tool_calls=[
                    ModelToolCall(
                        id="provider-call-1",
                        name="task_manage.create_task",
                        arguments={
                            "goal": "Compare RAG systems",
                            "repo_urls": [],
                            "idempotency_key": "create-task-1",
                        },
                    )
                ]
            ),
            AgentModelTurn(
                content="The task was created in planning mode.",
                response_kind="action_receipt",
            ),
        ]
    )

    def runtime_factory(repo: AgentRepository):
        facade = AgentDomainServiceFacade(
            session=repo.session, execution_service=None
        )
        return AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=build_agent_tool_registry(facade),
            model=model,
            evidence_loader=lambda task_id: {},
        )

    service = ConversationService(engine=engine, runtime_factory=runtime_factory)
    conversation = service.create(ConversationCreateRequest())
    await service.submit_message(
        conversation.id,
        MessageCreateRequest(
            content="Create a comparison task", idempotency_key="message-1"
        ),
    )
    await _wait_idle(service, conversation.id)

    with Session(engine) as session:
        tasks = TaskService(session).list_tasks()
    assert len(tasks) == 1
    assert tasks[0].status.value == "PLANNING"


@pytest.mark.asyncio
async def test_agent_cannot_execute_task_before_plan_approval(engine) -> None:
    with Session(engine) as session:
        task = TaskService(session).create_task(
            TaskCreateRequest(goal="Unapproved task", repo_urls=[])
        )
    model = _ScriptedModel(
        [
            ModelAssistantTurn(
                tool_calls=[
                    ModelToolCall(
                        id="provider-call-1",
                        name="execution_manage.start_execution",
                        arguments={
                            "task_id": task.task_id,
                            "idempotency_key": "execute-1",
                        },
                    )
                ]
            ),
            AgentModelTurn(
                content="Execution is blocked until plan approval.",
                response_kind="action_receipt",
            ),
        ]
    )
    class _FakeExecution:
        async def start(self, task_id: str):
            raise RuntimeError("cannot execute from status PLANNING")

    fake_execution = _FakeExecution()

    def runtime_factory(repo: AgentRepository):
        facade = AgentDomainServiceFacade(
            session=repo.session, execution_service=fake_execution
        )
        return AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=build_agent_tool_registry(facade),
            model=model,
            evidence_loader=lambda task_id: {},
        )

    service = ConversationService(engine=engine, runtime_factory=runtime_factory)
    conversation = service.create(ConversationCreateRequest())
    await service.submit_message(
        conversation.id,
        MessageCreateRequest(content="Run the task", idempotency_key="message-1"),
    )
    for _ in range(100):
        if service.get(conversation.id).status.value == "waiting_user":
            break
        await asyncio.sleep(0.01)
    with Session(engine) as session:
        approval = AgentRepository(session).list_pending_approvals(conversation.id)[0]
    await service.decide_approval(
        conversation.id,
        approval.id,
        ApprovalDecisionRequest(
            decision=ApprovalDecision.APPROVE,
            idempotency_key="approve-execution-1",
        ),
    )
    await _wait_idle(service, conversation.id)
    messages = service.page_messages(conversation.id, limit=20).items

    tool_message = messages[1]
    assert tool_message.content == ""
    assert tool_message.tool_presentation is not None
    assert tool_message.tool_presentation.status.value == "failed"
    assert tool_message.tool_presentation.error_code == "TASK_STATE_CONFLICT"
    with Session(engine) as session:
        assert TaskService(session).get_task(task.task_id).status.value == "PLANNING"


@pytest.mark.asyncio
async def test_create_task_reuses_persisted_tool_call_mutation_identity(engine) -> None:
    with Session(engine) as session:
        facade = AgentDomainServiceFacade(session=session, execution_service=None)
        arguments = {
            "goal": "Stable task creation",
            "repo_urls": [],
            "idempotency_key": "model-key-can-change",
        }
        first = await facade.invoke(
            "task_manage.create_task", arguments, mutation_id="tool-call-stable-1"
        )
        second = await facade.invoke(
            "task_manage.create_task", arguments, mutation_id="tool-call-stable-1"
        )
        tasks = TaskService(session).list_tasks()

    assert first.ok and second.ok
    assert first.task_id == second.task_id
    assert len(tasks) == 1
