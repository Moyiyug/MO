"""Agent ModelGateway protocol safety tests."""

from __future__ import annotations

import json

import pytest

from mo_api.adapters.model_gateway.gateway import ModelCallError
from mo_api.agents.model_protocol import GatewayAgentModelClient
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.models.enums import ClaimLabel
from mo_api.models.model import ModelAssistantTurn


@pytest.mark.asyncio
async def test_select_skill_uses_recipe_and_returns_catalog_entry() -> None:
    captured: dict = {}

    class _Gateway:
        def select(self, **kwargs):
            captured["select"] = kwargs
            return object()

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            captured["recipe_id"] = recipe_id
            captured["messages"] = messages
            captured["complete_recipe"] = kwargs
            return json.dumps(
                {"skill_id": "evidence-qa", "skill_version": "1"}
            )

    skills = build_skill_catalog().all()
    selected = await GatewayAgentModelClient(_Gateway()).select_skill(
        [{"role": "user", "content": "Review the saved evidence"}],
        skills,
    )

    assert selected == ("evidence-qa", "1")
    assert captured["recipe_id"] == "agent.select_skill"
    assert "select" not in captured
    assert captured["complete_recipe"] == {"retry_ambiguous": False}
    assert "need_reasoning" not in captured["complete_recipe"]
    assert "thinking" not in captured["complete_recipe"]
    assert "max_tokens" not in captured["complete_recipe"]
    assert "evidence-qa" in captured["messages"][0]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        "not-json",
        json.dumps({"skill_id": "unknown", "skill_version": "1"}),
        json.dumps({"skill_id": "evidence-qa", "skill_version": "99"}),
    ],
)
async def test_select_skill_rejects_invalid_or_unknown_response(response: str) -> None:
    class _Gateway:
        async def complete_recipe(self, recipe_id, messages, **kwargs):
            return response

    with pytest.raises(ModelCallError) as caught:
        await GatewayAgentModelClient(_Gateway()).select_skill(
            [{"role": "user", "content": "Review the saved evidence"}],
            build_skill_catalog().all(),
        )

    assert caught.value.code == "MODEL_RESPONSE_INVALID"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("need_reasoning", "recipe_id"),
    [
        (True, "agent.turn_thinking"),
        (False, "agent.turn_fast"),
    ],
)
async def test_complete_routes_tool_turn_to_recipe(
    need_reasoning: bool, recipe_id: str
) -> None:
    captured: dict = {}

    class _Gateway:
        def select(self, **kwargs):
            captured["select"] = kwargs
            return object()

        async def complete_recipe_with_tools(self, call_recipe_id, messages, **kwargs):
            captured["recipe_id"] = call_recipe_id
            captured["messages"] = messages
            captured["kwargs"] = kwargs
            return ModelAssistantTurn(
                content=json.dumps(
                    {
                        "content": "Evidence is still incomplete.",
                        "response_kind": "research",
                        "claims": [
                            {
                                "task_id": "task-1",
                                "label": "pending",
                                "text": "The conclusion remains pending",
                                "evidence_ids": [],
                            }
                        ],
                    }
                )
            )

    result = await GatewayAgentModelClient(_Gateway()).complete(
        [{"role": "user", "content": "Assess task-1"}],
        [],
        need_reasoning=need_reasoning,
        long_context=True,
    )

    assert result.claims[0].label is ClaimLabel.PENDING
    assert captured["recipe_id"] == recipe_id
    assert "select" not in captured
    assert captured["kwargs"]["retry_ambiguous"] is False
    assert "thinking" not in captured["kwargs"]
    assert "max_tokens" not in captured["kwargs"]
    assert "claims" in captured["messages"][0]["content"]
    assert "evidence_ids" in captured["messages"][0]["content"]


@pytest.mark.asyncio
async def test_unstructured_gateway_final_is_replaced_by_safe_clarification() -> None:
    class _Gateway:
        async def complete_recipe_with_tools(self, recipe_id, messages, **kwargs):
            return ModelAssistantTurn(
                content="This unsupported method is definitely the best choice."
            )

    result = await GatewayAgentModelClient(_Gateway()).complete(
        [{"role": "user", "content": "Which method is best?"}],
        [],
        need_reasoning=True,
        long_context=True,
    )

    assert result.response_kind == "clarification"
    assert result.claims == []
    assert "unsupported method" not in result.content


