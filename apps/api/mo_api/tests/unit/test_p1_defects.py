"""P1 defects: pending-claim visibility, S-ordinal reuse, latest-history window."""

from __future__ import annotations

from collections import deque

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.models.agent import AgentToolResult, MessageRole
from mo_api.services.notebook_service import NotebookService
from mo_api.storage.agent_repository import AgentRepository


class _Facade:
    async def invoke(self, action, arguments, *, mutation_id=None):
        return AgentToolResult[dict](ok=True, data={}, task_id=None)


class _Model:
    def __init__(self, turns):
        self.turns = deque(turns)
        self.messages: list[list[dict]] = []

    async def select_skill(self, messages, skills):
        return "notebook-qa", "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        self.messages.append(messages)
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


# ---------------------------------------------------------------- P1-2


def test_ordinals_are_never_reused_after_deleting_the_last_source(engine) -> None:
    with Session(engine) as session:
        repo = AgentRepository(session)
        nb = repo.create_conversation(title="nb").id
        service = NotebookService(session)
        first = service.add_text(nb, title="A", text="alpha text")
        second = service.add_text(nb, title="B", text="beta text")
        assert second.ordinal == 2
        service.delete_source(nb, second.id)
        third = service.add_text(nb, title="C", text="gamma text")
        assert third.ordinal == 3, "a deleted ordinal must never be handed out again"
        assert [s.ref for s in service.list_sources(nb)] == [first.ref, "S3"]
        appendix = service.citation_appendix(nb, "见 [S2.1] 与 [S3.1]")
        assert "[S2.1] 来源已删除" in appendix
        assert "gamma" not in appendix.split("[S2.1]")[1].split("\n")[0]


@pytest.mark.asyncio
async def test_message_keeps_citation_snapshot_and_reports_deleted_source(engine) -> None:
    answer = AgentModelTurn(
        content="alpha 的定义见 [S1.1]。",
        response_kind="research",
        claims=[{"label": "fact", "text": "alpha 的定义", "evidence_ids": ["S1.1"]}],
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        nb = repo.create_conversation(title="nb").id
        service = NotebookService(session)
        src = service.add_text(nb, title="Alpha doc", text="alpha is the first letter")
        accepted = repo.accept_user_message(nb, content="alpha 是什么", idempotency_key="m1")
        await _runtime(session, _Model([answer])).run(accepted.turn.id)
        service.delete_source(nb, src.id)
        service.add_text(nb, title="Other", text="unrelated")
        messages, _ = repo.page_messages(nb, limit=20)
        reply = messages[-1]
        cites = service.message_citations(nb, reply)
    assert reply.meta["citations"]["S1.1"]["title"] == "Alpha doc"
    assert cites["S1.1"]["deleted"] is True
    assert cites["S1.1"]["title"] == "Alpha doc"


# ---------------------------------------------------------------- P1-1


@pytest.mark.asyncio
async def test_downgraded_claim_is_visible_in_body_and_persisted(engine) -> None:
    answer = AgentModelTurn(
        content="HNSW 的查询复杂度是对数级。另外它很好用。",
        response_kind="research",
        claims=[
            {"label": "fact", "text": "HNSW 的查询复杂度是对数级", "evidence_ids": ["S9.9"]},
        ],
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        nb = repo.create_conversation(title="nb").id
        NotebookService(session).add_text(nb, title="doc", text="some text")
        accepted = repo.accept_user_message(nb, content="复杂度？", idempotency_key="m1")
        await _runtime(session, _Model([answer])).run(accepted.turn.id)
        messages, _ = repo.page_messages(nb, limit=20)
    reply = messages[-1]
    assert reply.role is MessageRole.ASSISTANT
    assert "待核实" in reply.content
    assert reply.content.index("待核实") > reply.content.index("对数级")
    claims = reply.meta["claims"]
    assert claims[0]["label"] == "pending"
    assert claims[0]["downgraded"] is True


# ---------------------------------------------------------------- P1-3


@pytest.mark.asyncio
async def test_latest_question_reaches_the_model_after_200_messages(engine) -> None:
    with Session(engine) as session:
        repo = AgentRepository(session)
        nb = repo.create_conversation(title="nb").id
        for i in range(130):
            repo.append_message(nb, role=MessageRole.USER, content=f"旧问题 {i}")
            repo.append_message(nb, role=MessageRole.ASSISTANT, content=f"旧回答 {i}")
        accepted = repo.accept_user_message(nb, content="最新的问题：ZETA-42 是什么", idempotency_key="m1")
        model = _Model([AgentModelTurn(content="答复", response_kind="navigation")])
        await _runtime(session, model).run(accepted.turn.id)
    users = [m["content"] for m in model.messages[0] if m["role"] == "user"]
    assert users[-1] == "最新的问题：ZETA-42 是什么"


@pytest.mark.asyncio
async def test_history_window_trims_old_turns_and_keeps_prefix_stable(engine, monkeypatch) -> None:
    from mo_api.agents import runtime as runtime_module

    monkeypatch.setattr(runtime_module, "HISTORY_CHAR_BUDGET", 3000)
    with Session(engine) as session:
        repo = AgentRepository(session)
        nb = repo.create_conversation(title="nb").id
        for i in range(60):
            repo.append_message(nb, role=MessageRole.USER, content=f"旧问题 {i} " + "x" * 40)
            repo.append_message(nb, role=MessageRole.ASSISTANT, content=f"旧回答 {i} " + "y" * 40)
        requests = []
        for k in range(3):
            accepted = repo.accept_user_message(nb, content=f"新问题 {k}", idempotency_key=f"m{k}")
            model = _Model([AgentModelTurn(content=f"答复 {k}", response_kind="navigation")])
            await _runtime(session, model).run(accepted.turn.id)
            requests.append(model.messages[0])
    first = requests[0]
    text = "".join(str(m.get("content") or "") for m in first)
    assert "旧问题 0 " not in text, "oldest history must be trimmed"
    assert "较早" in text, "a projection note says older history was trimmed"
    assert sum(len(str(m.get("content") or "")) for m in first) < 3000 + 4000
    # append-only between consecutive turns while the cut does not move
    assert requests[1][: len(first)] == first


def test_deleted_sources_route_lists_tombstones(engine) -> None:
    from fastapi.testclient import TestClient
    from mo_api.main import app
    from mo_api.storage.db import get_session

    with Session(engine) as session:
        nb = AgentRepository(session).create_conversation(title="nb").id
        service = NotebookService(session)
        src = service.add_text(nb, title="Gone", text="bye")
        service.delete_source(nb, src.id)

    def _session():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = _session
    try:
        body = TestClient(app).get(f"/api/notebooks/{nb}/deleted-sources").json()
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert body == [{"ref": "S1", "title": "Gone", "kind": "text"}]
