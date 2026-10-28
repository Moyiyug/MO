"""dsh-aligned tool prefix: lexicographic order, frozen set, tool_choice=none keeps schemas."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.models.agent import AgentToolResult
from mo_api.models.model import ModelToolCall
from mo_api.storage.agent_repository import AgentRepository


class _Facade:
    async def invoke(self, action, arguments, *, mutation_id=None):
        return AgentToolResult[dict](ok=True, data={"summary": "ok"}, task_id=arguments.get("task_id"))


class _Model:
    def __init__(self, turns: list[object]) -> None:
        self._turns = list(turns)
        self.requests: list[tuple[list[str], str]] = []

    async def select_skill(self, messages, skills):
        return "notebook-qa", "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        self.requests.append(([t.name for t in tools], tool_choice))
        return self._turns.pop(0)


def _runtime(session, model):
    return AgentTurnRuntime(
        repository=AgentRepository(session),
        skills=build_skill_catalog(),
        registry=build_agent_tool_registry(_Facade()),
        model=model,
        evidence_loader=lambda task_id: {},
        notebook=None,
    )


@pytest.mark.asyncio
async def test_tools_are_sorted_and_stable_across_turns(engine, monkeypatch) -> None:
    # legacy skill-gated tool exposure; the kernel path freezes one union array instead (test_stable_prefix)
    monkeypatch.setenv("MO_KERNEL_FROZEN_TOOLS", "off")
    model = _Model([
        AgentModelTurn(content="一", response_kind="navigation"),
        AgentModelTurn(content="二", response_kind="navigation"),
    ])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        for i, text in enumerate(["你好", "继续"]):
            accepted = repo.accept_user_message(conversation.id, content=text, idempotency_key=f"c{i}")
            repo.set_turn_skill(accepted.turn.id, skill_id="notebook-qa", skill_version="1")
            await _runtime(session, model).run(accepted.turn.id)
    assert len(model.requests) == 2
    names0, choice0 = model.requests[0]
    names1, choice1 = model.requests[1]
    assert names0[-1] == "agent.switch_skill"
    assert names0[:-1] == sorted(names0[:-1])
    assert names0 == names1
    assert choice0 == choice1 == "auto"
    assert any(n.startswith("source_read.") for n in names0)


@pytest.mark.asyncio
async def test_tools_off_keeps_schemas_with_tool_choice_none(engine) -> None:
    """After the guard forces an answer, schemas stay and tool_choice becomes none."""
    def bad(i):
        return AgentModelTurn(tool_calls=[ModelToolCall(id=f"c{i}", name="source_read.search_sources", arguments={})])
    model = _Model([bad(1), bad(2), bad(3), AgentModelTurn(content="只好直接回答。", response_kind="navigation")])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="搜一下", idempotency_key="t0")
        repo.set_turn_skill(accepted.turn.id, skill_id="notebook-qa", skill_version="1")
        await _runtime(session, model).run(accepted.turn.id)
    assert len(model.requests) >= 2
    sizes = {len(names) for names, _ in model.requests}
    assert len(sizes) == 1 and next(iter(sizes)) > 0
    assert model.requests[0][0] == model.requests[-1][0]
    assert any(choice == "none" for _, choice in model.requests), model.requests
