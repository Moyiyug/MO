"""Durable Agent approval exactly-once integration tests (R-004/F-017)."""

from __future__ import annotations

import asyncio
from collections import deque

import pytest
from pydantic import BaseModel
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import SkillCatalog, SkillDefinition
from mo_api.agents.tools.contracts import AgentToolContext, AgentToolDefinition
from mo_api.agents.tools.registry import AgentToolRegistry
from mo_api.models.agent import (
    AgentToolResult,
    ApprovalDecision,
    ApprovalDecisionRequest,
    ConversationCreateRequest,
    MessageCreateRequest,
)
from mo_api.models.model import ModelAssistantTurn, ModelToolCall
from mo_api.services.conversation_service import ConversationService
from mo_api.storage.agent_repository import AgentRepository


class _Args(BaseModel):
    task_id: str
    idempotency_key: str


class _Data(BaseModel):
    executed: bool


class _ScriptedModel:
    def __init__(self) -> None:
        self.turns = deque(
            [
                ModelAssistantTurn(
                    tool_calls=[
                        ModelToolCall(
                            id="provider-call-1",
                            name="dangerous.execute",
                            arguments={
                                "task_id": "task-1",
                                "idempotency_key": "effect-1",
                            },
                        )
                    ]
                ),
                AgentModelTurn(
                    content="The approved action completed.",
                    response_kind="action_receipt",
                ),
            ]
        )

    async def select_skill(self, messages, skills):
        return "test-skill", "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        return self.turns.popleft()


async def _wait_status(service, conversation_id: str, status: str) -> None:
    for _ in range(100):
        if service.get(conversation_id).status.value == status:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"conversation did not reach {status}")


@pytest.mark.asyncio
async def test_approval_executes_high_risk_call_exactly_once(engine) -> None:
    executions: list[str] = []
    model = _ScriptedModel()

    async def handler(context: AgentToolContext, args: _Args):
        executions.append(args.idempotency_key)
        return AgentToolResult[_Data](
            ok=True,
            data=_Data(executed=True),
            task_id=args.task_id,
            evidence_ids=[],
        )

    registry = AgentToolRegistry()
    registry.register(
        AgentToolDefinition(
            name="dangerous.execute",
            version="1",
            description="Execute a high-risk fixture action",
            args_model=_Args,
            data_model=_Data,
            risk="high",
            mutating=True,
            handler=handler,
        )
    )
    skills = SkillCatalog(
        [
            SkillDefinition(
                id="test-skill",
                version="1",
                purpose="test approvals",
                allowed_tools=frozenset({"dangerous.execute@1"}),
                stop_conditions=("approval required",),
                response_rules=("do not bypass approval",),
            )
        ]
    )

    def runtime_factory(repo: AgentRepository):
        return AgentTurnRuntime(
            repository=repo,
            skills=skills,
            registry=registry,
            model=model,
            evidence_loader=lambda task_id: {},
        )

    service = ConversationService(engine=engine, runtime_factory=runtime_factory)
    conversation = service.create(ConversationCreateRequest())
    await service.submit_message(
        conversation.id,
        MessageCreateRequest(content="execute", idempotency_key="message-1"),
    )
    await _wait_status(service, conversation.id, "waiting_user")
    with Session(engine) as session:
        approval = AgentRepository(session).list_pending_approvals(conversation.id)[0]

    assert executions == []
    first = await service.decide_approval(
        conversation.id,
        approval.id,
        ApprovalDecisionRequest(
            decision=ApprovalDecision.APPROVE,
            idempotency_key="decision-1",
        ),
    )
    duplicate = await service.decide_approval(
        conversation.id,
        approval.id,
        ApprovalDecisionRequest(
            decision=ApprovalDecision.APPROVE,
            idempotency_key="decision-1",
        ),
    )
    await _wait_status(service, conversation.id, "idle")

    assert first.status.value == duplicate.status.value == "approved"
    assert executions == ["effect-1"]
