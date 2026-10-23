"""Prefix-cache layout (dsh: append-only requests): every model request of a notebook
conversation must be an append-extension of the previous one, so DeepSeek's context cache can
reuse it; the stable source context leads, per-turn retrieval is frozen with its turn."""

from __future__ import annotations

from collections import deque

import pytest
from sqlmodel import Session

from mo_api.adapters.model_gateway.cache_telemetry import cache_usage, fingerprint
from mo_api.agents.model_protocol import AgentModelTurn, _routing_transcript
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.models.agent import AgentToolResult
from mo_api.models.model import ModelToolCall
from mo_api.services.notebook_service import NotebookService
from mo_api.storage.agent_repository import AgentRepository


class _Facade:
    async def invoke(self, action, arguments, *, mutation_id=None):
        return AgentToolResult[dict](ok=True, data={"summary": "ok"}, task_id=arguments.get("task_id"))


class _Model:
    def __init__(self, turns: list[object]) -> None:
        self.turns = deque(turns)
        self.requests: list[list[dict]] = []

    async def select_skill(self, messages, skills):
        return "notebook-qa", "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        self.requests.append([dict(m) for m in messages])
        return self.turns.popleft()


def _runtime(session, model):
    return AgentTurnRuntime(
        repository=AgentRepository(session),
        skills=build_skill_catalog(),
        registry=build_agent_tool_registry(_Facade()),
        model=model,
        evidence_loader=lambda task_id: {},
        notebook=NotebookService(session),
    )


def _answer(text: str) -> AgentModelTurn:
    return AgentModelTurn(content=text, response_kind="navigation")


def _is_prefix(shorter: list[dict], longer: list[dict]) -> bool:
    return len(shorter) <= len(longer) and longer[: len(shorter)] == shorter


def _big_notebook(session, conversation_id: str) -> None:
    service = NotebookService(session)
    topics = ["ef 参数控制候选列表", "M 控制出边数量", "层级随机生成", "删除标记", "启发式选邻居"]
    for i, topic in enumerate(topics):
        body = "\n\n".join(f"{topic}，第 {j} 段说明：" + ("细节" * 400) + f" {topic} {j}" for j in range(4))
        service.add_text(conversation_id, title=f"文档{i}", text=body)


@pytest.mark.asyncio
async def test_notebook_turns_are_append_only_requests(engine) -> None:
    search = AgentModelTurn(tool_calls=[ModelToolCall(id="c1", name="source_read.search_sources", arguments={"query": "M"})])
    model = _Model([_answer("第一轮回答"), search, _answer("第二轮回答"), _answer("第三轮回答")])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        _big_notebook(session, conversation.id)
        for i, question in enumerate(["ef 参数控制什么？", "M 控制什么？", "层级怎么生成？"]):
            accepted = repo.accept_user_message(conversation.id, content=question, idempotency_key=f"m{i}")
            await _runtime(session, model).run(accepted.turn.id)
    requests = model.requests
    assert len(requests) == 4
    for earlier, later in zip(requests, requests[1:]):
        assert _is_prefix(earlier, later), "a later request rewrote the earlier prefix"
    # the stable source list leads; per-turn excerpts sit right before their user message
    head = "\n".join(m["content"] or "" for m in requests[0][:3] if m["role"] == "system")
    assert "Sources:" in head and "Orientation excerpts:" in head
    last = requests[-1]
    assert sum("Excerpts retrieved for the next user message" in (m.get("content") or "") for m in last) >= 2


@pytest.mark.asyncio
async def test_frozen_turn_context_is_replayed_byte_for_byte(engine) -> None:
    model = _Model([_answer("一"), _answer("二")])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        _big_notebook(session, conversation.id)
        first = repo.accept_user_message(conversation.id, content="删除标记怎么实现？", idempotency_key="a")
        await _runtime(session, model).run(first.turn.id)
        frozen = repo.get_turn(first.turn.id).continuation["model_context"]["blocks"]
        # a later source changes retrieval, but the first turn's excerpts stay as they were
        NotebookService(session).add_text(conversation.id, title="新增", text="删除标记 " * 300)
        second = repo.accept_user_message(conversation.id, content="继续", idempotency_key="b")
        await _runtime(session, model).run(second.turn.id)
    replayed = [m["content"] for m in model.requests[1] if m["role"] == "system"]
    assert all(block in replayed for block in frozen)


def test_routing_window_slides_in_steps() -> None:
    def transcript(turns: int) -> str:
        msgs = []
        for i in range(turns):
            msgs += [{"role": "user", "content": f"问题{i}"}, {"role": "assistant", "content": f"回答{i}"}]
        msgs.append({"role": "user", "content": f"问题{turns}"})
        return _routing_transcript(msgs)

    # the window moves every second turn, not every turn: these pairs extend each other
    for turns in (4, 6, 8):
        assert transcript(turns + 1).startswith(transcript(turns).rsplit("\n\n", 1)[0])
    assert "问题0" not in transcript(8) and transcript(8).count("用户：") >= 4


def test_cache_usage_reads_deepseek_and_openai_fields() -> None:
    assert cache_usage({"usage": {"prompt_tokens": 100, "completion_tokens": 5, "prompt_cache_hit_tokens": 64, "prompt_cache_miss_tokens": 36}}) == {
        "prompt_tokens": 100, "completion_tokens": 5, "prompt_cache_hit_tokens": 64, "prompt_cache_miss_tokens": 36,
    }
    assert cache_usage({"usage": {"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 80}}})["prompt_cache_miss_tokens"] == 20
    fp = fingerprint({"messages": [{"role": "system", "content": "a"}], "tools": [], "api_key": "secret"})
    assert "secret" not in str(fp)
