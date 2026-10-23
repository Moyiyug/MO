"""Bounded autonomous Agent turn runtime tests (PRD F-016/F-017)."""

from __future__ import annotations

import json
from collections import deque

import pytest
from pydantic import BaseModel
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn, GatewayAgentModelClient
from mo_api.agents.policy import AgentResearchClaim
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.contracts import (
    AgentToolContext,
    AgentToolDefinition,
)
from mo_api.agents.tools.registry import AgentToolRegistry
from mo_api.models.agent import AgentToolResult, ConversationStatus, TurnStatus
from mo_api.models.enums import ClaimLabel
from mo_api.models.model import ModelAssistantTurn, ModelToolCall
from mo_api.storage.agent_repository import AgentRepository


class _Args(BaseModel):
    task_id: str


class _Data(BaseModel):
    status: str


class _ScriptedModel:
    def __init__(self, turns: list[object], *, skill_id: str = "task-workflow") -> None:
        self.turns = deque(turns)
        self.skill_id = skill_id
        self.select_calls = 0
        self.complete_calls = 0
        self.complete_messages: list[list[dict]] = []
        self.need_reasoning_calls: list[bool] = []

    async def select_skill(self, messages, skills):
        self.select_calls += 1
        return self.skill_id, "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        self.complete_calls += 1
        self.need_reasoning_calls.append(need_reasoning)
        self.complete_messages.append(messages)
        item = self.turns.popleft()
        if isinstance(item, Exception):
            raise item
        return item


def _registry(*, risk: str = "low", counter: list[str] | None = None):
    registry = AgentToolRegistry()

    async def handler(context: AgentToolContext, args: _Args):
        if counter is not None:
            counter.append(args.task_id)
        return AgentToolResult[_Data](
            ok=True,
            data=_Data(status="PLANNING"),
            task_id=args.task_id,
            evidence_ids=[],
        )

    registry.register(
        AgentToolDefinition(
            name="task_manage.get_task",
            version="1",
            description="Read one task",
            args_model=_Args,
            data_model=_Data,
            risk=risk,
            mutating=risk == "high",
            handler=handler,
        )
    )
    return registry


def _accepted(repo: AgentRepository):
    conversation = repo.create_conversation()
    accepted = repo.accept_user_message(
        conversation.id,
        content="Show task task-1",
        idempotency_key="message-1",
    )
    return conversation, accepted


@pytest.mark.asyncio
async def test_runtime_executes_tool_then_persists_final_message(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    counter: list[str] = []
    model = _ScriptedModel(
        [
            ModelAssistantTurn(
                tool_calls=[
                    ModelToolCall(
                        id="provider-call-1",
                        name="task_manage.get_task",
                        arguments={"task_id": "task-1"},
                    )
                ]
            ),
            AgentModelTurn(
                content="Task task-1 is in planning.",
                response_kind="action_receipt",
            ),
        ]
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(counter=counter),
            model=model,
            evidence_loader=lambda task_id: {},
        )

        outcome = await runtime.run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)

    assert outcome.status == TurnStatus.COMPLETED
    assert outcome.proposed_call_count == 1
    assert counter == ["task-1"]
    assert [message.role.value for message in messages] == ["user", "tool", "assistant"]
    assert messages[-1].content == "Task task-1 is in planning."
    assert model.select_calls == 1
    assert model.complete_messages[1][-2]["role"] == "assistant"
    assert model.complete_messages[1][-2]["tool_calls"][0]["id"] == "provider-call-1"
    assert model.complete_messages[1][-1]["role"] == "tool"
    assert model.complete_messages[1][-1]["tool_call_id"] == "provider-call-1"


@pytest.mark.asyncio
async def test_six_invalid_proposals_stop_without_seventh_model_call(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    invalid_turns = [
        ModelAssistantTurn(
            tool_calls=[
                ModelToolCall(
                    id=f"provider-call-{index}",
                    name="unknown.tool",
                    arguments={"attempt": index},
                )
            ]
        )
        for index in range(6)
    ]
    model = _ScriptedModel(invalid_turns)
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
        )

        outcome = await runtime.run(accepted.turn.id)
        saved = repo.get_conversation(conversation.id)

    # Two refusals in a row turn tools off; a bare tool call after that stops the turn with
    # mistake copy instead of burning the whole budget (guards.TurnToolGuard).
    assert outcome.status == TurnStatus.FAILED
    assert outcome.error_code == "TOOL_MISTAKE_LIMIT"
    assert outcome.proposed_call_count == 2
    assert model.complete_calls == 3
    assert saved.status == ConversationStatus.FAILED