@pytest.mark.asyncio
async def test_structured_plain_critique_final_is_kept() -> None:
    class _Gateway:
        async def complete_recipe_with_tools(self, recipe_id, messages, **kwargs):
            return ModelAssistantTurn(
                content=(
                    "问题 1\n"
                    "原句：现有资料没有给出可核对的精度指标。\n"
                    "section_key: method_comparison\n"
                    "改写建议：这些数字来自不同论文与硬件，不是同条件跑分。\n"
                    "问题 2\n"
                    "原句：另一处证据不足。\n"
                    "section_key: gaps_and_contradictions\n"
                    "改写建议：标明推断边界。"
                )
            )

    result = await GatewayAgentModelClient(_Gateway()).complete(
        [{"role": "user", "content": "请审阅报告"}],
        [],
        need_reasoning=True,
        long_context=True,
    )

    assert result.response_kind == "research"
    assert "method_comparison" in result.content
    assert result.claims and result.claims[0].label is ClaimLabel.PENDING


@pytest.mark.asyncio
async def test_double_encoded_content_is_unwrapped() -> None:
    class _Gateway:
        async def complete_recipe_with_tools(self, recipe_id, messages, **kwargs):
            inner = {
                "content": "参数草稿已整理，尚未创建任务。",
                "response_kind": "research",
                "claims": [
                    {
                        "task_id": "task-1",
                        "label": "pending",
                        "text": "draft",
                        "evidence_ids": [],
                    }
                ],
            }
            return ModelAssistantTurn(content=json.dumps({"content": json.dumps(inner, ensure_ascii=False)}))

    result = await GatewayAgentModelClient(_Gateway()).complete(
        [{"role": "user", "content": "整理任务"}],
        [],
        need_reasoning=True,
        long_context=True,
    )
    assert "参数草稿已整理" in result.content
    assert not result.content.strip().startswith("{")


class _ToolsGateway:
    def __init__(self, content: str) -> None:
        self.content = content

    async def complete_recipe_with_tools(self, recipe_id, messages, **kwargs):
        return ModelAssistantTurn(content=self.content, tool_calls=[])


@pytest.mark.asyncio
async def test_complete_accepts_json_with_literal_newlines_in_content() -> None:
    raw = '{"content": "第一段说明 [S1.2]\n\n第二段", "claims": [], "response_kind": "research"}'
    turn = await GatewayAgentModelClient(_ToolsGateway(raw)).complete(
        [{"role": "user", "content": "q"}], [], need_reasoning=False, long_context=False
    )
    assert turn.content.startswith("第一段说明")
    assert "无法安全归类" not in turn.content


@pytest.mark.asyncio
async def test_complete_keeps_unwrapped_answer_citing_notebook_sources() -> None:
    raw = "searchKnn 先从入口点逐层贪心下降 [S1.21]，再在第 0 层用 ef 作为候选集宽度做 best-first 扩展 [S2.1]，直到最近候选距离超过当前第 ef 名。"
    turn = await GatewayAgentModelClient(_ToolsGateway(raw)).complete(
        [{"role": "user", "content": "q"}], [], need_reasoning=False, long_context=False
    )
    assert turn.content == raw
    assert turn.claims and turn.claims[0].label == ClaimLabel.PENDING


@pytest.mark.asyncio
async def test_complete_salvages_envelope_truncated_in_claims() -> None:
    raw = (
        '{"content": "下面按顺序说明 [S1.22]。\\n\\n**1. 入口** addPoint", "response_kind": "research", '
        '"claims": [{"task_id": "", "label": "fact", "text": "addPoint 在 hnswalg.h", '
        '"evidence_ids": ["S1.22"], "claims_reproduction_success": false}, '
        '{"task_id": "", "label": "fact", "text": "ef_construction 控制'
    )
    turn = await GatewayAgentModelClient(_ToolsGateway(raw)).complete(
        [{"role": "user", "content": "q"}], [], need_reasoning=False, long_context=False
    )
    assert turn.content.startswith("下面按顺序说明")
    assert "\n\n**1. 入口**" in turn.content
    assert '{"content"' not in turn.content
    assert len(turn.claims) == 1


def test_short_acknowledgement_is_navigation_not_the_unclassified_fallback():
    """Eval n04: '先别动报告，我再想想。' → a plain '好的，等你想好再说' must not become the fallback."""
    from mo_api.agents.model_protocol import _NAVIGATION_REPLY

    assert _NAVIGATION_REPLY.search("好的，等你想好了再告诉我。")
    assert _NAVIGATION_REPLY.search("收到。报告保持原样。")
    assert not _NAVIGATION_REPLY.search("YOLOv8 比 YOLOv5 快 20%。")
