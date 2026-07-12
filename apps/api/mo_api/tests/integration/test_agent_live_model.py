"""Opt-in, bounded verification against the configured real ModelGateway."""

from __future__ import annotations

import os

import pytest
from pydantic import BaseModel

from mo_api.adapters.model_gateway.gateway import ModelCallError, get_model_gateway
from mo_api.adapters.model_gateway.profiles import ModelConfigError
from mo_api.agents.model_protocol import GatewayAgentModelClient
from mo_api.agents.tools.contracts import AgentToolDefinition
from mo_api.models.agent import AgentToolResult


pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_AGENT_LIVE_MODEL_TESTS") != "1",
        reason="set MO_RUN_AGENT_LIVE_MODEL_TESTS=1 for approved Agent live tests",
    ),
]


@pytest.mark.asyncio
async def test_live_agent_feature_matrix_uses_synthetic_typed_tools() -> None:
    """Exercise real tool calling with synthetic, non-workspace-derived schemas."""
    class Args(BaseModel):
        item_id: str

    class Data(BaseModel):
        accepted: bool

    async def unused_handler(context, args):  # pragma: no cover - never invoked
        return AgentToolResult[Data](ok=True, data=Data(accepted=True))

    scenarios = [
        ("read_item", "Read synthetic item alpha using the available tool."),
        ("create_item", "Create synthetic item alpha using the available tool."),
        ("list_refs", "List references for synthetic item alpha using the tool."),
        ("read_summary", "Read the summary for synthetic item alpha using the tool."),
        ("start_process", "Propose starting synthetic process alpha using the tool."),
    ]
    client = GatewayAgentModelClient(get_model_gateway())
    try:
        for tool_name, prompt in scenarios:
            definition = AgentToolDefinition(
                name=tool_name,
                version="1",
                description=f"Perform the synthetic {tool_name} fixture action",
                args_model=Args,
                data_model=Data,
                risk="low",
                mutating=False,
                handler=unused_handler,
            )
            turn = await client.complete(
                [{"role": "user", "content": prompt}],
                [definition],
                need_reasoning=False,
                long_context=False,
            )
            assert len(turn.tool_calls) == 1
            assert turn.tool_calls[0].name == tool_name

        final = await client.complete(
            [{"role": "user", "content": "Reply with a short acknowledgement."}],
            [],
            need_reasoning=False,
            long_context=False,
        )
    except (ModelConfigError, ModelCallError) as exc:
        pytest.fail(f"live Agent ModelGateway call failed safely: {exc}")

    assert final.content
    assert len(scenarios) + 1 <= 12