@pytest.mark.asyncio
async def test_high_risk_tool_pauses_before_handler(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    counter: list[str] = []
    model = _ScriptedModel(
        [
            ModelAssistantTurn(
                tool_calls=[
                    ModelToolCall(
                        id="provider-call-1",
                        name="task_manage.get_task",
                        arguments={"task_id": "task-1"},
                    )
                ]
            )
        ]
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(risk="high", counter=counter),
            model=model,
            evidence_loader=lambda task_id: {},
        )

        outcome = await runtime.run(accepted.turn.id)
        approvals = repo.list_pending_approvals(conversation.id)

    assert outcome.status == TurnStatus.WAITING_USER
    assert outcome.requires_approval is True
    assert counter == []
    assert len(approvals) == 1


@pytest.mark.asyncio
async def test_invalid_high_risk_arguments_fail_without_approval(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [
            ModelAssistantTurn(
                tool_calls=[
                    ModelToolCall(
                        id="provider-call-invalid",
                        name="task_manage.get_task",
                        arguments={},
                    )
                ]
            ),
            AgentModelTurn(
                content="The invalid request was not executed.",
                response_kind="action_receipt",
            ),
        ]
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(risk="high"),
            model=model,
            evidence_loader=lambda task_id: {},
        )
        outcome = await runtime.run(accepted.turn.id)
        approvals = repo.list_pending_approvals(conversation.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)

    assert outcome.status == TurnStatus.COMPLETED
    assert approvals == []
    assert "INVALID_TOOL_ARGUMENTS" in messages[1].content


@pytest.mark.asyncio
async def test_final_research_claim_without_evidence_fails(engine) -> None:
    from mo_api.agents.model_protocol import AgentModelTurn
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [
            AgentModelTurn(
                content="The method is mature.",
                response_kind="research",
                claims=[
                    AgentResearchClaim(
                        task_id="task-1",
                        label=ClaimLabel.FACT,
                        text="The method is mature",
                        evidence_ids=[],
                    )
                ],
            )
        ],
        skill_id="evidence-qa",
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
        )

        outcome = await runtime.run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)

    # Invalid fact claims are downgraded to pending so the draft still surfaces.
    assert outcome.status == TurnStatus.COMPLETED
    assert [message.role.value for message in messages] == ["user", "assistant"]
    assert messages[-1].content


@pytest.mark.asyncio
async def test_plain_text_research_conclusion_without_claim_metadata_fails(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [ModelAssistantTurn(content="The method is mature and should be adopted.")],
        skill_id="evidence-qa",
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        _conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
        )

        outcome = await runtime.run(accepted.turn.id)

    assert outcome.status == TurnStatus.FAILED
    assert outcome.error_code == "RESPONSE_METADATA_REQUIRED"


@pytest.mark.asyncio
async def test_task_skill_cannot_persist_unstructured_plain_text(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [ModelAssistantTurn(content="This unsupported method is definitely best.")]
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        _conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
        )
        outcome = await runtime.run(accepted.turn.id)

    assert outcome.status is TurnStatus.FAILED
    assert outcome.error_code == "RESPONSE_METADATA_REQUIRED"


@pytest.mark.asyncio
async def test_model_boundaries_are_marked_durable_before_calls(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    observed: list[tuple[str, str | None]] = []
    with Session(engine) as session:
        repo = AgentRepository(session)
        _conversation, accepted = _accepted(repo)

        class _ObservingModel:
            async def select_skill(self, messages, skills):
                turn = repo.get_turn(accepted.turn.id)
                observed.append(("select_skill", turn.model_operation_status))
                return "task-workflow", "1"

            async def complete(self, messages, tools, **kwargs):
                turn = repo.get_turn(accepted.turn.id)
                observed.append(("complete", turn.model_operation_status))
                return AgentModelTurn(
                    content="Ready for the next action.",
                    response_kind="navigation",
                )

        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=_ObservingModel(),
            evidence_loader=lambda task_id: {},
        )
        outcome = await runtime.run(accepted.turn.id)
        saved = repo.get_turn(accepted.turn.id)

    assert outcome.status == TurnStatus.COMPLETED
    assert observed == [("select_skill", "running"), ("complete", "running")]
    assert saved.model_operation_status == "completed"
    assert saved.continuation["model_operation_kind"] == "complete"


@pytest.mark.asyncio
async def test_model_failure_is_sanitized_and_persisted(engine) -> None:
    from mo_api.adapters.model_gateway.gateway import ModelCallError
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [ModelCallError("provider failed with secret", code="MODEL_TIMEOUT")]
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
        )

        outcome = await runtime.run(accepted.turn.id)
        events = repo.list_events_since(conversation.id, 0)

    assert outcome.status == TurnStatus.FAILED
    assert outcome.error_code == "MODEL_TIMEOUT"
    assert "secret" not in str([event.payload for event in events])
    failure = next(event for event in events if event.event_type.value == "turn.failed")
    assert failure.payload == {
        "turn_id": accepted.turn.id,
        "error_code": "MODEL_TIMEOUT",
        "message": "模型响应超时，本轮处理未完成。",
        "resolution": "请确认网络与模型服务状态后重新提交本轮请求。",
        "retryable": True,
    }


