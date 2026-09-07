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
async def test_select_skill_uses_json_reasoning_and_returns_catalog_entry() -> None:
    captured: dict = {}

    class _Gateway:
        def select(self, **kwargs):
            captured["select"] = kwargs
            return object()

        async def complete(self, profile, messages, **kwargs):
            captured["messages"] = messages
            captured["complete"] = kwargs
            return json.dumps(
                {"skill_id": "evidence-qa", "skill_version": "1"}
            )

    skills = build_skill_catalog().all()
    selected = await GatewayAgentModelClient(_Gateway()).select_skill(
        [{"role": "user", "content": "Review the saved evidence"}],
        skills,
    )

    assert selected == ("evidence-qa", "1")
    assert captured["select"] == {"need_reasoning": True, "need_json": True}
    assert captured["complete"]["json_mode"] is True
    assert captured["complete"]["retry_ambiguous"] is False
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
        def select(self, **kwargs):
            return object()

        async def complete(self, profile, messages, **kwargs):
            return response

    with pytest.raises(ModelCallError) as caught:
        await GatewayAgentModelClient(_Gateway()).select_skill(
            [{"role": "user", "content": "Review the saved evidence"}],
            build_skill_catalog().all(),
        )

    assert caught.value.code == "MODEL_RESPONSE_INVALID"


@pytest.mark.asyncio
async def test_final_response_contract_requires_structured_claim_metadata() -> None:
    captured: dict = {}

    class _Gateway:
        def select(self, **kwargs):
            return object()

        async def complete_with_tools(self, profile, messages, **kwargs):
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
        need_reasoning=True,
        long_context=True,
    )

    assert result.claims[0].label is ClaimLabel.PENDING
    assert "claims" in captured["messages"][0]["content"]
    assert "evidence_ids" in captured["messages"][0]["content"]
    assert captured["kwargs"]["retry_ambiguous"] is False


@pytest.mark.asyncio
async def test_unstructured_gateway_final_is_replaced_by_safe_clarification() -> None:
    class _Gateway:
        def select(self, **kwargs):
            return object()

        async def complete_with_tools(self, profile, messages, **kwargs):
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
