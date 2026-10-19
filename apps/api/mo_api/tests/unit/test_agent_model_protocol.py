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