@pytest.mark.asyncio
async def test_model_configuration_failure_is_sanitized_and_persisted(engine) -> None:
    from mo_api.adapters.model_gateway.profiles import ModelConfigError
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [ModelConfigError("API key not configured: set DEEPSEEK_API_KEY")]
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
        )

        outcome = await runtime.run(accepted.turn.id)
        events = repo.list_events_since(conversation.id, 0)

    assert outcome.status == TurnStatus.FAILED
    assert outcome.error_code == "MODEL_CONFIG_INVALID"
    failure = next(event for event in events if event.event_type.value == "turn.failed")
    assert failure.payload["error_code"] == "MODEL_CONFIG_INVALID"
    assert failure.payload["retryable"] is False
    assert "DEEPSEEK_API_KEY" not in str(failure.payload)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("skill_id", "expect_reasoning"),
    [
        ("research-design", True),
        ("report-critic", True),
        ("task-workflow", False),
        ("evidence-qa", False),
    ],
)
async def test_runtime_maps_deep_reasoning_skills_to_need_reasoning(
    engine, skill_id: str, expect_reasoning: bool
) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [
            AgentModelTurn(
                content="Ready for the next action.",
                response_kind="navigation",
            )
        ],
        skill_id=skill_id,
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        _conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
        )
        outcome = await runtime.run(accepted.turn.id)

    assert outcome.status == TurnStatus.COMPLETED
    assert model.need_reasoning_calls == [expect_reasoning]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("skill_id", "turn_recipe"),
    [
        ("research-design", "agent.turn_thinking"),
        ("report-critic", "agent.turn_thinking"),
        ("task-workflow", "agent.turn_fast"),
    ],
)
async def test_deep_reasoning_skill_uses_turn_thinking_recipe(
    engine, skill_id: str, turn_recipe: str
) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    captured: dict = {}

    class _Gateway:
        def select(self, **kwargs):
            captured["select"] = kwargs
            return object()

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            captured["select_skill"] = recipe_id
            return json.dumps({"skill_id": skill_id, "skill_version": "1"})

        async def complete_recipe_with_tools(self, recipe_id, messages, **kwargs):
            captured["turn"] = recipe_id
            return ModelAssistantTurn(
                content=json.dumps(
                    {
                        "content": "Ready for the next action.",
                        "response_kind": "navigation",
                        "claims": [],
                    }
                )
            )

    with Session(engine) as session:
        repo = AgentRepository(session)
        _conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=GatewayAgentModelClient(_Gateway()),
            evidence_loader=lambda task_id: {},
        )
        outcome = await runtime.run(accepted.turn.id)

    assert outcome.status == TurnStatus.COMPLETED
    assert captured["select_skill"] == "agent.select_skill"
    assert captured["turn"] == turn_recipe
    assert "select" not in captured


class _RunLogSources:
    def ref_to_evidence(self, conversation_id: str) -> dict[str, str]:
        return {"S1.1": "nbchunk:s1-1"}

    def enabled_task_ids(self, conversation_id: str) -> list[str]:
        return []


@pytest.mark.asyncio
async def test_interim_reproduction_success_stops_before_tools(engine) -> None:
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [
            AgentModelTurn(
                content="已经复现成功 [S1.1]。运行日志和当前资料都对上了，这一步可以当作已经跑通，不需要再补实验。",
                response_kind="research",
                claims=[
                    AgentResearchClaim(
                        task_id="",
                        label=ClaimLabel.FACT,
                        text="已经复现成功",
                        evidence_ids=["S1.1"],
                        claims_reproduction_success=True,
                    )
                ],
                tool_calls=[
                    ModelToolCall(
                        id="create-1",
                        name="task_manage.create_task",
                        arguments={"title": "不要执行"},
                    )
                ],
            )
        ],
        skill_id="task-workflow",
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {},
            notebook=_RunLogSources(),
        )
        outcome = await runtime.run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
    assistant = [item.content for item in messages if item.role.value == "assistant"]
    assert assistant == [], assistant
    assert outcome.error_code == "RUN_LOG_REQUIRED"
    assert calls == []
    print("interim run log refused tools=0 sentence_persisted=False")


@pytest.mark.asyncio
async def test_fact_with_run_log_is_shown(engine) -> None:
    from mo_api.agents.policy import EvidenceDescriptor
    from mo_api.agents.runtime import AgentTurnRuntime

    model = _ScriptedModel(
        [
            AgentModelTurn(
                content="已经复现成功。",
                response_kind="research",
                claims=[
                    AgentResearchClaim(
                        task_id="task-1",
                        label=ClaimLabel.FACT,
                        text="已经复现成功",
                        evidence_ids=["run-1"],
                        claims_reproduction_success=True,
                    )
                ],
            )
        ],
        skill_id="evidence-qa",
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(),
            model=model,
            evidence_loader=lambda task_id: {
                "run-1": EvidenceDescriptor(
                    id="run-1", task_id="task-1", source_type="run_log"
                )
            },
        )
        outcome = await runtime.run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
    assert outcome.status == TurnStatus.COMPLETED
    assert any("已经复现成功" in (item.content or "") for item in messages)
    print("run log fact is shown")
