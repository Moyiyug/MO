"""Tool-loop fixes from the 2026-10-23 eval: reasoning replay, format repair, reproduction flag."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import UNCLASSIFIED_REPLY_TEXT, AgentModelTurn
from mo_api.agents.policy import AgentResearchClaim
from mo_api.models.agent import MessageRole, TurnStatus
from mo_api.models.enums import ClaimLabel
from mo_api.models.model import ModelToolCall
from mo_api.storage.agent_repository import AgentRepository
from mo_api.tests.unit.test_agent_notebook_runtime import _Facade, _Model, _runtime


def test_gateway_keeps_reasoning_content_of_a_tool_step() -> None:
    from mo_api.adapters.model_gateway.gateway import ModelGateway

    message = {
        "content": None,
        "reasoning_content": "先读报告再决定改哪一节",
        "tool_calls": [{"id": "c1", "function": {"name": "report_manage.get_report", "arguments": "{}"}}],
    }
    turn = ModelGateway._normalize_tool_turn(message)
    assert turn.reasoning_content == "先读报告再决定改哪一节"
    assert ModelGateway._normalize_tool_turn({"content": "hi", "tool_calls": []}).reasoning_content is None


@pytest.mark.asyncio
async def test_reasoning_is_replayed_on_its_tool_call_message(engine) -> None:
    step = AgentModelTurn(
        tool_calls=[ModelToolCall(id="call-a", name="research_read.list_evidence", arguments={"task_id": "t1"})],
        reasoning_content="需要先看证据列表",
    )
    final = AgentModelTurn(content="证据有两条。", response_kind="navigation")
    model = _Model("evidence-qa", [step, final])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="有哪些证据", idempotency_key="m1", bound_task_id="t1")
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
    assert outcome.status is TurnStatus.COMPLETED
    replayed = [m for m in model.messages[1] if m.get("role") == "assistant" and m.get("tool_calls")]
    assert replayed and replayed[0]["tool_calls"][0]["id"] == "call-a"
    assert replayed[0]["reasoning_content"] == "需要先看证据列表"


@pytest.mark.asyncio
async def test_non_thinking_request_drops_reasoning_content() -> None:
    from mo_api.agents.model_protocol import GatewayAgentModelClient
    from mo_api.models.model import ModelAssistantTurn

    seen: list[list[dict]] = []

    class _Gateway:
        async def complete_recipe_with_tools(self, recipe_id, messages, *, tools, retry_ambiguous, tool_choice="auto"):
            seen.append(messages)
            return ModelAssistantTurn(content='{"content":"好的","response_kind":"navigation","claims":[]}')

    client = GatewayAgentModelClient(_Gateway())
    history = [{"role": "assistant", "content": None, "reasoning_content": "r", "tool_calls": []}]
    await client.complete(history, [], need_reasoning=False, long_context=False)
    await client.complete(history, [], need_reasoning=True, long_context=False)
    assert "reasoning_content" not in seen[0][-1]
    assert seen[1][-1]["reasoning_content"] == "r"


@pytest.mark.asyncio
async def test_unclassified_final_reply_gets_one_format_repair(engine) -> None:
    bad = AgentModelTurn(content=UNCLASSIFIED_REPLY_TEXT, response_kind="clarification")
    good = AgentModelTurn(content="入口是 detect.run。", response_kind="navigation")
    model = _Model("notebook-qa", [bad, good])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="调用路径是怎样的", idempotency_key="m1")
        await _runtime(session, model, _Facade()).run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
    assistant = [m.content for m in messages if m.role is MessageRole.ASSISTANT]
    assert assistant == ["入口是 detect.run。"]
    assert any("could not be parsed" in (m.get("content") or "") for m in model.messages[1])


@pytest.mark.asyncio
async def test_reproduction_flag_without_reproduction_wording_is_cleared(engine) -> None:
    reply = AgentModelTurn(
        content="loss 在 `ComputeLoss.__call__` 里计算 [S1.1]。",
        response_kind="research",
        claims=[AgentResearchClaim(
            task_id="", label=ClaimLabel.FACT, text="loss 在 ComputeLoss.__call__ 里计算",
            evidence_ids=["S1.1"], claims_reproduction_success=True,
        )],
    )
    from mo_api.tests.unit.test_agent_notebook_runtime import _NotebookSources  # noqa: F401 - same fixture family

    model = _Model("notebook-qa", [reply])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="loss 在哪算", idempotency_key="m1")
        from mo_api.agents.runtime import AgentTurnRuntime
        from mo_api.agents.skills.catalog import build_skill_catalog
        from mo_api.agents.tools.domain_tools import build_agent_tool_registry

        runtime = AgentTurnRuntime(
            repository=repo, skills=build_skill_catalog(), registry=build_agent_tool_registry(_Facade()),
            model=model, evidence_loader=lambda task_id: {}, notebook=_NotebookSources(),
        )
        outcome = await runtime.run(accepted.turn.id)
    assert outcome.status is not TurnStatus.FAILED, outcome.error_code


def test_not_done_reproduction_wording_regex() -> None:
    from mo_api.agents.runtime import _NOT_DONE_WORDS, _REPRODUCTION_WORDS

    def keeps(text: str) -> bool:
        return bool(_REPRODUCTION_WORDS.search(text) and not _NOT_DONE_WORDS.search(text))

    assert keeps("已经复现成功") and keeps("我们在 3090 上实测得 42 FPS")
    assert not keeps("报告缺少实测数据") and not keeps("该任务无同条件实测数据") and not keeps("loss 在 ComputeLoss 里计算")
    assert _NOT_DONE_WORDS.search("静态评估给出 ultralytics 复现难度 0.53，这些是推断值而非实测")
    assert not _NOT_DONE_WORDS.search("已经复现成功")


def test_add_page_mentions() -> None:
    from mo_api.agents.runtime import add_page_mentions as f

    snap = {"S2.33": {"page": 4}, "S2.4": {"page": 5}, "S2.5": {"page": 6}, "S1.13": {"path": "a.h"}}
    assert f("层号公式出现在插入算法中。[S2.33]", snap) == "层号公式出现在插入算法中（第 4 页）。[S2.33]"
    assert f("论文第 4 页给出公式 [S2.33]", snap) == "论文第 4 页给出公式 [S2.33]"
    assert f("代码里这样写 [S1.13]", snap) == "代码里这样写 [S1.13]"
    assert f("mL 取值 [S2.4][S2.5]", snap) == "mL 取值（第 5–6 页）[S2.4][S2.5]"
    assert f("```\nx [S2.33]\n```", snap) == "```\nx [S2.33]\n```"


def test_no_tool_hint_patterns() -> None:
    from mo_api.agents.runtime import _ABOUT_SOURCES, _ADD_SOURCE, _PRODUCT_Q, _TASK_WORDS

    assert _PRODUCT_Q.search("MO 和 NotebookLM 有什么区别？")
    assert _ADD_SOURCE.search("帮我把 https://github.com/nmslib/hnswlib 加到笔记本里")
    assert _ABOUT_SOURCES.search("这个笔记本里的资料讲了什么？")
    assert not _PRODUCT_Q.search("hnswlib 里 ef 参数控制什么") and _TASK_WORDS.search("这份报告")
